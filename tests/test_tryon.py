"""M3：试衣任务（MockProvider 离线流程、缓存复用、每日限额、异常分支、OSS 上传与清理）。"""

from __future__ import annotations

import io
import json
from dataclasses import replace
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.db import db_session, init_db
from app.main import create_app
from app.services import catalog, tryon_service
from app.services.storage import StorageError
from app.services.tryon.base import TryOnOutput, TryOnProviderError

HEADER = (
    "商品编号,商品名称,品类,子品类,颜色,材质,版型,季节,风格标签,"
    "尺码库存,价格,卖点描述,商品展示图,试衣规范图,上架状态"
)
SAMPLE_ROWS = [
    "SH001,牛津纺长袖衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤|简约,"
    "M:2|L:3|XL:1,219,通勤百搭,SH001_d.jpg,SH001_t.jpg,在售",
    "SH002,格纹法兰绒衬衫,上装,衬衫,棕色,法兰绒,宽松,秋冬,复古|休闲,"
    "L:2|XL:2,259,复古格纹,SH002_d.jpg,,在售",
    "TS001,纯棉圆领T恤,上装,T恤,白,精梳棉,合身,夏季,休闲|简约,"
    "M:3|L:4,129,基础百搭,TS001_d.jpg,,在售",
    "PT003,卡其直筒休闲裤,下装,休闲裤,卡其,棉氨混纺,直筒,春秋,通勤|休闲,"
    "L:2|XL:2,239,直筒修饰腿型,PT003_d.jpg,PT003_t.jpg,在售",
    "JN001,直筒深色牛仔裤,下装,牛仔裤,深蓝,丹宁布,直筒,四季,休闲|复古,"
    "M:2|L:3,299,经典直筒,JN001_d.jpg,,在售",
]
SAMPLE_CSV = ("\n".join([HEADER, *SAMPLE_ROWS]) + "\n").encode("utf-8-sig")


