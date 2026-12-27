"""M1：管理页商品图上传（展示图 / 试衣规范图）测试。"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

HEADER = (
    "商品编号,商品名称,品类,子品类,颜色,材质,版型,季节,风格标签,"
    "尺码库存,价格,卖点描述,商品展示图,试衣规范图,上架状态"
)
ROWS = [
    "SH001,牛津纺长袖衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤|简约,"
    "M:2|L:3|XL:1,219,细腻牛津纺 挺括不易皱,SH001_d.jpg,SH001_t.jpg,在售",
    "PT003,卡其直筒休闲裤,下装,休闲裤,卡其,棉氨混纺,直筒,春秋,通勤|休闲,"
    "L:2|XL:2,239,直筒版型 修饰腿型,PT003_d.jpg,,在售",
]


def make_csv() -> bytes:
    return ("\n".join([HEADER, *ROWS]) + "\n").encode("utf-8-sig")


def import_products(client) -> None:
    resp = client.post(
        "/api/admin/products/import",
        files={"file": ("products.csv", make_csv(), "text/csv")},
    )
    assert resp.status_code == 200, resp.text


def make_img_bytes(
    size: tuple[int, int] = (800, 1000),
    fmt: str = "JPEG",
    mode: str = "RGB",
    color: tuple[int, ...] = (180, 100, 80),
) -> bytes:
    fill = color + ((255,) if mode == "RGBA" else ())
    img = Image.new(mode, size, fill)
    draw = ImageDraw.Draw(img)
    w, h = size
    if mode == "RGBA":
        draw.rectangle([w // 2, 0, w, h], fill=(60, 90, 140, 0))  # 右半边透明
    else:
        draw.rectangle([w // 4, h // 4, w * 3 // 4, h * 3 // 4], fill=(40, 60, 90))
        draw.line([(0, 0), (w, h)], fill=(230, 230, 230), width=6)
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(buf, format="JPEG", quality=90)
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def upload_image(client, product_id: str, image_type: str, content: bytes, filename: str = "img.png"):
    return client.post(
        f"/api/admin/products/{product_id}/image?type={image_type}",
        files={"file": (filename, content, "image/png")},
    )


def test_upload_display_image(client, settings):
    import_products(client)
    resp = upload_image(client, "SH001", "display", make_img_bytes(fmt="PNG"))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["image_display"] == "SH001_display.jpg"
    assert body["image_display_exists"] is True
    assert body["tryon_ready"] is False
    assert (settings.products_display_dir / "SH001_display.jpg").is_file()


def test_upload_tryon_image_makes_product_ready_and_updates_summary(client, settings):
    import_products(client)
    assert client.get("/api/admin/summary").json()["missing_tryon_image"] == 2

    resp = upload_image(client, "PT003", "tryon", make_img_bytes(fmt="PNG", mode="RGBA"))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["image_tryon"] == "PT003_tryon.jpg"
    assert body["tryon_ready"] is True

    saved = Image.open(settings.products_tryon_dir / "PT003_tryon.jpg")
    assert saved.format == "JPEG"
    assert saved.mode == "RGB"

    assert client.get("/api/admin/summary").json()["missing_tryon_image"] == 1
    missing = client.get("/api/admin/products", params={"missing_tryon": True}).json()
    assert [item["product_id"] for item in missing["items"]] == ["SH001"]


def test_upload_replaces_old_file_when_configured_name_differs(client, settings):
    import_products(client)
    old_file = settings.products_tryon_dir / "SH001_t.jpg"
    old_file.write_bytes(b"old-image")

    resp = upload_image(client, "SH001", "tryon", make_img_bytes())
    assert resp.status_code == 200, resp.text
    assert resp.json()["image_tryon"] == "SH001_tryon.jpg"
    assert not old_file.exists()
    assert (settings.products_tryon_dir / "SH001_tryon.jpg").is_file()


def test_upload_unknown_product_returns_404(client):
    resp = upload_image(client, "NOPE", "display", make_img_bytes())
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "PRODUCT_NOT_FOUND"


def test_upload_invalid_image_returns_400(client):
    import_products(client)
    resp = upload_image(client, "SH001", "tryon", b"not an image")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "IMAGE_INVALID"


def test_upload_too_small_tryon_image_returns_400(client):
    import_products(client)
    resp = upload_image(client, "SH001", "tryon", make_img_bytes(size=(120, 120), fmt="PNG"))
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "IMAGE_INVALID"
    assert "分辨率" in error["message"]


def test_upload_invalid_type_returns_400(client):
    import_products(client)
    resp = upload_image(client, "SH001", "other", make_img_bytes())
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "IMAGE_INVALID"
