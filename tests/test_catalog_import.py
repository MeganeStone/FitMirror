"""M0：商品 CSV / XLSX 导入、校验、幂等更新、查询与概览接口测试。"""

from __future__ import annotations

import io
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "templates" / "products_import_template.csv"

HEADER = (
    "商品编号,商品名称,品类,子品类,颜色,材质,版型,季节,风格标签,"
    "尺码库存,价格,卖点描述,商品展示图,试衣规范图,上架状态"
)
ROW_SHIRT = (
    "SH001,牛津纺长袖衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤|简约,"
    "M:2|L:3|XL:1,219,细腻牛津纺 挺括不易皱,T_shirt.jpg,SH001_t.jpg,在售"
)
ROW_PANTS = (
    "PT003,卡其直筒休闲裤,下装,休闲裤,卡其,棉氨混纺,直筒,春秋,通勤|休闲,"
    "L:2|XL:2,239,直筒版型 修饰腿型,PT003_d.jpg,,在售"
)


def make_csv(*rows: str, header: str = HEADER) -> bytes:
    return ("\n".join([header, *rows]) + "\n").encode("utf-8-sig")


def post_import(client, content: bytes, filename: str = "products.csv"):
    return client.post(
        "/api/admin/products/import",
        files={"file": (filename, content, "application/octet-stream")},
    )


def test_template_file_imports_cleanly(client):
    resp = post_import(client, TEMPLATE_PATH.read_bytes(), "products_import_template.csv")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 2
    assert body["created"] == 2
    assert body["updated"] == 0
    assert body["skipped"] == 0
    assert body["errors"] == []

    items = client.get("/api/admin/products").json()["items"]
    by_id = {item["product_id"]: item for item in items}
    assert set(by_id) == {"SH001", "PT003"}

    shirt = by_id["SH001"]
    assert shirt["name"] == "牛津纺长袖衬衫"
    assert shirt["category"] == "上装"
    assert shirt["style_tags"] == ["通勤", "简约"]
    assert shirt["price"] == 219
    assert shirt["sizes"] == [
        {"size": "M", "stock": 2},
        {"size": "L", "stock": 3},
        {"size": "XL", "stock": 1},
    ]
    assert shirt["stock_total"] == 6
    # 测试环境里没有图片文件
    assert shirt["image_display_exists"] is False
    assert shirt["image_tryon_exists"] is False
    assert shirt["tryon_ready"] is False


def test_import_reports_row_errors_with_line_numbers(client):
    content = make_csv(
        ROW_SHIRT,  # 第 2 行：合法
        "SH002,坏价格衬衫,上装,衬衫,白,纯棉,合身,春秋,通勤,M:1,abc,描述,,,在售",  # 第 3 行
        "PT001,错品类裤子,裤子,休闲裤,黑,纯棉,直筒,春秋,休闲,L:1,199,描述,,,在售",  # 第 4 行
        ",缺编号衬衫,上装,衬衫,白,纯棉,合身,春秋,通勤,M:1,199,描述,,,在售",  # 第 5 行
        "PT002,坏库存长裤,下装,休闲裤,黑,纯棉,直筒,春秋,休闲,L-2,199,描述,,,在售",  # 第 6 行
    )
    resp = post_import(client, content)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 5
    assert body["created"] == 1
    assert body["skipped"] == 4
    assert [err["line"] for err in body["errors"]] == [3, 4, 5, 6]
    messages = " | ".join(err["message"] for err in body["errors"])
    assert "价格" in messages
    assert "品类" in messages
    assert "商品编号" in messages
    assert "尺码库存" in messages

    items = client.get("/api/admin/products").json()["items"]
    assert [item["product_id"] for item in items] == ["SH001"]


def test_reimport_is_idempotent_and_keeps_sizes_when_blank(client):
    first = post_import(client, make_csv(ROW_SHIRT)).json()
    assert (first["created"], first["updated"]) == (1, 0)

    # 改价格，尺码库存留空 → 保留旧库存
    updated_row = (
        "SH001,牛津纺长袖衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤|简约,"
        ",199,新描述,T_shirt.jpg,SH001_t.jpg,在售"
    )
    second = post_import(client, make_csv(updated_row)).json()
    assert (second["created"], second["updated"], second["skipped"]) == (0, 1, 0)

    shirt = client.get("/api/admin/products").json()["items"][0]
    assert shirt["price"] == 199
    assert shirt["description"] == "新描述"
    assert shirt["sizes"] == [
        {"size": "M", "stock": 2},
        {"size": "L", "stock": 3},
        {"size": "XL", "stock": 1},
    ]

    # 写 M:0 表示该码售罄
    sold_out_row = (
        "SH001,牛津纺长袖衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤|简约,"
        "M:0|L:5,199,新描述,T_shirt.jpg,SH001_t.jpg,在售"
    )
    third = post_import(client, make_csv(sold_out_row)).json()
    assert (third["created"], third["updated"]) == (0, 1)

    shirt = client.get("/api/admin/products").json()["items"][0]
    assert shirt["sizes"] == [{"size": "M", "stock": 0}, {"size": "L", "stock": 5}]
    assert shirt["stock_total"] == 5


