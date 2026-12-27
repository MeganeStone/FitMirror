"""虚拟试穿任务服务：任务创建（缓存复用 / 每日限额）与后台执行（上传 OSS → Provider → 水印落盘）。"""

from __future__ import annotations

import io
import json
import logging
import sqlite3
import uuid
from datetime import date, datetime
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.config import Settings
from app.db import db_session
from app.services.sessions import Session
from app.services.storage import OssStorage, StorageError
from app.services.tryon import (
    TryOnGarment,
    TryOnInput,
    TryOnProvider,
    TryOnProviderError,
    get_provider,
)

logger = logging.getLogger("fitmirror")

ALLOWED_TRYON_ROLES = {"top", "bottom"}
STAGE_TEXT = {
    "queued": "排队中，马上开始…",
    "preparing": "正在准备照片…",
    "running": "AI 正在为你换上这套搭配…",
    "succeeded": "生成完成",
    "failed": "生成失败",
}
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


class TryOnUnsupportedError(Exception):
    """这套搭配不支持 AI 试穿（含不支持的单品或缺试衣规范图）。"""


class DailyLimitError(Exception):
    """超过每日试衣次数上限。"""


class SessionLimitError(Exception):
    """单个顾客会话超过试衣张数上限（缓存的同套搭配不占次数）。"""


