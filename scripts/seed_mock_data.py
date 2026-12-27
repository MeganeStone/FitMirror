"""生成虚拟测试商品数据（CSV + 占位商品图）并导入本地库。

用法（项目根目录）：
    .venv\\Scripts\\python.exe scripts\\seed_mock_data.py

商品图优先级：若 data/mock/gen/ 下放了生成好的真实感商品图（如 KN002.jpg、
KN001_tryon.jpg），优先使用并转成 JPEG（长边 ≤ 2048）；否则回退到 Pillow 绘制的占位平铺图。

产物（全部在 data/，不进 Git）：
    data/mock/products_mock.csv
    data/products/display/<编号>_display.jpg|png
    data/products/tryon/<编号>_tryon.jpg|png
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
    "米白": "#ece6da",
    "焦糖": "#a8672f",
    "奶白": "#f3efe6",
    "浅灰": "#c9ccd1",
    "炭灰": "#3c3f45",
    "黑白条": "#e8e8e4",
}

W, H = 600, 800
TOP_KINDS = {
    "T恤": "tee", "衬衫": "shirt", "Polo衫": "shirt", "针织衫": "knit", "卫衣": "hoodie",
    "夹克": "jacket", "西装": "blazer", "大衣": "coat", "风衣": "coat",
}
BOTTOM_KINDS = {"休闲裤": "pants", "西裤": "pants", "牛仔裤": "jeans", "运动裤": "pants", "短裤": "shorts"}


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
    P("SH002", "格纹法兰绒衬衫", "上装", "衬衫", "棕色", "法兰绒", "宽松", "秋冬", "复古|休闲", "L:2|XL:2", 259, "复古格纹，磨毛保暖"),
    P("KN001", "半高领针织衫", "上装", "针织衫", "深灰", "羊毛混纺", "合身", "秋冬", "通勤|简约", "M:1|L:2|XL:2", 329, "半高领设计，修饰颈部线条"),
    P("HD001", "连帽抽绳卫衣", "上装", "卫衣", "燕麦色", "棉涤混纺", "宽松", "春秋", "休闲|运动", "L:3|XL:2", 199, "内里毛圈，柔软有型"),
    P("JK001", "多袋工装夹克", "外套", "夹克", "军绿", "斜纹棉", "宽松", "春秋", "街头|休闲", "L:1|XL:2", 399, "立体多袋，硬挺有型"),
    P("JK002", "飞行员夹克", "外套", "夹克", "藏青", "涤纶面料", "合身", "秋冬", "街头|复古", "M:1|L:2|XL:1", 459, "短款版型，拉长腿部比例"),
    P("BL001", "休闲西装外套", "外套", "西装", "深灰", "羊毛混纺", "修身", "秋冬", "商务|通勤", "L:1|XL:1", 699, "无结构便西，通勤约会两相宜", tryon=False),
    P("CO001", "双面呢短大衣", "外套", "大衣", "驼色", "羊毛双面呢", "宽松", "冬季", "通勤|商务", "L:1|XL:1", 899, "经典驼色，挺括保暖", tryon=False),
    P("SW001", "圆领针织开衫", "上装", "针织衫", "藏青", "棉线混纺", "宽松", "春秋", "休闲|复古", "L:2|XL:1", 289, "开襟设计，可叠穿可单穿"),
    # ---- 冬季新品（真实感生成图放在 data/mock/gen/）----
    P("KN002", "麻花粗针毛衣", "上装", "针织衫", "驼色", "羊毛混纺", "宽松", "秋冬", "通勤|复古", "M:1|L:2|XL:2", 399, "粗针麻花纹路，厚实保暖"),
    P("KN003", "半高领羊绒混纺毛衣", "上装", "针织衫", "燕麦色", "羊绒混纺", "合身", "冬季", "简约|通勤", "M:1|L:2|XL:1", 459, "半高领罗纹收口，亲肤保暖"),
    P("SW002", "麻花针织开衫", "上装", "针织衫", "深灰", "羊毛混纺", "宽松", "秋冬", "休闲|复古", "L:2|XL:1", 339, "复古麻花纹，可单穿可叠穿"),
    P("HD002", "加绒连帽卫衣", "上装", "卫衣", "深灰", "加绒棉涤", "宽松", "冬季", "休闲|运动", "L:2|XL:2", 269, "内里加绒锁温，冬季休闲首选"),
    P("SH003", "灯芯绒长袖衬衫", "上装", "衬衫", "焦糖", "灯芯绒", "宽松", "秋冬", "复古|休闲", "L:2|XL:2", 239, "灯芯绒肌理，秋冬叠穿"),
    P("TS003", "长袖纯棉打底T恤", "上装", "T恤", "黑", "精梳纯棉", "合身", "秋冬", "简约|通勤", "M:2|L:2|XL:2", 149, "长袖打底，柔软亲肤"),
    P("PO001", "长袖珠地棉Polo衫", "上装", "Polo衫", "藏青", "珠地纯棉", "合身", "春秋", "商务|通勤", "M:1|L:2|XL:2", 229, "经典珠地网眼，通勤休闲两相宜"),
    P("TS004", "德绒保暖打底衫", "上装", "T恤", "黑", "德绒混纺", "合身", "秋冬", "简约|通勤", "M:2|L:2|XL:1", 169, "轻薄发热，贴身保暖打底"),
    # ---- 清爽年轻线（真实感生成图放在 data/mock/gen/）----
    P("TS005", "重磅纯棉白T", "上装", "T恤", "白", "240g 精梳棉", "宽松", "四季", "简约|休闲", "L:3|XL:3|XXL:1", 119, "240g 重磅白T，单穿叠穿都挺括"),
    P("KN004", "奶白色圆领针织毛衣", "上装", "针织衫", "奶白", "羊毛混纺", "宽松", "冬季", "简约|通勤", "M:1|L:2|XL:1", 389, "柔和奶白，干净显气色"),
    P("HD003", "浅灰重磅连帽卫衣", "上装", "卫衣", "浅灰", "400g 重磅棉", "宽松", "秋冬", "街头|休闲", "L:2|XL:2", 259, "重磅毛圈，挺括不塌"),
    P("SH004", "浅蓝水洗牛仔衬衫", "上装", "衬衫", "浅蓝", "水洗丹宁", "宽松", "秋冬", "复古|休闲", "L:2|XL:2", 249, "水洗蓝调，单穿叠穿都清爽"),
    P("KN005", "黑白条纹圆领毛衣", "上装", "针织衫", "黑白条", "棉腈混纺", "宽松", "秋冬", "简约|休闲", "L:2|XL:1", 299, "经典条纹，年轻有活力"),
    P("JK003", "羊羔绒翻领夹克", "外套", "夹克", "米白", "羊羔绒", "宽松", "冬季", "休闲|街头", "L:1|XL:2", 529, "羊羔绒内里，温暖有型", tryon=False),
    P("CO002", "双排扣羊毛大衣", "外套", "大衣", "深灰", "羊毛混纺", "合身", "冬季", "商务|通勤", "L:1|XL:1", 799, "双排扣设计，挺括保暖", tryon=False),
    P("CO003", "轻薄羽绒服", "外套", "羽绒服", "黑", "90 白鸭绒", "合身", "冬季", "通勤|休闲", "L:1|XL:2", 659, "轻盈保暖不臃肿", tryon=False),
    P("JK004", "中长款翻领风衣", "外套", "风衣", "卡其", "棉涤斜纹", "合身", "春秋", "通勤|商务", "L:1|XL:2", 599, "经典双排扣，防风挺括", tryon=False),
    P("CO004", "奶白色短款面包羽绒服", "外套", "羽绒服", "奶白", "90 白鸭绒", "宽松", "冬季", "休闲|街头", "L:1|XL:2", 599, "短款面包廓形，显高减龄", tryon=False),
    # 下装
    P("PT001", "修身通勤休闲裤", "下装", "休闲裤", "黑", "棉氨混纺", "修身", "四季", "通勤|商务", "M:2|L:2|XL:2", 259, "弹力面料，修身不紧绷"),
    P("PT002", "抽绳束脚裤", "下装", "休闲裤", "深灰", "涤棉混纺", "宽松", "春秋", "休闲|运动", "L:2|XL:2", 189, "松紧腰头，活动自如"),
    P("PT003", "卡其直筒休闲裤", "下装", "休闲裤", "卡其", "棉氨混纺", "直筒", "春秋", "通勤|休闲", "L:2|XL:2", 239, "直筒版型修饰腿型，垂感好"),
    P("PT004", "垂感阔腿西裤", "下装", "西裤", "黑", "垂感聚酯", "阔腿", "秋冬", "通勤|商务", "L:1|XL:2", 329, "高腰阔腿，垂顺显高"),
    P("JN001", "直筒深色牛仔裤", "下装", "牛仔裤", "深蓝", "丹宁布", "直筒", "四季", "休闲|复古", "M:2|L:3|XL:1", 299, "深色水洗，经典直筒"),
    P("JN002", "宽松水洗牛仔裤", "下装", "牛仔裤", "浅蓝", "丹宁布", "宽松", "春秋", "街头|复古", "L:2|XL:2", 319, "复古水洗，宽松落感"),
    P("PT005", "多袋工装裤", "下装", "休闲裤", "军绿", "斜纹棉", "宽松", "春秋", "街头|休闲", "L:1|XL:2", 279, "多袋设计，工装风必备"),
    P("ST001", "纯棉五分短裤", "下装", "短裤", "卡其", "纯棉斜纹", "宽松", "夏季", "休闲", "L:2|XL:2", 149, "及膝五分长度，清爽透气", tryon=False),
    P("PT006", "加绒直筒休闲裤", "下装", "休闲裤", "黑", "加绒棉氨混纺", "直筒", "冬季", "通勤|休闲", "L:2|XL:2", 299, "加绒保暖，直筒显瘦"),
    P("PT007", "灯芯绒直筒裤", "下装", "休闲裤", "棕色", "灯芯绒", "直筒", "秋冬", "复古|休闲", "L:2|XL:2", 279, "灯芯绒面料，复古有质感"),
    P("JN003", "加绒直筒牛仔裤", "下装", "牛仔裤", "深蓝", "加绒丹宁", "直筒", "冬季", "休闲|复古", "L:2|XL:2", 329, "内里加绒，寒冬不臃肿"),
    P("PT008", "毛呢阔腿西裤", "下装", "西裤", "深灰", "毛呢混纺", "阔腿", "秋冬", "通勤|商务", "L:1|XL:2", 359, "毛呢垂顺，通勤保暖"),
    P("PT009", "针织束脚运动裤", "下装", "运动裤", "深灰", "针织棉", "合身", "四季", "休闲|运动", "L:2|XL:2", 199, "弹力针织，束脚利落"),
    P("PT010", "米白色加绒直筒休闲裤", "下装", "休闲裤", "米白", "加绒棉氨", "直筒", "冬季", "简约|通勤", "L:2|XL:2", 299, "米白干净提亮，加绒不臃肿"),
    P("PT011", "浅灰垂感阔腿卫裤", "下装", "运动裤", "浅灰", "垂感棉涤", "阔腿", "秋冬", "街头|休闲", "L:2|XL:2", 269, "垂感阔腿，松弛有型"),
    P("JN004", "浅蓝加绒直筒牛仔裤", "下装", "牛仔裤", "浅蓝", "加绒丹宁", "直筒", "秋冬", "休闲|复古", "L:2|XL:2", 329, "浅蓝水洗，加绒保暖"),
    P("PT012", "炭灰多袋工装裤", "下装", "休闲裤", "炭灰", "斜纹棉", "宽松", "秋冬", "街头|休闲", "L:1|XL:2", 299, "多袋设计，束脚显腿长"),
    # 鞋 / 配饰
    P("FS001", "经典小白鞋", "鞋", "板鞋", "白", "头层牛皮", "合身", "四季", "休闲|简约", "40:1|41:2|42:1", 399, "百搭小白鞋，软底舒适", display=False, tryon=False),
    P("AC001", "针扣真皮皮带", "配饰", "皮带", "棕色", "头层牛皮", "合身", "四季", "商务|通勤", "均码:3", 129, "头层牛皮，经典针扣", display=False, tryon=False),
    P("FS002", "加绒切尔西靴", "鞋", "靴子", "黑", "头层牛皮", "合身", "冬季", "休闲|通勤", "40:1|41:2|42:2", 469, "加绒内里，防滑耐磨", tryon=False),
    P("AC002", "格纹羊毛围巾", "配饰", "围巾", "灰", "羊毛", "合身", "冬季", "休闲|简约", "均码:3", 159, "经典格纹，冬日点缀", tryon=False),
    P("FS003", "德比商务皮鞋", "鞋", "皮鞋", "黑", "头层牛皮", "合身", "四季", "通勤|商务", "40:1|41:2|42:2", 499, "经典德比鞋型，商务百搭", tryon=False),
    P("AC003", "罗纹针织毛线帽", "配饰", "帽子", "深灰", "羊毛混纺", "合身", "冬季", "休闲|街头", "均码:3", 89, "罗纹针织，保暖百搭", tryon=False),
    P("FS004", "米白复古德训鞋", "鞋", "板鞋", "米白", "绒面拼接牛皮", "合身", "四季", "休闲|复古", "40:1|41:2|42:2", 369, "德训鞋型，干净复古百搭", tryon=False),
    P("AC004", "黑色弯檐棒球帽", "配饰", "帽子", "黑", "纯棉斜纹", "合身", "四季", "街头|休闲", "均码:3", 99, "弯檐修饰脸型，轻松减龄", tryon=False),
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


GEN_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def _generated_source(settings, pid: str, kind: str) -> Path | None:
    """在 data/mock/gen/ 下查找生成好的商品图；找不到返回 None（回退 Pillow 占位图）。"""
    gen_dir = settings.data_dir / "mock" / "gen"
    if kind == "display":
        stems = [f"{pid}_display", pid, f"{pid}_tryon"]
    else:
        stems = [f"{pid}_tryon", pid, f"{pid}_display"]
    for stem in stems:
        for ext in GEN_EXTENSIONS:
            path = gen_dir / (stem + ext)
            if path.is_file():
                return path
    return None


def _save_generated_jpeg(source: Path, target: Path) -> None:
    """把生成图统一转为 JPEG（长边 ≤ 2048，满足试衣接口 256–2049px、≤10MB 的要求）。"""
    with Image.open(source) as img:
        image = img.convert("RGB")
    if max(image.size) > 2048:
        image.thumbnail((2048, 2048), Image.LANCZOS)
    image.save(target, format="JPEG", quality=90, optimize=True)


def _to_csv_row(product: dict[str, Any], names: dict[str, str]) -> list[Any]:
    return [
        product["id"], product["name"], product["cat"], product["sub"], product["color"],
        product["material"], product["fit"], product["season"], product["tags"], product["stock"],
        product["price"], product["desc"],
        names.get("display", ""),
        names.get("tryon", ""),
        "在售",
    ]


def main() -> None:
    settings = get_settings()
    init_db(settings)

    mock_dir = settings.data_dir / "mock"
    mock_dir.mkdir(parents=True, exist_ok=True)
    csv_path = mock_dir / "products_mock.csv"

    images_written = 0
    image_names: dict[str, dict[str, str]] = {}
    for product in PRODUCTS:
        pid = product["id"]
        names = {"display": "", "tryon": ""}
        for kind, enabled, target_dir in (
            ("display", product["display"], settings.products_display_dir),
            ("tryon", product["tryon"], settings.products_tryon_dir),
        ):
            if not enabled:
                continue
            gen = _generated_source(settings, pid, kind)
            if gen is not None:
                filename = f"{pid}_{kind}.jpg"
                _save_generated_jpeg(gen, target_dir / filename)
            else:
                img = render_image(product)
                if img is None:
                    continue
                filename = f"{pid}_{kind}.png"
                img.save(target_dir / filename)
            names[kind] = filename
            images_written += 1
        image_names[pid] = names

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        writer.writerows(_to_csv_row(p, image_names[p["id"]]) for p in PRODUCTS)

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
