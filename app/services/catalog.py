"""商品目录：CSV / XLSX 解析、逐行校验、幂等导入、列表查询。"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from PIL import Image, ImageOps

from app.config import Settings

# CSV 列名 → 内部字段
COLUMN_MAP = {
    "商品编号": "product_id",
    "商品名称": "name",
    "品类": "category",
    "子品类": "subcategory",
    "颜色": "color",
    "材质": "material",
    "版型": "fit",
    "季节": "season",
    "风格标签": "style_tags",
    "尺码库存": "size_stock",
    "价格": "price",
    "卖点描述": "description",
    "商品展示图": "image_display",
    "试衣规范图": "image_tryon",
    "上架状态": "status",
}
REQUIRED_COLUMNS = ["商品编号", "商品名称", "品类", "颜色", "价格"]
CATEGORIES = {"上装", "下装", "外套", "鞋", "配饰"}
FITS = {"修身", "合身", "宽松", "直筒", "阔腿"}
STATUSES = {"在售", "下架"}
SEASON_CHARS = set("春夏秋冬")
MAX_DESCRIPTION_LEN = 200
SIZE_ORDER = {"S": 0, "M": 1, "L": 2, "XL": 3, "XXL": 4, "XXXL": 5}

# 顾客购买意向（男装常见单品词）→ 商品匹配关键词；未列出的词按子品类/名称/描述包含判断
TARGET_KEYWORDS: dict[str, tuple[str, ...]] = {
    # 上装
    "T恤": ("T恤", "短袖"),
    "衬衫": ("衬衫",),
    "Polo衫": ("polo",),
    "针织衫": ("针织衫", "毛衣", "开衫"),
    "卫衣": ("卫衣",),
    "打底衫": ("打底",),
    # 外套
    "羽绒服": ("羽绒",),
    "大衣": ("大衣",),
    "夹克": ("夹克",),
    "西装": ("西装",),
    "风衣": ("风衣",),
    # 下装
    "休闲裤": ("休闲裤",),
    "牛仔裤": ("牛仔裤",),
    "西裤": ("西裤",),
    "工装裤": ("工装裤",),
    "运动裤": ("运动裤", "束脚"),
    "短裤": ("短裤",),
}
TARGET_CATEGORY_WORDS = {"外套", "鞋", "配饰"}


def matches_target(product: dict[str, Any], target: str | None) -> bool:
    """商品是否符合顾客的购买意向（如「针织衫」「羽绒服」「牛仔裤」「外套」）。"""
    if not target:
        return False
    category = product.get("category") or ""
    subcategory = product.get("subcategory") or ""
    if target == "裤子":
        return category == "下装" and subcategory != "短裤"
    if target in TARGET_CATEGORY_WORDS:
        return category == target
    haystack = f"{subcategory} {product.get('name') or ''} {product.get('description') or ''}".lower()
    return category == target or any(k.lower() in haystack for k in TARGET_KEYWORDS.get(target, (target,)))


class ImportFileError(Exception):
    """整个文件无法解析（空文件 / 缺必需列 / 编码错误等）。"""


class ProductNotFoundError(Exception):
    """商品不存在。"""


class ProductImageError(Exception):
    """上传的商品图无法使用（格式 / 尺寸 / 大小不合规）。"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _read_csv_rows(content: bytes) -> list[tuple[int, list[str]]]:
    text: str | None = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ImportFileError("无法识别文件编码，请使用 UTF-8 或 GBK 保存 CSV")
    reader = csv.reader(io.StringIO(text))
    return [(line, [_clean(cell) for cell in row]) for line, row in enumerate(reader, start=1)]


def _read_xlsx_rows(content: bytes) -> list[tuple[int, list[str]]]:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl 抛出的异常类型较多，统一转为文件错误
        raise ImportFileError(f"无法解析 Excel 文件：{exc}") from exc
    try:
        sheet = workbook.active
        return [
            (line, [_clean(cell) for cell in row])
            for line, row in enumerate(sheet.iter_rows(values_only=True), start=1)
        ]
    finally:
        workbook.close()