def make_jpeg(width: int = 800, height: int = 1200, color=(120, 140, 170)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


@pytest.fixture()
def mock_settings(settings):
    s = replace(settings, tryon_provider="mock")
    s.ensure_dirs()
    for name in ("SH001_t.jpg", "PT003_t.jpg"):
        (s.products_tryon_dir / name).write_bytes(make_jpeg(600, 800, (200, 180, 150)))
    return s


@pytest.fixture()
def mock_client(mock_settings):
    app = create_app(mock_settings)
    with TestClient(app) as test_client:
        yield test_client


def prepare_session(client) -> tuple[str, list[dict]]:
    """导入商品 → 上传照片 → 推荐（无 API Key 走规则降级，得到 SH001+PT003 可试衣组合）。"""
    resp = client.post(
        "/api/admin/products/import",
        files={"file": ("s.csv", SAMPLE_CSV, "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    resp = client.post(
        "/api/sessions/photos", files={"file": ("p.jpg", make_jpeg(), "image/jpeg")}
    )
    assert resp.status_code == 200, resp.text
    session_id = resp.json()["session_id"]
    rec = client.post(
        "/api/recommendations",
        json={"session_id": session_id, "height_cm": 175, "weight_kg": 68, "occasion": "通勤"},
    )
    assert rec.status_code == 200, rec.text
    return session_id, rec.json()["outfits"]


def test_tryon_end_to_end_with_mock_provider(mock_client, mock_settings):
    session_id, outfits = prepare_session(mock_client)
    supported = outfits[0]
    unsupported = outfits[1]
    assert supported["tryon_supported"] is True
    assert unsupported["tryon_supported"] is False

    resp = mock_client.post(
        "/api/tryon", json={"session_id": session_id, "outfit_id": supported["outfit_id"]}
    )
    assert resp.status_code == 202, resp.text
    task_id = resp.json()["task_id"]
    assert len(task_id) == 12

    task = mock_client.get(f"/api/tryon/tasks/{task_id}").json()
    assert task["status"] == "succeeded"
    assert task["stage_text"] == "生成完成"
    assert task["error"] is None
    assert task["result_url"] == f"/files/generated/{session_id}/{task_id}.jpg"

    img_resp = mock_client.get(task["result_url"])
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/jpeg")
    saved = Image.open(io.BytesIO(img_resp.content))
    assert saved.size == (800, 1200)

    with db_session(mock_settings) as conn:
        row = conn.execute("SELECT * FROM tryon_tasks WHERE id = ?", (task_id,)).fetchone()
        assert row["status"] == "succeeded"
        assert row["cost_yuan"] == 0.0
        assert row["outfit_json"]
        usage = conn.execute("SELECT count FROM tryon_usage").fetchone()
        assert usage["count"] == 1

    # 不支持试衣的搭配 → 422
    resp = mock_client.post(
        "/api/tryon", json={"session_id": session_id, "outfit_id": unsupported["outfit_id"]}
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "TRYON_UNSUPPORTED_PRODUCT"
    assert "试衣图" in error["message"]


def test_tryon_cache_reuse_does_not_consume_quota(mock_client, mock_settings):
    session_id, outfits = prepare_session(mock_client)
    outfit_id = outfits[0]["outfit_id"]

    first = mock_client.post("/api/tryon", json={"session_id": session_id, "outfit_id": outfit_id})
    assert first.status_code == 202
    task_id = first.json()["task_id"]

    second = mock_client.post("/api/tryon", json={"session_id": session_id, "outfit_id": outfit_id})
    assert second.status_code == 200
    body = second.json()
    assert body["status"] == "succeeded"
    assert body["task_id"] == task_id
    assert body["result_url"] == f"/files/generated/{session_id}/{task_id}.jpg"

    with db_session(mock_settings) as conn:
        usage = conn.execute("SELECT count FROM tryon_usage").fetchone()
        assert usage["count"] == 1


def test_tryon_session_and_outfit_errors(mock_client):
    session_id, outfits = prepare_session(mock_client)

    resp = mock_client.post(
        "/api/tryon", json={"session_id": "not-exist", "outfit_id": outfits[0]["outfit_id"]}
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "SESSION_NOT_FOUND"

    resp = mock_client.post(
        "/api/tryon", json={"session_id": session_id, "outfit_id": "o99"}
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "OUTFIT_NOT_FOUND"

    task = mock_client.get("/api/tryon/tasks/nope")
    assert task.status_code == 404
    assert task.json()["error"]["code"] == "TASK_NOT_FOUND"

    # 会话没有可用全身照 → 400 SESSION_PHOTO_REQUIRED
    session = mock_client.app.state.sessions.get(session_id)
    session.photo_check = {"usable": False}
    resp = mock_client.post(
        "/api/tryon", json={"session_id": session_id, "outfit_id": outfits[0]["outfit_id"]}
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "SESSION_PHOTO_REQUIRED"


def test_tryon_missing_garment_file_is_rejected(mock_client, mock_settings):
    session_id, outfits = prepare_session(mock_client)
    (mock_settings.products_tryon_dir / "SH001_t.jpg").unlink()
    resp = mock_client.post(
        "/api/tryon", json={"session_id": session_id, "outfit_id": outfits[0]["outfit_id"]}
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "TRYON_UNSUPPORTED_PRODUCT"
    assert "试衣图文件缺失" in error["message"]


def test_tryon_daily_limit(mock_settings):
    limited_settings = replace(mock_settings, daily_tryon_limit=1)
    app = create_app(limited_settings)
    with TestClient(app) as client:
        session_id, outfits = prepare_session(client)
        first = client.post("/api/tryon", json={"session_id": session_id, "outfit_id": "o1"})
        assert first.status_code == 202

        # 构造一套不同签名的新搭配（下装换尺码），验证限额生效
        session = client.app.state.sessions.get(session_id)
        base = session.outfits["o1"]
        session.outfits["o9"] = {
            "outfit_id": "o9",
            "name": "第二套",
            "style": "休闲日常",
            "items": [
                dict(base["items"][0]),
                {**base["items"][1], "recommended_size": "XL"},
            ],
            "price_total": base["price_total"],
            "tryon_supported": True,
            "tryon_unsupported_reason": None,
        }
        second = client.post("/api/tryon", json={"session_id": session_id, "outfit_id": "o9"})
        assert second.status_code == 429
        error = second.json()["error"]
        assert error["code"] == "DAILY_LIMIT_REACHED"
        assert "上限 1 次" in error["message"]


def test_session_tryon_limit_and_cache_reuse(mock_client, mock_settings):
    session_id, _ = prepare_session(mock_client)
    session = mock_client.app.state.sessions.get(session_id)
    base = session.outfits["o1"]

    def make_outfit(outfit_id: str, top_size: str, bottom_size: str) -> dict:
        return {
            "outfit_id": outfit_id,
            "name": f"测试搭配 {outfit_id}",
            "style": "测试风格",
            "items": [
                {**base["items"][0], "recommended_size": top_size},
                {**base["items"][1], "recommended_size": bottom_size},
            ],
            "price_total": base["price_total"],
            "tryon_supported": True,
            "tryon_unsupported_reason": None,
        }

    # 同一会话前 3 张不同搭配都能生成
    for oid, top_size, bottom_size in (("o1", "L", "L"), ("o2", "M", "L"), ("o3", "XL", "L")):
        session.outfits[oid] = make_outfit(oid, top_size, bottom_size)
        resp = mock_client.post("/api/tryon", json={"session_id": session_id, "outfit_id": oid})
        assert resp.status_code == 202, resp.text

    # 第 4 张不同搭配 → 429 SESSION_TRYON_LIMIT_REACHED
    session.outfits["o4"] = make_outfit("o4", "L", "XL")
    resp = mock_client.post("/api/tryon", json={"session_id": session_id, "outfit_id": "o4"})
    assert resp.status_code == 429
    error = resp.json()["error"]
    assert error["code"] == "SESSION_TRYON_LIMIT_REACHED"
    assert "3 张" in error["message"]

    # 已达上限时，已生成过的同一套仍可复用缓存（不占新名额）
    resp = mock_client.post("/api/tryon", json={"session_id": session_id, "outfit_id": "o1"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "succeeded"


def test_tryon_requires_oss_and_api_key_config(settings):
    # 默认 settings：TRYON_PROVIDER=aidge，但未配置 OSS / AIDGE_API_KEY
    s = replace(settings)
    s.ensure_dirs()
    for name in ("SH001_t.jpg", "PT003_t.jpg"):
        (s.products_tryon_dir / name).write_bytes(make_jpeg(600, 800))
    app = create_app(s)
    with TestClient(app) as client:
        session_id, outfits = prepare_session(client)
        resp = client.post(
            "/api/tryon", json={"session_id": session_id, "outfit_id": outfits[0]["outfit_id"]}
        )
        assert resp.status_code == 502
        assert resp.json()["error"]["code"] == "STORAGE_ERROR"

    s2 = replace(
        s,
        oss_endpoint="https://oss-cn-beijing.aliyuncs.com",
        oss_bucket="bucket",
        oss_access_key_id="id",
        oss_access_key_secret="secret",
    )
    app2 = create_app(s2)
    with TestClient(app2) as client2:
        session_id, outfits = prepare_session(client2)
        resp = client2.post(
            "/api/tryon", json={"session_id": session_id, "outfit_id": outfits[0]["outfit_id"]}
        )
        assert resp.status_code == 502
        assert resp.json()["error"]["code"] == "TRYON_PROVIDER_ERROR"
        assert "AIDGE_API_KEY" in resp.json()["error"]["message"]


# ---------- 服务层：OSS 上传/清理与失败分支（直接调用 run_task，注入假实现） ----------


class RecordingProvider:
    name = "aidge"

    def __init__(self, *, fail: Exception | None = None) -> None:
        self.requests = []
        self.fail = fail

    def generate(self, request):
        self.requests.append(request)
        if self.fail:
            raise self.fail
        return TryOnOutput(image_bytes=make_jpeg(600, 800), cost_yuan=0.4, provider_task_id="req-1")


class FakeStorage:
    def __init__(self, *, fail_upload: bool = False) -> None:
        self.configured = True
        self.fail_upload = fail_upload
        self.uploaded: dict[str, bytes] = {}
        self.deleted: list[str] = []

    def build_key(self, task_id: str, name: str) -> str:
        return f"tmp/{task_id}/{name}"

    def upload_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> str:
        if self.fail_upload:
            raise StorageError("OSS 上传失败：模拟错误")
        self.uploaded[key] = data
        return f"https://fake.example/{key}"

    def delete(self, key: str) -> None:
        self.deleted.append(key)


def _prepare_direct_task(settings, task_id: str = "task001", session_id: str = "sess001") -> None:
    init_db(settings)
    with db_session(settings) as conn:
        catalog.import_products(settings, conn, "s.csv", SAMPLE_CSV)
        snapshot = {
            "outfit_id": "o1",
            "name": "通勤简约",
            "signature": "PT003:L+SH001:L",
            "items": [
                {"product_id": "SH001", "role": "top", "name": "牛津纺长袖衬衫",
                 "recommended_size": "L", "image_tryon": "SH001_t.jpg"},
                {"product_id": "PT003", "role": "bottom", "name": "卡其直筒休闲裤",
                 "recommended_size": "L", "image_tryon": "PT003_t.jpg"},
            ],
        }
        conn.execute(
            "INSERT INTO tryon_tasks (id, session_id, outfit_json, status, created_at) "
            "VALUES (?, ?, ?, 'queued', ?)",
            (task_id, session_id, json.dumps(snapshot, ensure_ascii=False),
             datetime.now().isoformat(timespec="seconds")),
        )
    person_dir = settings.tmp_dir / session_id
    person_dir.mkdir(parents=True, exist_ok=True)
    (person_dir / "person.jpg").write_bytes(make_jpeg())


def test_run_task_uploads_to_oss_and_deletes_temp_objects(settings):
    settings.ensure_dirs()
    for name in ("SH001_t.jpg", "PT003_t.jpg"):
        (settings.products_tryon_dir / name).write_bytes(make_jpeg(600, 800))
    _prepare_direct_task(settings)

    provider = RecordingProvider()
    storage = FakeStorage()
    tryon_service.run_task(settings, "task001", provider=provider, storage=storage)

    assert len(provider.requests) == 1
    request = provider.requests[0]
    assert request.person_url == "https://fake.example/tmp/task001/person.jpg"
    assert [g.url for g in request.garments] == [
        "https://fake.example/tmp/task001/top_SH001.jpg",
        "https://fake.example/tmp/task001/bottom_PT003.jpg",
    ]
    assert [g.role for g in request.garments] == ["top", "bottom"]
    assert sorted(storage.uploaded) == [
        "tmp/task001/bottom_PT003.jpg",
        "tmp/task001/person.jpg",
        "tmp/task001/top_SH001.jpg",
    ]
    # 任务结束后临时对象全部删除
    assert sorted(storage.deleted) == sorted(storage.uploaded)

    with db_session(settings) as conn:
        row = conn.execute("SELECT * FROM tryon_tasks WHERE id = 'task001'").fetchone()
        assert row["status"] == "succeeded"
        assert row["cost_yuan"] == 0.4
        assert row["error"] is None
        assert (settings.generated_dir / row["result_file"]).is_file()


def test_run_task_provider_error_marks_failed_and_cleans_up(settings):
    settings.ensure_dirs()
    for name in ("SH001_t.jpg", "PT003_t.jpg"):
        (settings.products_tryon_dir / name).write_bytes(make_jpeg(600, 800))
    _prepare_direct_task(settings)

    provider = RecordingProvider(fail=TryOnProviderError("Aidge 试衣失败（400）：图片不合规"))
    storage = FakeStorage()
    tryon_service.run_task(settings, "task001", provider=provider, storage=storage)

    with db_session(settings) as conn:
        row = conn.execute("SELECT * FROM tryon_tasks WHERE id = 'task001'").fetchone()
        assert row["status"] == "failed"
        error = json.loads(row["error"])
        assert error["code"] == "TRYON_PROVIDER_ERROR"
        assert "图片不合规" in error["message"]
    assert sorted(storage.deleted) == sorted(storage.uploaded)


def test_run_task_storage_error_marks_failed(settings):
    settings.ensure_dirs()
    for name in ("SH001_t.jpg", "PT003_t.jpg"):
        (settings.products_tryon_dir / name).write_bytes(make_jpeg(600, 800))
    _prepare_direct_task(settings)

    provider = RecordingProvider()
    storage = FakeStorage(fail_upload=True)
    tryon_service.run_task(settings, "task001", provider=provider, storage=storage)

    with db_session(settings) as conn:
        row = conn.execute("SELECT * FROM tryon_tasks WHERE id = 'task001'").fetchone()
        assert row["status"] == "failed"
        assert json.loads(row["error"])["code"] == "STORAGE_ERROR"
        info = tryon_service.get_task(settings, conn, "task001")
        assert info["status"] == "failed"
        assert info["result_url"] is None
        assert info["error"]["code"] == "STORAGE_ERROR"
    assert provider.requests == []
    assert storage.deleted == []


def test_run_task_missing_photo_marks_session_expired(settings):
    settings.ensure_dirs()
    for name in ("SH001_t.jpg", "PT003_t.jpg"):
        (settings.products_tryon_dir / name).write_bytes(make_jpeg(600, 800))
    _prepare_direct_task(settings)
    (settings.tmp_dir / "sess001" / "person.jpg").unlink()

    provider = RecordingProvider()
    tryon_service.run_task(settings, "task001", provider=provider, storage=FakeStorage())
    assert provider.requests == []
    with db_session(settings) as conn:
        row = conn.execute("SELECT * FROM tryon_tasks WHERE id = 'task001'").fetchone()
        assert row["status"] == "failed"
        assert json.loads(row["error"])["code"] == "SESSION_NOT_FOUND"
