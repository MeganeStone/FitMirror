"""生成虚拟测试商品数据（CSV + 占位商品图）并导入本地库。

用法（项目根目录）：
    .venv\\Scripts\\python.exe scripts\\seed_mock_data.py

产物（全部在 data/，不进 Git）：
    data/mock/products_mock.csv
    data/products/display/<编号>_display.png
    data/products/tryon/<编号>_tryon.png
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import db_session, init_db  # noqa: E402
from app.services import catalog  # noqa: E402

CSV_HEADER = [
    "商品编号", "商品名称", "品类", "子品类", "颜色", "材质", "版型", "季节",
    "风格标签", "尺码库存", "价格", "卖点描述", "商品展示图", "试衣规范图", "上架状态",
]

COLOR_HEX = {
    "白": "#f2f2ee",
    "黑": "#26272b",
    "浅蓝": "#9dbedd",
    "藏青": "#20324f",
    "卡其": "#c2a97c",
    "深灰": "#474c55",
    "灰": "#8d929b",
    "燕麦色": "#d8cab2",
    "军绿": "#5b6349",
    "棕色": "#7a5338",
    "驼色": "#b78a5c",
    "深蓝": "#27395a",
}

W, H = 600, 800
TOP_KINDS = {
    "T恤": "tee", "衬衫": "shirt", "针织衫": "knit", "卫衣": "hoodie",
    "夹克": "jacket", "西装": "blazer", "大衣": "coat",
}
BOTTOM_KINDS = {"休闲裤": "pants", "西裤": "pants", "牛仔裤": "jeans", "短裤": "shorts"}


def P(pid: str, name: str, cat: str, sub: str, color: str, material: str, fit: str,
      season: str, tags: str, stock: str, price: int, desc: str,
      *, display: bool = True, tryon: bool = True) -> dict[str, Any]:
    return {
        "id": pid, "name": name, "cat": cat, "sub": sub, "color": color,
        "material": material, "fit": fit, "season": season, "tags": tags,
        "stock": stock, "price": price, "desc": desc, "display": display, "tryon": tryon,
    }


PRODUCTS: list[dict[str, Any]] = [
    # 上装
    P("TS001", "纯棉圆领T恤", "上装", "T恤", "白", "精梳纯棉", "合身", "夏季", "休闲|简约", "M:3|L:4|XL:2", 129, "230g 精梳棉，亲肤透气，基础百搭"),
    P("TS002", "重磅落肩T恤", "上装", "T恤", "黑", "重磅棉", "宽松", "夏季", "街头|休闲", "L:2|XL:3|XXL:1", 159, "落肩廓形，单穿有型"),
    P("SH001", "牛津纺长袖衬衫", "上装", "衬衫", "浅蓝", "纯棉牛津纺", "合身", "春秋", "通勤|简约", "M:2|L:3|XL:1", 219, "细腻牛津纺，挺括不易皱，通勤百搭"),
    P("SH002", "格纹法兰绒衬衫", "上装", "衬衫", "棕色", "法兰绒", "宽松", "秋冬", "复古|休闲", "L:2|XL:2", 259, "复古格纹，磨毛保暖", tryon=False),
    P("KN001", "半高领针织衫", "上装", "针织衫", "深灰", "羊毛混纺", "合身", "秋冬", "通勤|简约", "M:1|L:2|XL:2", 329, "半高领设计，修饰颈部线条", tryon=False),
    P("HD001", "连帽抽绳卫衣", "上装", "卫衣", "燕麦色", "棉涤混纺", "宽松", "春秋", "休闲|运动", "L:3|XL:2", 199, "内里毛圈，柔软有型"),
    P("JK001", "多袋工装夹克", "外套", "夹克", "军绿", "斜纹棉", "宽松", "春秋", "街头|休闲", "L:1|XL:2", 399, "立体多袋，硬挺有型"),
    P("JK002", "飞行员夹克", "外套", "夹克", "藏青", "涤纶面料", "合身", "秋冬", "街头|复古", "M:1|L:2|XL:1", 459, "短款版型，拉长腿部比例"),
    P("BL001", "休闲西装外套", "外套", "西装", "深灰", "羊毛混纺", "修身", "秋冬", "商务|通勤", "L:1|XL:1", 699, "无结构便西，通勤约会两相宜", tryon=False),
    P("CO001", "双面呢短大衣", "外套", "大衣", "驼色", "羊毛双面呢", "宽松", "冬季", "通勤|商务", "L:1|XL:1", 899, "经典驼色，挺括保暖", tryon=False),
    P("SW001", "圆领针织开衫", "上装", "针织衫", "藏青", "棉线混纺", "宽松", "春秋", "休闲|复古", "L:2|XL:1", 289, "开襟设计，可叠穿可单穿"),
    # 下装
    P("PT001", "修身通勤休闲裤", "下装", "休闲裤", "黑", "棉氨混纺", "修身", "四季", "通勤|商务", "M:2|L:2|XL:2", 259, "弹力面料，修身不紧绷"),
    P("PT002", "抽绳束脚裤", "下装", "休闲裤", "深灰", "涤棉混纺", "宽松", "春秋", "休闲|运动", "L:2|XL:2", 189, "松紧腰头，活动自如"),
    P("PT003", "卡其直筒休闲裤", "下装", "休闲裤", "卡其", "棉氨混纺", "直筒", "春秋", "通勤|休闲", "L:2|XL:2", 239, "直筒版型修饰腿型，垂感好"),
    P("PT004", "垂感阔腿西裤", "下装", "西裤", "黑", "垂感聚酯", "阔腿", "秋冬", "通勤|商务", "L:1|XL:2", 329, "高腰阔腿，垂顺显高"),
    P("JN001", "直筒深色牛仔裤", "下装", "牛仔裤", "深蓝", "丹宁布", "直筒", "四季", "休闲|复古", "M:2|L:3|XL:1", 299, "深色水洗，经典直筒"),
    P("JN002", "宽松水洗牛仔裤", "下装", "牛仔裤", "浅蓝", "丹宁布", "宽松", "春秋", "街头|复古", "L:2|XL:2", 319, "复古水洗，宽松落感"),
    P("PT005", "多袋工装裤", "下装", "休闲裤", "军绿", "斜纹棉", "宽松", "春秋", "街头|休闲", "L:1|XL:2", 279, "多袋设计，工装风必备"),
    P("ST001", "纯棉五分短裤", "下装", "短裤", "卡其", "纯棉斜纹", "宽松", "夏季", "休闲", "L:2|XL:2", 149, "及膝五分长度，清爽透气", tryon=False),
    # 鞋 / 配饰（暂无图，用来演示「无展示图」状态）
    P("FS001", "经典小白鞋", "鞋", "板鞋", "白", "头层牛皮", "合身", "四季", "休闲|简约", "40:1|41:2|42:1", 399, "百搭小白鞋，软底舒适", display=False, tryon=False),
    P("AC001", "针扣真皮皮带", "配饰", "皮带", "棕色", "头层牛皮", "合身", "四季", "商务|通勤", "均码:3", 129, "头层牛皮，经典针扣", display=False, tryon=False),
]


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _shade(rgb: tuple[int, int, int], factor: float = 0.70) -> tuple[int, int, int]:
    return tuple(int(max(0, min(255, c * factor))) for c in rgb)  # type: ignore[return-value]


def _tint(rgb: tuple[int, int, int], factor: float = 1.2) -> tuple[int, int, int]:
    return tuple(int(max(0, min(255, c * factor + 8))) for c in rgb)  # type: ignore[return-value]


def draw_top(kind: str, color_hex: str) -> Image.Image:
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    fill = _hex_to_rgb(color_hex)
    line = _shade(fill)
    lw = 4

    short_sleeve = kind == "tee"
    body_bottom = 716 if kind == "coat" else 640

    # 袖子（先画，衣身盖住袖根）
    if short_sleeve:
        left_sleeve = [(182, 196), (106, 230), (86, 350), (166, 366)]
        right_sleeve = [(418, 196), (494, 230), (514, 350), (434, 366)]
    else:
        left_sleeve = [(182, 196), (96, 240), (72, 540), (146, 552), (172, 340)]
        right_sleeve = [(418, 196), (504, 240), (528, 540), (454, 552), (428, 340)]
    for poly in (left_sleeve, right_sleeve):
        d.polygon(poly, fill=fill, outline=line, width=lw)

    # 衣身
    d.rounded_rectangle([178, 180, 422, body_bottom], radius=28, fill=fill, outline=line, width=lw)
    # 下摆线
    d.line([(192, body_bottom - 18), (408, body_bottom - 18)], fill=line, width=2)

    cx = 300
    if kind == "shirt":
        d.polygon([(258, 182), (300, 254), (342, 182)], fill=(255, 255, 255), outline=line, width=lw)
        d.polygon([(258, 182), (300, 254), (274, 266), (232, 198)], fill=fill, outline=line, width=lw)
        d.polygon([(342, 182), (300, 254), (326, 266), (368, 198)], fill=fill, outline=line, width=lw)
        d.line([(300, 254), (300, body_bottom - 20)], fill=line, width=3)
        for y in range(304, body_bottom - 44, 68):
            d.ellipse([cx - 6, y - 6, cx + 6, y + 6], fill=(250, 250, 248), outline=line)
        d.rectangle([342, 344, 392, 394], outline=line, width=2)
    elif kind == "tee":
        d.arc([250, 164, 350, 232], start=0, end=180, fill=line, width=lw)
    elif kind == "knit":
        d.arc([250, 164, 350, 232], start=0, end=180, fill=line, width=lw)
        d.line([(186, 600), (414, 600)], fill=line, width=2)
    elif kind == "hoodie":
        d.pieslice([232, 130, 368, 268], start=180, end=360, fill=fill, outline=line, width=lw)
        d.arc([256, 158, 344, 246], start=0, end=180, fill=line, width=lw)
        d.line([(286, 246), (282, 330)], fill=line, width=3)
        d.line([(314, 246), (318, 330)], fill=line, width=3)
        d.rounded_rectangle([238, 470, 362, 572], radius=14, fill=_tint(fill, 0.96), outline=line, width=2)
    elif kind == "jacket":
        d.rounded_rectangle([262, 166, 338, 206], radius=12, fill=_shade(fill, 0.86), outline=line, width=lw)
        d.line([(300, 206), (300, body_bottom - 20)], fill=line, width=3)
        d.rectangle([226, 330, 272, 372], outline=line, width=2)
        d.rectangle([328, 330, 374, 372], outline=line, width=2)
    elif kind in {"blazer", "coat"}:
        d.polygon([(252, 182), (300, 336), (262, 324), (226, 208)], fill=_shade(fill, 0.84), outline=line, width=lw)
        d.polygon([(348, 182), (300, 336), (338, 324), (374, 208)], fill=_shade(fill, 0.84), outline=line, width=lw)
        for y in (388, 456):
            d.ellipse([cx - 7, y - 7, cx + 7, y + 7], fill=_shade(fill, 0.55), outline=line)
        d.line([(230, 520), (280, 520)], fill=line, width=2)
        d.line([(320, 520), (370, 520)], fill=line, width=2)

    return img


def draw_bottom(kind: str, color_hex: str) -> Image.Image:
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    fill = _hex_to_rgb(color_hex)
    line = _shade(fill)
    lw = 4

    leg_bottom = 430 if kind == "shorts" else 706
    left = [(200, 196), (300, 196), (292, 330), (272, leg_bottom), (176, leg_bottom), (196, 330)]
    right = [(300, 196), (400, 196), (404, 330), (424, leg_bottom), (328, leg_bottom), (308, 330)]
    d.polygon(left, fill=fill, outline=line, width=lw)
    d.polygon(right, fill=fill, outline=line, width=lw)
    # 腰头
    d.rectangle([200, 150, 400, 196], fill=fill, outline=line, width=lw)
    d.line([(200, 172), (400, 172)], fill=line, width=2)

    if kind == "jeans":
        d.arc([204, 198, 266, 262], start=0, end=90, fill=line, width=2)
        d.arc([334, 198, 396, 262], start=90, end=180, fill=line, width=2)
        d.line([(300, 196), (300, 300)], fill=line, width=2)
        d.line([(224, 380), (368, 380)], fill=_tint(fill, 1.25), width=2)
    elif kind == "pants":
        d.line([(248, 226), (228, leg_bottom - 12)], fill=_tint(fill, 1.22), width=2)
        d.line([(352, 226), (372, leg_bottom - 12)], fill=_tint(fill, 1.22), width=2)
    elif kind == "shorts":
        d.line([(200, 360), (292, 360)], fill=_tint(fill, 1.2), width=2)
        d.line([(308, 360), (400, 360)], fill=_tint(fill, 1.2), width=2)

    return img


def render_image(product: dict[str, Any]) -> Image.Image | None:
    color_hex = COLOR_HEX.get(product["color"], "#9ca3af")
    if product["cat"] in {"上装", "外套"} and product["sub"] in TOP_KINDS:
        return draw_top(TOP_KINDS[product["sub"]], color_hex)
    if product["cat"] == "下装" and product["sub"] in BOTTOM_KINDS:
        return draw_bottom(BOTTOM_KINDS[product["sub"]], color_hex)
    return None


def _to_csv_row(product: dict[str, Any]) -> list[Any]:
    return [
        product["id"], product["name"], product["cat"], product["sub"], product["color"],
        product["material"], product["fit"], product["season"], product["tags"], product["stock"],
        product["price"], product["desc"],
        f"{product['id']}_display.png" if product["display"] else "",
        f"{product['id']}_tryon.png" if product["tryon"] else "",
        "在售",
    ]


def main() -> None:
    settings = get_settings()
    init_db(settings)

    mock_dir = settings.data_dir / "mock"
    mock_dir.mkdir(parents=True, exist_ok=True)
    csv_path = mock_dir / "products_mock.csv"

    images_written = 0
    for product in PRODUCTS:
        img = render_image(product)
        if img is None:
            continue
        if product["display"]:
            img.save(settings.products_display_dir / f"{product['id']}_display.png")
            images_written += 1
        if product["tryon"]:
            img.save(settings.products_tryon_dir / f"{product['id']}_tryon.png")
            images_written += 1

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        writer.writerows(_to_csv_row(p) for p in PRODUCTS)

    with db_session(settings) as conn:
        result = catalog.import_products(settings, conn, csv_path.name, csv_path.read_bytes())

    print(f"mock CSV : {csv_path}")
    print(f"商品图    : {images_written} 张，写入 {settings.products_display_dir} / {settings.products_tryon_dir}")
    print(
        f"导入结果  : total={result['total']} created={result['created']} "
        f"updated={result['updated']} skipped={result['skipped']}"
    )
    for err in result["errors"]:
        print(f"  第 {err['line']} 行：{err['message']}")


if __name__ == "__main__":
    main()