def parse_rows(filename: str, content: bytes) -> list[dict[str, str]]:
    """解析文件为带行号的记录列表，并校验必需表头。"""
    suffix = Path(filename).suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        raise ImportFileError("仅支持 .csv 或 .xlsx 文件")
    if not content:
        raise ImportFileError("文件内容为空")

    raw_rows = _read_csv_rows(content) if suffix == ".csv" else _read_xlsx_rows(content)
    rows = [(line, cells) for line, cells in raw_rows if any(cells)]
    if not rows:
        raise ImportFileError("文件内容为空")

    _, header = rows[0]
    header = [h.strip().lstrip("\ufeff") for h in header]
    position = {name: idx for idx, name in enumerate(header) if name}
    missing = [col for col in REQUIRED_COLUMNS if col not in position]
    if missing:
        raise ImportFileError("缺少必需的列：" + "、".join(missing))

    records: list[dict[str, str]] = []
    for line, cells in rows[1:]:
        record: dict[str, str] = {"__line__": str(line)}
        for col, field in COLUMN_MAP.items():
            idx = position.get(col)
            record[field] = cells[idx] if idx is not None and idx < len(cells) else ""
        records.append(record)
    return records


def _parse_price(raw: str) -> tuple[float | None, str | None]:
    if not raw:
        return None, "价格不能为空"
    cleaned = raw.replace("￥", "").replace("¥", "").replace("元", "").strip()
    try:
        price = float(cleaned)
    except ValueError:
        return None, f"价格必须为数字，当前为「{raw}」"
    if not math.isfinite(price) or price <= 0:
        return None, "价格必须为大于 0 的数字"
    return round(price, 2), None


def _parse_size_stock(raw: str) -> tuple[dict[str, int] | None, str | None]:
    if not raw:
        return None, None
    sizes: dict[str, int] = {}
    for part in re.split(r"[|｜]", raw):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"([A-Za-z0-9\u4e00-\u9fff]+)\s*[:：]\s*(\d+)", part)
        if not match:
            return None, f"尺码库存格式错误：「{part}」，应为 尺码:数量，用 | 分隔，如 M:2|L:3"
        size = match.group(1).upper() if match.group(1).isascii() else match.group(1)
        if size in sizes:
            return None, f"尺码库存中尺码 {size} 重复"
        sizes[size] = int(match.group(2))
    if not sizes:
        return None, "尺码库存格式错误，应为 尺码:数量，用 | 分隔，如 M:2|L:3"
    return sizes, None


def _parse_style_tags(raw: str) -> list[str]:
    tags: list[str] = []
    for part in re.split(r"[|｜、,，/]", raw):
        tag = part.strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _parse_season(raw: str) -> tuple[str | None, str | None]:
    value = raw or "四季"
    if value in {"四季", "全年"}:
        return "四季", None
    invalid = [ch for ch in value if ch not in SEASON_CHARS and ch != "季"]
    if invalid or not any(ch in SEASON_CHARS for ch in value):
        return None, f"季节必须是 春/夏/秋/冬/春季/夏季/秋季/冬季/四季 的组合，当前为「{raw}」"
    # 兼容「夏季」「秋冬」等写法，统一存为「夏」「秋冬」
    return "".join(ch for ch in "春夏秋冬" if ch in value), None


def _validate_image_name(raw: str, label: str) -> tuple[str, str | None]:
    if not raw:
        return "", None
    if any(bad in raw for bad in ("/", "\\", "..")):
        return "", f"{label}文件名不能包含路径：「{raw}」"
    return raw, None


def _validate_record(record: dict[str, str]) -> tuple[dict[str, Any] | None, str | None]:
    product_id = record["product_id"]
    if not product_id:
        return None, "商品编号不能为空"
    if len(product_id) > 40:
        return None, "商品编号不能超过 40 个字符"
    name = record["name"]
    if not name:
        return None, "商品名称不能为空"
    category = record["category"]
    if category not in CATEGORIES:
        return None, f"品类必须是 {'/'.join(sorted(CATEGORIES))} 之一，当前为「{category or '空'}」"
    color = record["color"]
    if not color:
        return None, "颜色不能为空"

    fit = record["fit"] or "合身"
    if fit not in FITS:
        return None, f"版型必须是 {'/'.join(sorted(FITS))} 之一，当前为「{record['fit']}」"
    season, error = _parse_season(record["season"])
    if error:
        return None, error
    price, error = _parse_price(record["price"])
    if error:
        return None, error
    sizes, error = _parse_size_stock(record["size_stock"])
    if error:
        return None, error
    description = record["description"]
    if len(description) > MAX_DESCRIPTION_LEN:
        return None, f"卖点描述不能超过 {MAX_DESCRIPTION_LEN} 字（当前 {len(description)} 字）"
    image_display, error = _validate_image_name(record["image_display"], "商品展示图")
    if error:
        return None, error
    image_tryon, error = _validate_image_name(record["image_tryon"], "试衣规范图")
    if error:
        return None, error
    status = record["status"] or "在售"
    if status not in STATUSES:
        return None, f"上架状态必须是 在售/下架 之一，当前为「{record['status']}」"

    return {
        "product_id": product_id,
        "name": name,
        "category": category,
        "subcategory": record["subcategory"],
        "color": color,
        "material": record["material"],
        "fit": fit,
        "season": season,
        "style_tags": _parse_style_tags(record["style_tags"]),
        "price": price,
        "description": description,
        "image_display": image_display,
        "image_tryon": image_tryon,
        "status": status,
        "sizes": sizes,
    }, None