class TaskNotFoundError(Exception):
    """试衣任务不存在。"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def outfit_signature(outfit: dict[str, Any]) -> str:
    """搭配签名：单品编号 + 尺码按字典序用 + 连接，用于「同套搭配不重复扣费」。"""
    parts = [
        f"{item['product_id']}:{item.get('recommended_size', '')}"
        for item in outfit.get("items", [])
    ]
    return "+".join(sorted(parts))


def result_url_for(task: sqlite3.Row | dict[str, Any]) -> str | None:
    result_file = task["result_file"]
    if not result_file:
        return None
    return f"/files/generated/{result_file}"


def _find_cached_task(
    settings: Settings, conn: sqlite3.Connection, session_id: str, signature: str
) -> sqlite3.Row | None:
    rows = conn.execute(
        "SELECT * FROM tryon_tasks WHERE session_id = ? AND status = 'succeeded' "
        "ORDER BY created_at DESC",
        (session_id,),
    ).fetchall()
    for row in rows:
        try:
            snapshot = json.loads(row["outfit_json"])
        except (TypeError, ValueError):
            continue
        if snapshot.get("signature") != signature:
            continue
        if row["result_file"] and (settings.generated_dir / row["result_file"]).is_file():
            return row
    return None


def submit_or_reuse(
    settings: Settings,
    conn: sqlite3.Connection,
    session: Session,
    outfit: dict[str, Any],
) -> dict[str, Any]:
    """校验并创建试衣任务；同一会话同一套搭配已成功生成过则直接复用（不占每日次数）。"""
    if not outfit.get("tryon_supported"):
        raise TryOnUnsupportedError(outfit.get("tryon_unsupported_reason") or "这套搭配暂不支持 AI 试穿")

    items: list[dict[str, Any]] = []
    for item in outfit.get("items", []):
        role = item.get("role")
        if role not in ALLOWED_TRYON_ROLES:
            raise TryOnUnsupportedError("AI 试衣目前只支持上装 + 下装组合试穿")
        row = conn.execute(
            "SELECT product_id, name, image_tryon FROM products WHERE product_id = ?",
            (item["product_id"],),
        ).fetchone()
        display_name = item.get("name") or item["product_id"]
        if row is None or not row["image_tryon"]:
            raise TryOnUnsupportedError(f"「{display_name}」暂未准备试衣图，可让店员直接拿实物给您试穿")
        if not (settings.products_tryon_dir / row["image_tryon"]).is_file():
            raise TryOnUnsupportedError(f"「{row['name']}」的试衣图文件缺失，可让店员直接拿实物给您试穿")
        items.append(
            {
                "product_id": row["product_id"],
                "role": role,
                "name": row["name"],
                "recommended_size": item.get("recommended_size", ""),
                "image_tryon": row["image_tryon"],
            }
        )
    if {item["role"] for item in items} != ALLOWED_TRYON_ROLES:
        raise TryOnUnsupportedError("AI 试衣需要同时包含上装和下装")

    signature = outfit_signature(outfit)
    cached = _find_cached_task(settings, conn, session.session_id, signature)
    if cached is not None:
        return {
            "new": False,
            "task_id": cached["id"],
            "response": {
                "task_id": cached["id"],
                "status": "succeeded",
                "result_url": result_url_for(cached),
            },
        }

    # 单客会话上限：只统计未失败的任务（失败的调用不占用顾客名额）
    session_used = conn.execute(
        "SELECT COUNT(*) AS c FROM tryon_tasks WHERE session_id = ? AND status != 'failed'",
        (session.session_id,),
    ).fetchone()["c"]
    if session_used >= settings.session_tryon_limit:
        raise SessionLimitError(
            f"本次已生成 {settings.session_tryon_limit} 张上身效果图（达到上限），"
            "建议直接到店试穿实物；如需继续，可让店员重新开始一次搭配"
        )

    today = date.today().isoformat()
    usage = conn.execute("SELECT count FROM tryon_usage WHERE day = ?", (today,)).fetchone()
    if usage is not None and usage["count"] >= settings.daily_tryon_limit:
        raise DailyLimitError(
            f"今日 AI 试衣次数已用完（上限 {settings.daily_tryon_limit} 次），请明天再试或到店直接试穿"
        )
    conn.execute(
        "INSERT INTO tryon_usage (day, count) VALUES (?, 1) "
        "ON CONFLICT(day) DO UPDATE SET count = count + 1",
        (today,),
    )

    task_id = uuid.uuid4().hex[:12]
    snapshot = {
        "outfit_id": outfit.get("outfit_id"),
        "name": outfit.get("name", ""),
        "style": outfit.get("style", ""),
        "signature": signature,
        "items": items,
    }
    conn.execute(
        "INSERT INTO tryon_tasks (id, session_id, outfit_json, status, created_at) "
        "VALUES (?, ?, ?, 'queued', ?)",
        (task_id, session.session_id, json.dumps(snapshot, ensure_ascii=False), _now()),
    )
    return {
        "new": True,
        "task_id": task_id,
        "response": {"task_id": task_id, "status": "queued", "result_url": None},
    }


def _load_font(size: int) -> tuple[Any, bool]:
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size), True
        except OSError:
            continue
    return ImageFont.load_default(), False


def add_ai_watermark(image_bytes: bytes) -> bytes:
    """在效果图右下角叠加「AI 生成」角标（合规标识）。"""
    with Image.open(io.BytesIO(image_bytes)) as img:
        canvas = img.convert("RGB")
    width, height = canvas.size
    font_size = max(14, width // 42)
    font, has_cjk = _load_font(font_size)
    label = "AI 生成" if has_cjk else "AI Generated"

    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    padding = max(8, font_size // 3)
    try:
        bbox = draw.textbbox((0, 0), label, font=font)
        text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    except Exception:
        text_w, text_h = font_size * len(label), font_size
    box_w, box_h = text_w + padding * 2, text_h + padding * 2
    margin = max(12, width // 36)
    x0, y0 = width - box_w - margin, height - box_h - margin
    draw.rounded_rectangle(
        [x0, y0, x0 + box_w, y0 + box_h],
        radius=max(6, font_size // 2),
        fill=(0, 0, 0, 150),
    )
    draw.text((x0 + padding, y0 + padding), label, font=font, fill=(255, 255, 255, 235))

    merged = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    buf = io.BytesIO()
    merged.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def run_task(
    settings: Settings,
    task_id: str,
    *,
    provider: TryOnProvider | None = None,
    storage: Any | None = None,
) -> None:
    """后台执行试衣任务（同步函数，由 FastAPI BackgroundTasks 在线程池中运行）。"""
    storage = storage if storage is not None else OssStorage(settings)
    uploaded_keys: list[str] = []

    def fail(conn: sqlite3.Connection, code: str, message: str) -> None:
        conn.execute(
            "UPDATE tryon_tasks SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
            (json.dumps({"code": code, "message": message}, ensure_ascii=False), _now(), task_id),
        )

    with db_session(settings) as conn:
        task = conn.execute("SELECT * FROM tryon_tasks WHERE id = ?", (task_id,)).fetchone()
        if task is None:
            return
        try:
            snapshot = json.loads(task["outfit_json"])
        except (TypeError, ValueError):
            fail(conn, "TRYON_PROVIDER_ERROR", "任务数据异常")
            return

        session_id = task["session_id"]
        conn.execute("UPDATE tryon_tasks SET status = 'preparing' WHERE id = ?", (task_id,))

        person_path = settings.tmp_dir / session_id / "person.jpg"
        if not person_path.is_file():
            fail(conn, "SESSION_NOT_FOUND", "全身照会话已过期，请重新上传全身照后再试")
            return
        for item in snapshot.get("items", []):
            if not (settings.products_tryon_dir / item["image_tryon"]).is_file():
                fail(
                    conn,
                    "TRYON_UNSUPPORTED_PRODUCT",
                    f"「{item['name']}」的试衣图文件缺失，可让店员直接拿实物给您试穿",
                )
                return

        try:
            provider = provider or get_provider(settings)
            person_data = person_path.read_bytes()
            person_url: str | None = None
            garments: list[TryOnGarment] = []

            if provider.name != "mock":
                if not storage.configured:
                    raise StorageError("OSS 未配置，无法调用真实试衣服务（请检查 .env 中 OSS_* 配置）")
                key = storage.build_key(task_id, "person.jpg")
                person_url = storage.upload_bytes(key, person_data)
                uploaded_keys.append(key)

            for item in snapshot["items"]:
                data = (settings.products_tryon_dir / item["image_tryon"]).read_bytes()
                url: str | None = None
                if provider.name != "mock":
                    key = storage.build_key(task_id, f"{item['role']}_{item['product_id']}.jpg")
                    url = storage.upload_bytes(key, data)
                    uploaded_keys.append(key)
                garments.append(
                    TryOnGarment(
                        role=item["role"],
                        product_id=item["product_id"],
                        data=data,
                        url=url,
                    )
                )

            conn.execute("UPDATE tryon_tasks SET status = 'running' WHERE id = ?", (task_id,))
            conn.commit()  # 让轮询方立刻看到 running 状态

            output = provider.generate(
                TryOnInput(person_data=person_data, person_url=person_url, garments=garments)
            )
            final_bytes = add_ai_watermark(output.image_bytes)

            out_dir = settings.generated_dir / session_id
            out_dir.mkdir(parents=True, exist_ok=True)
            relative_file = f"{session_id}/{task_id}.jpg"
            (settings.generated_dir / relative_file).write_bytes(final_bytes)

            conn.execute(
                "UPDATE tryon_tasks SET status = 'succeeded', result_file = ?, cost_yuan = ?, "
                "finished_at = ?, error = NULL WHERE id = ?",
                (relative_file, output.cost_yuan, _now(), task_id),
            )
        except StorageError as exc:
            fail(conn, "STORAGE_ERROR", str(exc))
        except TryOnProviderError as exc:
            fail(conn, exc.code, exc.message)
        except Exception:
            logger.exception("试衣任务执行异常：%s", task_id)
            fail(conn, "TRYON_PROVIDER_ERROR", "AI 试衣生成失败，请稍后重试")
        finally:
            for key in uploaded_keys:
                storage.delete(key)


def get_task(settings: Settings, conn: sqlite3.Connection, task_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM tryon_tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise TaskNotFoundError(task_id)
    status = row["status"]
    error = None
    if row["error"]:
        try:
            error = json.loads(row["error"])
        except (TypeError, ValueError):
            error = {"code": "TRYON_PROVIDER_ERROR", "message": row["error"]}
    return {
        "task_id": row["id"],
        "status": status,
        "stage_text": STAGE_TEXT.get(status, ""),
        "result_url": result_url_for(row) if status == "succeeded" else None,
        "error": error,
    }
