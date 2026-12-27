"""API 请求 / 响应模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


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


class BodyObservationSchema(BaseModel):
    build: str = ""
    shoulder: str = ""
    proportion: str = ""
    skin_tone: str = ""


class PhotoCheckSchema(BaseModel):
    usable: bool
    checked: bool = True
    is_full_body: bool = True
    is_front_facing: bool = True
    single_person: bool = True
    lighting_ok: bool = True
    hands_visible: bool = True
    occluded: bool = False
    issues: list[str] = Field(default_factory=list)
    body_observation: BodyObservationSchema = Field(default_factory=BodyObservationSchema)
    styling_hints: list[str] = Field(default_factory=list)


class PhotoUploadResponse(BaseModel):
    session_id: str
    expires_at: str
    photo_check: PhotoCheckSchema


class RecommendationRequest(BaseModel):
    session_id: str | None = None
    height_cm: float = Field(ge=150, le=200)
    weight_kg: float = Field(ge=40, le=150)
    occasion: Literal["通勤", "约会", "朋友聚会", "日常休闲", "正式场合"]
    style_preference: list[str] = Field(default_factory=list, max_length=5)
    budget: float | None = Field(default=None, ge=50, le=100000)
    notes: str = Field(default="", max_length=100)
    # 购买意向（可选）：想买的单品、季节意向、厚薄偏好；不填则按当前季节 + 店铺地区推荐
    # 「外套 / 裤子」为通用兜底选项（前端已细分为羽绒服/大衣/夹克/西装/风衣与各类裤装）
    target_item: Literal[
        "T恤", "衬衫", "Polo衫", "针织衫", "卫衣", "打底衫",
        "外套", "羽绒服", "大衣", "夹克", "西装", "风衣",
        "裤子", "休闲裤", "牛仔裤", "西裤", "工装裤", "运动裤", "短裤",
        "鞋", "配饰",
    ] | None = None
    season_intent: Literal["春秋", "夏", "冬"] | None = None
    thickness: Literal["薄款", "常规", "厚款"] | None = None
    exclude_outfit_ids: list[str] = Field(default_factory=list, max_length=20)


class RecommendationProfileSchema(BaseModel):
    height_cm: float
    weight_kg: float
    bmi: float
    build: str
    occasion: str
    summary: str
    season: str = ""
    region: str = ""
    target_item: str | None = None
    season_intent: str | None = None
    thickness: str | None = None


class SizeAdviceSchema(BaseModel):
    top_size: str | None
    bottom_size: str | None
    notes: list[str] = Field(default_factory=list)


class OutfitItemSchema(BaseModel):
    product_id: str
    name: str
    role: str
    color: str
    recommended_size: str
    price: float
    image_url: str | None
    reason: str


class OutfitSchema(BaseModel):
    outfit_id: str
    name: str
    style: str
    items: list[OutfitItemSchema]
    price_total: float
    reason: str
    tips: list[str] = Field(default_factory=list)
    tryon_supported: bool
    tryon_unsupported_reason: str | None


class RecommendationResponse(BaseModel):
    recommendation_id: str
    degraded: bool
    profile: RecommendationProfileSchema
    size_advice: SizeAdviceSchema
    outfits: list[OutfitSchema]


class TryOnCreateRequest(BaseModel):
    session_id: str
    outfit_id: str


class TryOnCreateResponse(BaseModel):
    task_id: str
    status: str
    result_url: str | None = None


class TryOnErrorSchema(BaseModel):
    code: str
    message: str


class TryOnTaskResponse(BaseModel):
    task_id: str
    status: str
    stage_text: str
    result_url: str | None = None
    error: TryOnErrorSchema | None = None