def _upsert_product(conn: sqlite3.Connection, data: dict[str, Any], now: str, is_new: bool) -> None:
    values = (
        data["name"],
        data["category"],
        data["subcategory"],
        data["color"],
        data["material"],
        data["fit"],
        data["season"],
        ",".join(data["style_tags"]),
        data["price"],
        data["description"],
        data["image_display"],
        data["image_tryon"],
        data["status"],
    )
    if is_new:
        conn.execute(
            "INSERT INTO products (product_id, name, category, subcategory, color, material, fit, "
            "season, style_tags, price, description, image_display, image_tryon, status, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (data["product_id"], *values, now, now),
        )
    else:
        conn.execute(
            "UPDATE products SET name=?, category=?, subcategory=?, color=?, material=?, fit=?, "
            "season=?, style_tags=?, price=?, description=?, image_display=?, image_tryon=?, "
            "status=?, updated_at=? WHERE product_id=?",
            (*values, now, data["product_id"]),
        )
    # 尺码库存留空时保留旧值；写 M:0 表示该码售罄
    if data["sizes"] is not None:
        conn.execute("DELETE FROM product_sizes WHERE product_id = ?", (data["product_id"],))
        conn.executemany(
            "INSERT INTO product_sizes (product_id, size, stock) VALUES (?, ?, ?)",
            [(data["product_id"], size, stock) for size, stock in data["sizes"].items()],
        )


def import_products(
    settings: Settings, conn: sqlite3.Connection, filename: str, content: bytes
) -> dict[str, Any]:
    """解析并导入商品文件（按商品编号幂等 upsert），返回导入结果。"""
    records = parse_rows(filename, content)
    total = len(records)
    created = updated = skipped = 0
    errors: list[dict[str, Any]] = []
    now = _now()

    for record in records:
        line = int(record["__line__"])
        data, error = _validate_record(record)
        if error or data is None:
            skipped += 1
            errors.append({"line": line, "message": error or "数据无效"})
            continue
        exists = (
            conn.execute(
                "SELECT 1 FROM products WHERE product_id = ?", (data["product_id"],)
            ).fetchone()
            is not None
        )
        _upsert_product(conn, data, now, is_new=not exists)
        if exists:
            updated += 1
        else:
            created += 1

    errors_json = json.dumps(errors, ensure_ascii=False) if errors else ""
    cursor = conn.execute(
        "INSERT INTO import_batches "
        "(filename, total, created, updated, skipped, errors, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (filename, total, created, updated, skipped, errors_json, now),
    )
    return {
        "batch_id": cursor.lastrowid,
        "total": total,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }


def _serialize_product(
    settings: Settings, conn: sqlite3.Connection, row: sqlite3.Row
) -> dict[str, Any]:
    sizes = [
        {"size": item["size"], "stock": item["stock"]}
        for item in conn.execute(
            "SELECT size, stock FROM product_sizes WHERE product_id = ?", (row["product_id"],)
        ).fetchall()
    ]
    sizes.sort(key=lambda s: (SIZE_ORDER.get(s["size"], 99), s["size"]))

    image_display = row["image_display"] or ""
    image_tryon = row["image_tryon"] or ""
    display_exists = bool(image_display) and (
        settings.products_display_dir / image_display
    ).is_file()
    tryon_exists = bool(image_tryon) and (settings.products_tryon_dir / image_tryon).is_file()
    return {
        "product_id": row["product_id"],
        "name": row["name"],
        "category": row["category"],
        "subcategory": row["subcategory"] or "",
        "color": row["color"] or "",
        "material": row["material"] or "",
        "fit": row["fit"] or "合身",
        "season": row["season"] or "四季",
        "style_tags": [tag for tag in (row["style_tags"] or "").split(",") if tag],
        "price": row["price"],
        "description": row["description"] or "",
        "image_display": image_display,
        "image_tryon": image_tryon,
        "status": row["status"] or "在售",
        "sizes": sizes,
        "stock_total": sum(item["stock"] for item in sizes),
        "image_display_exists": display_exists,
        "image_tryon_exists": tryon_exists,
        "tryon_ready": tryon_exists,
    }


