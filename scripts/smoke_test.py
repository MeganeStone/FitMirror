"""离线冒烟测试：health → 导入商品 → 上传全身照 → 推荐 → 试衣（mock）→ 读取结果图。

不访问任何外部服务、不花钱，数据写在临时目录，不污染 data/。
用法（项目根目录）：
    .venv\\Scripts\\python.exe scripts\\smoke_test.py
"""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

SAMPLE_CSV = """商品编号,商品名称,品类,子品类,颜色,材质,版型,季节,风格标签,尺码库存,价格,卖点描述,商品展示图,试衣规范图,上架状态
SH001,牛津纺长袖衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤|简约,M:2|L:3|XL:1,219,通勤百搭,SH001_d.jpg,SH001_t.jpg,在售
PT003,卡其直筒休闲裤,下装,休闲裤,卡其,棉氨混纺,直筒,春秋,通勤|休闲,L:2|XL:2,239,直筒修饰腿型,PT003_d.jpg,PT003_t.jpg,在售
"""


def jpeg(width: int = 800, height: int = 1200) -> bytes:
    img = Image.new("RGB", (width, height), (120, 140, 170))
    draw = ImageDraw.Draw(img)
    draw.rectangle([width // 4, height // 4, width * 3 // 4, height * 3 // 4], fill=(40, 60, 90))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def main() -> int:
    steps: list[str] = []
    with tempfile.TemporaryDirectory(prefix="fitmirror-smoke-") as tmp:
        settings = Settings(
            data_dir=Path(tmp) / "data",
            dashscope_api_key="",  # 离线：照片预检降级为未检查，推荐走规则引擎降级
            tryon_provider="mock",  # 离线：试衣不调用真实模型
        )
        settings.ensure_dirs()
        (settings.products_tryon_dir / "SH001_t.jpg").write_bytes(jpeg(600, 800))
        (settings.products_tryon_dir / "PT003_t.jpg").write_bytes(jpeg(600, 800))

        app = create_app(settings)
        with TestClient(app) as client:
            health = client.get("/api/health").json()
            assert health["status"] == "ok", health
            steps.append(f"健康检查：ok（version {health['version']}）")

            resp = client.post(
                "/api/admin/products/import",
                files={"file": ("smoke.csv", SAMPLE_CSV.encode("utf-8-sig"), "text/csv")},
            )
            assert resp.status_code == 200 and resp.json()["created"] == 2, resp.text
            steps.append("商品导入：2 件")

            resp = client.post(
                "/api/sessions/photos", files={"file": ("person.jpg", jpeg(), "image/jpeg")}
            )
            assert resp.status_code == 200, resp.text
            session_id = resp.json()["session_id"]
            steps.append("照片上传与预检：ok")

            resp = client.post(
                "/api/recommendations",
                json={
                    "session_id": session_id,
                    "height_cm": 175,
                    "weight_kg": 68,
                    "occasion": "通勤",
                },
            )
            assert resp.status_code == 200, resp.text
            rec = resp.json()
            outfit = rec["outfits"][0]
            assert outfit["tryon_supported"] is True, outfit
            steps.append(f"推荐：{len(rec['outfits'])} 套（degraded={rec['degraded']}）")

            resp = client.post(
                "/api/tryon", json={"session_id": session_id, "outfit_id": outfit["outfit_id"]}
            )
            assert resp.status_code == 202, resp.text
            task_id = resp.json()["task_id"]
            task = client.get(f"/api/tryon/tasks/{task_id}").json()
            assert task["status"] == "succeeded" and task["result_url"], task
            img = client.get(task["result_url"])
            assert img.status_code == 200 and len(img.content) > 1000
            steps.append(f"试衣（mock）：succeeded，结果图 {len(img.content)} 字节")

    print("SMOKE PASS")
    for index, line in enumerate(steps, 1):
        print(f"  {index}. {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
