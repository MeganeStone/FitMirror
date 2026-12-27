"""顾客端接口：全身照上传（本地校验 + 压缩 + 视觉预检）、照片预览。"""

from __future__ import annotations

import io

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

from app.config import Settings
from app.db import db_session
from app.errors import api_error
from app.schemas import PhotoUploadResponse, RecommendationRequest, RecommendationResponse
from app.services import agent, photo_check
from app.services.sessions import SessionStore

router = APIRouter(prefix="/api", tags=["customer"])

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MIN_PHOTO_SIDE = 300
MAX_PHOTO_SIDE = 2048
VLM_MAX_SIDE = 1024
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _flatten_to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def _process_photo(content: bytes) -> bytes:
    """校验并压缩为 JPEG（长边 ≤ 2048），返回 JPEG 字节。"""
    try:
        with Image.open(io.BytesIO(content)) as img:
            if img.format not in ALLOWED_FORMATS:
                raise api_error(
                    400,
                    "PHOTO_FORMAT_UNSUPPORTED",
                    "图片格式不支持，请上传 JPG / PNG / WEBP 照片",
                )
            img.load()
            image = ImageOps.exif_transpose(img)
            width, height = image.size
            if min(width, height) < MIN_PHOTO_SIDE:
                raise api_error(
                    400,
                    "PHOTO_TOO_SMALL",
                    f"照片分辨率过低（{width}×{height}），短边需不小于 {MIN_PHOTO_SIDE}px，请重新拍摄",
                )
            image = _flatten_to_rgb(image)
            if max(width, height) > MAX_PHOTO_SIDE:
                image.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE), Image.LANCZOS)
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=88, optimize=True)
            return out.getvalue()
    except HTTPException:
        raise
    except Exception as exc:  # Pillow 解析异常类型较多，统一转为格式错误
        raise api_error(
            400, "PHOTO_FORMAT_UNSUPPORTED", "无法解析图片，请上传 JPG / PNG / WEBP 照片"
        ) from exc


def _resize_for_vlm(jpeg_bytes: bytes) -> bytes:
    """给视觉模型看的缩略图（长边 ≤ 1024），降低 token 与延迟。"""
    try:
        with Image.open(io.BytesIO(jpeg_bytes)) as img:
            image = img.convert("RGB")
            image.thumbnail((VLM_MAX_SIDE, VLM_MAX_SIDE), Image.LANCZOS)
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=82)
            return out.getvalue()
    except Exception:
        return jpeg_bytes


@router.post("/sessions/photos", response_model=PhotoUploadResponse)
def upload_photo(request: Request, file: UploadFile = File(...)) -> dict:
    settings = _settings(request)
    sessions: SessionStore = request.app.state.sessions
    content = file.file.read()
    if not content:
        raise api_error(400, "PHOTO_FORMAT_UNSUPPORTED", "上传的文件为空")
    if len(content) > MAX_PHOTO_BYTES:
        raise api_error(400, "PHOTO_TOO_LARGE", "照片不能超过 10MB，请压缩后重试")

    jpeg_bytes = _process_photo(content)

    session = sessions.create()
    photo_path = sessions.session_dir(session.session_id) / "person.jpg"
    photo_path.parent.mkdir(parents=True, exist_ok=True)
    photo_path.write_bytes(jpeg_bytes)
    session.photo_path = photo_path

    session.photo_check = photo_check.precheck(settings, _resize_for_vlm(jpeg_bytes))
    return {
        "session_id": session.session_id,
        "expires_at": session.expires_at.isoformat(timespec="seconds"),
        "photo_check": session.photo_check,
    }


@router.post("/recommendations", response_model=RecommendationResponse)
def create_recommendation(request: Request, payload: RecommendationRequest) -> dict:
    """生成 2~3 套搭配推荐（候选筛选 → LLM → 校验重试 → 规则降级）。"""
    settings = _settings(request)
    sessions: SessionStore = request.app.state.sessions
    session = None
    if payload.session_id:
        session = sessions.get(payload.session_id)
        if session is None:
            raise api_error(400, "SESSION_NOT_FOUND", "会话不存在或已过期，请重新开始")

    styles = [s.strip() for s in payload.style_preference if s.strip()][:5]
    with db_session(settings) as conn:
        try:
            result = agent.recommend(
                settings,
                conn,
                height_cm=payload.height_cm,
                weight_kg=payload.weight_kg,
                occasion=payload.occasion,
                style_preference=styles,
                budget=payload.budget,
                notes=payload.notes.strip(),
                photo_check=session.photo_check if session else None,
                exclude_outfit_ids=payload.exclude_outfit_ids,
            )
        except agent.NoCandidateProductsError as exc:
            raise api_error(422, "NO_CANDIDATE_PRODUCTS", str(exc)) from exc

    if session is not None:
        session.recommendation = result
        session.outfits = {outfit["outfit_id"]: outfit for outfit in result["outfits"]}
    return result


@router.get("/sessions/{session_id}/photo")
def get_session_photo(session_id: str, request: Request) -> FileResponse:
    sessions: SessionStore = request.app.state.sessions
    session = sessions.get(session_id)
    if session is None:
        raise api_error(404, "SESSION_NOT_FOUND", "会话不存在或已过期")
    if session.photo_path is None or not session.photo_path.is_file():
        raise api_error(404, "SESSION_PHOTO_REQUIRED", "当前会话没有可用全身照")
    return FileResponse(session.photo_path, media_type="image/jpeg")