def list_products(
    settings: Settings,
    conn: sqlite3.Connection,
    *,
    missing_tryon: bool = False,
    q: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM products"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY product_id"
    items = [_serialize_product(settings, conn, row) for row in conn.execute(sql, params).fetchall()]
    if q and q.strip():
        keyword = q.strip().lower()
        items = [
            p
            for p in items
            if keyword in p["product_id"].lower()
            or keyword in p["name"].lower()
            or keyword in p["color"].lower()
            or keyword in p["subcategory"].lower()
        ]
    if missing_tryon:
        items = [p for p in items if not p["tryon_ready"]]
    return items


MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_TYPE_DISPLAY = "display"
IMAGE_TYPE_TRYON = "tryon"
MIN_SEASONAL_CANDIDATES = 6  # 当季候选少于该数量时放开为全季节


def save_product_image(
    settings: Settings,
    conn: sqlite3.Connection,
    product_id: str,
    image_type: str,
    content: bytes,
) -> dict[str, Any]:
    """保存上传的商品图（统一转 JPEG）并更新数据库字段；返回更新后的商品。"""
    row = conn.execute("SELECT * FROM products WHERE product_id = ?", (product_id,)).fetchone()
    if row is None:
        raise ProductNotFoundError(product_id)
    if image_type not in {IMAGE_TYPE_DISPLAY, IMAGE_TYPE_TRYON}:
        raise ProductImageError("type 只能是 display 或 tryon")
    if not content:
        raise ProductImageError("上传的文件为空")
    if len(content) > MAX_IMAGE_BYTES:
        raise ProductImageError("图片不能超过 10MB")

    if image_type == IMAGE_TYPE_TRYON:
        target_dir = settings.products_tryon_dir
        max_side, quality = 2048, 92
    else:
        target_dir = settings.products_display_dir
        max_side, quality = 1600, 88

    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{product_id}_{image_type}.jpg"
    target = target_dir / filename

    try:
        with Image.open(io.BytesIO(content)) as img:
            img.load()
            image = ImageOps.exif_transpose(img)
            width, height = image.size
            if image_type == IMAGE_TYPE_TRYON and min(width, height) < 150:
                raise ProductImageError(
                    f"试衣规范图分辨率过低（{width}×{height}），宽高需在 150~4096px 之间"
                )
            # 透明背景铺白底，统一转 RGB
            if image.mode in ("RGBA", "LA", "P"):
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[-1])
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            if max(width, height) > max_side:
                image.thumbnail((max_side, max_side), Image.LANCZOS)
            image.save(target, format="JPEG", quality=quality, optimize=True)
    except ProductImageError:
        raise
    except Exception as exc:  # Pillow 解析异常类型较多，统一转为图片无效
        raise ProductImageError("无法解析图片，请上传 JPG / PNG / WEBP 图片") from exc

    if image_type == IMAGE_TYPE_TRYON and target.stat().st_size < 5 * 1024:
        target.unlink(missing_ok=True)
        raise ProductImageError("试衣规范图文件过小（<5KB），请上传更清晰的图片")

    column = "image_tryon" if image_type == IMAGE_TYPE_TRYON else "image_display"
    old_name = row[column] or ""
    conn.execute(
        f"UPDATE products SET {column} = ?, updated_at = ? WHERE product_id = ?",
        (filename, _now(), product_id),
    )
    if old_name and old_name != filename:
        old_path = target_dir / old_name
        if old_path.is_file():
            old_path.unlink(missing_ok=True)

    updated = conn.execute("SELECT * FROM products WHERE product_id = ?", (product_id,)).fetchone()
    return _serialize_product(settings, conn, updated)


