"""API 请求 / 响应模型。"""

from __future__ import annotations

from pydantic import BaseModel


class SizeStock(BaseModel):
    size: str
    stock: int


class ImportErrorItem(BaseModel):
    line: int
    message: str


class ImportResult(BaseModel):
    batch_id: int
    total: int
    created: int
    updated: int
    skipped: int
    errors: list[ImportErrorItem]


class ProductItem(BaseModel):
    product_id: str
    name: str
    category: str
    subcategory: str
    color: str
    material: str
    fit: str
    season: str
    style_tags: list[str]
    price: float
    description: str
    image_display: str
    image_tryon: str
    status: str
    sizes: list[SizeStock]
    stock_total: int
    image_display_exists: bool
    image_tryon_exists: bool
    tryon_ready: bool


class ProductListResponse(BaseModel):
    items: list[ProductItem]
    total: int


class SummaryResponse(BaseModel):
    on_sale: int
    missing_tryon_image: int
    tryon_today: int
    daily_limit: int
    store_url: str