def test_missing_tryon_filter_search_and_summary(client, settings):
    post_import(client, make_csv(ROW_SHIRT, ROW_PANTS))
    # 给 SH001 放一张试衣规范图
    (settings.products_tryon_dir / "SH001_t.jpg").write_bytes(b"fake-image")

    items = client.get("/api/admin/products").json()["items"]
    by_id = {item["product_id"]: item for item in items}
    assert by_id["SH001"]["tryon_ready"] is True
    assert by_id["PT003"]["tryon_ready"] is False

    missing = client.get("/api/admin/products", params={"missing_tryon": True}).json()
    assert missing["total"] == 1
    assert missing["items"][0]["product_id"] == "PT003"

    searched = client.get("/api/admin/products", params={"q": "衬衫"}).json()
    assert searched["total"] == 1
    assert searched["items"][0]["product_id"] == "SH001"

    summary = client.get("/api/admin/summary").json()
    assert summary["on_sale"] == 2
    assert summary["missing_tryon_image"] == 1
    assert summary["tryon_today"] == 0
    assert summary["daily_limit"] == 30
    assert summary["store_url"].startswith("http://")


def test_store_qr_returns_png_with_request_port(client):
    summary = client.get("/api/admin/summary", headers={"host": "127.0.0.1:8123"}).json()
    assert summary["store_url"].endswith(":8123")

    resp = client.get("/api/admin/qr", headers={"host": "127.0.0.1:8123"})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_missing_required_columns_returns_400(client):
    content = make_csv(ROW_SHIRT, header="商品编号,商品名称,品类,颜色")
    resp = post_import(client, content)
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "IMPORT_INVALID_CSV"
    assert "价格" in error["message"]


def test_unsupported_extension_returns_400(client):
    resp = post_import(client, b"whatever", filename="products.txt")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "IMPORT_INVALID_CSV"


def test_empty_file_returns_400(client):
    resp = post_import(client, b"")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "IMPORT_INVALID_CSV"


def test_xlsx_import(client):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(HEADER.split(","))
    sheet.append(ROW_SHIRT.split(","))
    sheet.append(
        ["JK001", "工装夹克", "外套", "夹克", "军绿", "斜纹棉", "宽松", "春秋", "街头|休闲",
         "L:1|XL:2", 399, "多口袋设计", "", "", "在售"]
    )
    buffer = io.BytesIO()
    workbook.save(buffer)

    resp = post_import(client, buffer.getvalue(), filename="products.xlsx")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 2
    assert body["created"] == 2
    assert body["skipped"] == 0

    items = client.get("/api/admin/products").json()["items"]
    assert [item["product_id"] for item in items] == ["JK001", "SH001"]
    jacket = items[0]
    assert jacket["category"] == "外套"
    assert jacket["style_tags"] == ["街头", "休闲"]
    assert jacket["sizes"] == [{"size": "L", "stock": 1}, {"size": "XL", "stock": 2}]


def test_blank_size_stock_on_new_product_has_no_size_rows(client):
    row = (
        "AC001,针扣皮带,配饰,皮带,棕色,牛皮,合身,四季,商务,"
        ",129,送礼自用皆宜,,,在售"
    )
    body = post_import(client, make_csv(row)).json()
    assert body["created"] == 1

    item = client.get("/api/admin/products").json()["items"][0]
    assert item["sizes"] == []
    assert item["stock_total"] == 0


def test_image_name_with_path_is_rejected(client):
    row = (
        "SH009,路径测试衬衫,上装,衬衫,白,纯棉,合身,四季,简约,"
        "M:1,199,描述,../evil.jpg,,在售"
    )
    body = post_import(client, make_csv(row)).json()
    assert body["created"] == 0
    assert body["skipped"] == 1
    assert "路径" in body["errors"][0]["message"]


def test_season_variants_are_normalized(client):
    rows = [
        "TS101,夏季T恤,上装,T恤,白,纯棉,合身,夏季,休闲,M:1,99,描述,,,在售",
        "TS102,四季T恤,上装,T恤,黑,纯棉,合身,四季,休闲,M:1,99,描述,,,在售",
        "TS103,秋冬卫衣,上装,卫衣,灰,棉涤,宽松,秋冬,休闲,M:1,199,描述,,,在售",
        "TS104,怪季节T恤,上装,T恤,白,纯棉,合身,梅雨,休闲,M:1,99,描述,,,在售",
    ]
    body = post_import(client, make_csv(*rows)).json()
    assert body["created"] == 3
    assert body["skipped"] == 1
    assert body["errors"][0]["line"] == 5

    seasons = {
        item["product_id"]: item["season"]
        for item in client.get("/api/admin/products").json()["items"]
    }
    assert seasons == {"TS101": "夏", "TS102": "四季", "TS103": "秋冬"}


def test_health_endpoint(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "1.0.0"
    assert body["store_name"] == "FitMirror"


def test_unknown_route_uses_error_envelope(client):
    resp = client.get("/api/not-exist")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"