def get_candidate_products(
    settings: Settings,
    conn: sqlite3.Connection,
    *,
    season: str | None = None,
    style_preference: list[str] | None = None,
    budget: float | None = None,
    limit: int = 40,
    target_item: str | None = None,
) -> list[dict[str, Any]]:
    """筛选推荐候选商品：在售、有库存（某个尺码 > 0）、预算内。

    季节软优先：优先取当季（季节包含当季或「四季」；season 可传单个季节或组合如「春秋」）
    商品；若当季候选不足 6 件、缺少上装/下装、在预算内凑不出「上装 + 下装」组合、
    当季没有「上装 + 下装」都有试衣规范图的组合，或当季没有符合购买意向 target_item 的商品，
    则放开为全季节（仍按当季优先排序）。
    返回按「购买意向匹配 > 季节命中 > 风格匹配 > 可试衣 > 价格」排序的前 limit 件。
    """
    rows = conn.execute("SELECT * FROM products WHERE status = '在售' ORDER BY product_id").fetchall()
    pref = set(style_preference or [])
    items: list[dict[str, Any]] = []

    for row in rows:
        size_rows = conn.execute(
            "SELECT size, stock FROM product_sizes WHERE product_id = ?", (row["product_id"],)
        ).fetchall()
        in_stock = [
            r["size"]
            for r in sorted(size_rows, key=lambda r: (SIZE_ORDER.get(r["size"], 99), r["size"]))
            if r["stock"] > 0
        ]
        if not in_stock:
            continue
        price = row["price"]
        if budget is not None and price > budget + 0.001:
            continue

        image_display = row["image_display"] or ""
        image_tryon = row["image_tryon"] or ""
        display_ok = bool(image_display) and (
            settings.products_display_dir / image_display
        ).is_file()
        tryon_ok = bool(image_tryon) and (settings.products_tryon_dir / image_tryon).is_file()
        if display_ok:
            image_url: str | None = f"/files/products/display/{image_display}"
        elif tryon_ok:
            image_url = f"/files/products/tryon/{image_tryon}"
        else:
            image_url = None

        items.append(
            {
                "product_id": row["product_id"],
                "name": row["name"],
                "category": row["category"],
                "subcategory": row["subcategory"] or "",
                "color": row["color"] or "",
                "material": row["material"] or "",
                "fit": row["fit"] or "合身",
                "season": row["season"] or "四季",
                "style_tags": [t for t in (row["style_tags"] or "").split(",") if t],
                "sizes_in_stock": in_stock,
                "price": price,
                "description": row["description"] or "",
                "tryon_ready": tryon_ok,
                "image_url": image_url,
            }
        )

    if not items:
        return []

    def season_hit(item: dict[str, Any]) -> int:
        if not season:
            return 0
        if item["season"] == "四季":
            return 1
        return 1 if any(ch in item["season"] for ch in season) else 0

    def intent_hit(item: dict[str, Any]) -> int:
        return 1 if matches_target(item, target_item) else 0

    def has_affordable_pair(subset: list[dict[str, Any]]) -> bool:
        top_prices = [p["price"] for p in subset if p["category"] == "上装"]
        bottom_prices = [p["price"] for p in subset if p["category"] == "下装"]
        if not top_prices or not bottom_prices:
            return False
        if budget is None:
            return True
        return min(top_prices) + min(bottom_prices) <= budget + 0.001

    def has_tryon_pair(subset: list[dict[str, Any]]) -> bool:
        return any(
            p["category"] == "上装" and p["tryon_ready"] for p in subset
        ) and any(p["category"] == "下装" and p["tryon_ready"] for p in subset)

    if season:
        seasonal = [p for p in items if season_hit(p)]
        if (
            len(seasonal) >= MIN_SEASONAL_CANDIDATES
            and has_affordable_pair(seasonal)
            and has_tryon_pair(seasonal)
            and (not target_item or any(intent_hit(p) for p in seasonal))
        ):
            items = seasonal

    def sort_key(item: dict[str, Any]) -> tuple:
        style_hits = sum(1 for tag in item["style_tags"] if tag in pref)
        return (
            -intent_hit(item),
            -season_hit(item),
            -style_hits,
            0 if item["tryon_ready"] else 1,
            item["price"],
            item["product_id"],
        )

    items.sort(key=sort_key)
    return items[:limit]


def get_summary(settings: Settings, conn: sqlite3.Connection) -> dict[str, Any]:
    on_sale_rows = conn.execute(
        "SELECT product_id, image_tryon FROM products WHERE status = '在售'"
    ).fetchall()
    missing = 0
    for row in on_sale_rows:
        name = row["image_tryon"] or ""
        if not name or not (settings.products_tryon_dir / name).is_file():
            missing += 1
    today = date.today().isoformat()
    usage = conn.execute("SELECT count FROM tryon_usage WHERE day = ?", (today,)).fetchone()
    return {
        "on_sale": len(on_sale_rows),
        "missing_tryon_image": missing,
        "tryon_today": usage["count"] if usage else 0,
        "daily_limit": settings.daily_tryon_limit,
    }
