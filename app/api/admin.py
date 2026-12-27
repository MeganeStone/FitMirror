"""管理端接口：商品导入、商品列表、概览。"""

from __future__ import annotations

import io
import socket

import qrcode
from fastapi import APIRouter, File, Query, Request, UploadFile
from fastapi.responses import Response

from app.config import Settings
from app.db import db_session
from app.errors import api_error
from app.schemas import ImportResult, ProductItem, ProductListResponse, SummaryResponse
from app.services import catalog

router = APIRouter(prefix="/api/admin", tags=["admin"])

MAX_IMPORT_FILE_BYTES = 10 * 1024 * 1024


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _lan_url(port: int) -> str:
    """猜测本机局域网访问地址（手机同 WiFi 打开用）。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip = sock.getsockname()[0]
    except OSError:
        ip = "127.0.0.1"
    return f"http://{ip}:{port}"


@router.post("/products/import", response_model=ImportResult)
def import_products(request: Request, file: UploadFile = File(...)) -> dict:
    settings = _settings(request)
    filename = file.filename or "upload.csv"
    content = file.file.read()
    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise api_error(400, "IMPORT_INVALID_CSV", "导入文件不能超过 10MB")
    try:
        with db_session(settings) as conn:
            return catalog.import_products(settings, conn, filename, content)
    except catalog.ImportFileError as exc:
        raise api_error(400, "IMPORT_INVALID_CSV", str(exc)) from exc


@router.get("/products", response_model=ProductListResponse)
def list_products(
    request: Request,
    missing_tryon: bool = False,
    q: str | None = None,
    status: str | None = None,
) -> dict:
    settings = _settings(request)
    with db_session(settings) as conn:
        items = catalog.list_products(
            settings, conn, missing_tryon=missing_tryon, q=q, status=status
        )
    return {"items": items, "total": len(items)}


@router.post("/products/{product_id}/image", response_model=ProductItem)
def upload_product_image(
    request: Request,
    product_id: str,
    type: str = Query(..., description="display=展示图；tryon=试衣规范图"),
    file: UploadFile = File(...),
) -> dict:
    settings = _settings(request)
    content = file.file.read()
    try:
        with db_session(settings) as conn:
            return catalog.save_product_image(settings, conn, product_id, type, content)
    except catalog.ProductNotFoundError as exc:
        raise api_error(404, "PRODUCT_NOT_FOUND", f"商品不存在：{product_id}") from exc
    except catalog.ProductImageError as exc:
        raise api_error(400, "IMAGE_INVALID", str(exc)) from exc


@router.get("/summary", response_model=SummaryResponse)
def summary(request: Request) -> dict:
    settings = _settings(request)
    with db_session(settings) as conn:
        data = catalog.get_summary(settings, conn)
    return {**data, "store_url": _lan_url(request.url.port or settings.port)}


@router.get("/qr")
def store_qr(request: Request) -> Response:
    """返回店内访问地址（局域网）的二维码 PNG：可展示在管理页给顾客扫，或打印贴收银台。"""
    settings = _settings(request)
    image = qrcode.make(_lan_url(request.url.port or settings.port))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return Response(
        content=buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"}
    )
