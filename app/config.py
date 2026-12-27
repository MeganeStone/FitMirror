"""应用配置：从环境变量 / .env 读取。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path = BASE_DIR / "data"
    templates_dir: Path = BASE_DIR / "templates"
    static_dir: Path = BASE_DIR / "app" / "static"

    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_text_model: str = "qwen3.8-flash"
    qwen_vl_model: str = "qwen3.7-flash"
    qwen_enable_thinking: bool = False
    # 推荐时是否把顾客全身照（压缩到长边 1024）一并给推荐模型看；需推荐模型支持图片输入
    qwen_recommend_photo: bool = True

    tryon_provider: str = "aidge"
    aidge_base_url: str = "https://aidge.cn-beijing.aliyuncs.com"
    aidge_api_key: str = ""
    aidge_mode: str = "plus"
    aidge_quality: str = "high"

    oss_endpoint: str = ""
    oss_bucket: str = ""
    oss_access_key_id: str = ""
    oss_access_key_secret: str = ""
    oss_signed_url_ttl_seconds: int = 600

    store_name: str = "FitMirror"
    store_region: str = "中国"

    daily_tryon_limit: int = 30
    session_tryon_limit: int = 3
    session_ttl_minutes: int = 30
    result_retention_hours: int = 24
    allow_nonstandard_tryon: bool = False

    host: str = "0.0.0.0"
    port: int = 8000

    @property
    def db_path(self) -> Path:
        return self.data_dir / "store.db"

    @property
    def products_display_dir(self) -> Path:
        return self.data_dir / "products" / "display"

    @property
    def products_tryon_dir(self) -> Path:
        return self.data_dir / "products" / "tryon"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def generated_dir(self) -> Path:
        return self.data_dir / "generated"

    def ensure_dirs(self) -> None:
        for directory in (
            self.data_dir,
            self.products_display_dir,
            self.products_tryon_dir,
            self.tmp_dir,
            self.generated_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    load_dotenv(BASE_DIR / ".env", override=False)
    data_dir_raw = os.getenv("DATA_DIR", "").strip()
    data_dir = Path(data_dir_raw) if data_dir_raw else BASE_DIR / "data"
    return Settings(
        data_dir=data_dir,
        dashscope_api_key=os.getenv("DASHSCOPE_API_KEY", "").strip(),
        dashscope_base_url=os.getenv(
            "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        ).strip(),
        qwen_text_model=os.getenv("QWEN_TEXT_MODEL", "qwen3.8-flash").strip(),
        qwen_vl_model=os.getenv("QWEN_VL_MODEL", "qwen3.7-flash").strip(),
        qwen_enable_thinking=_env_bool("QWEN_ENABLE_THINKING", False),
        qwen_recommend_photo=_env_bool("QWEN_RECOMMEND_PHOTO", True),
        tryon_provider=os.getenv("TRYON_PROVIDER", "aidge").strip(),
        aidge_base_url=os.getenv("AIDGE_BASE_URL", "https://aidge.cn-beijing.aliyuncs.com").strip(),
        aidge_api_key=os.getenv("AIDGE_API_KEY", "").strip(),
        aidge_mode=os.getenv("AIDGE_MODE", "plus").strip(),
        aidge_quality=os.getenv("AIDGE_QUALITY", "high").strip(),
        oss_endpoint=os.getenv("OSS_ENDPOINT", "").strip(),
        oss_bucket=os.getenv("OSS_BUCKET", "").strip(),
        oss_access_key_id=os.getenv("OSS_ACCESS_KEY_ID", "").strip(),
        oss_access_key_secret=os.getenv("OSS_ACCESS_KEY_SECRET", "").strip(),
        oss_signed_url_ttl_seconds=_env_int("OSS_SIGNED_URL_TTL_SECONDS", 600),
        store_name=os.getenv("STORE_NAME", "FitMirror").strip() or "FitMirror",
        store_region=os.getenv("STORE_REGION", "中国").strip() or "中国",
        daily_tryon_limit=_env_int("DAILY_TRYON_LIMIT", 30),
        session_tryon_limit=_env_int("SESSION_TRYON_LIMIT", 3),
        session_ttl_minutes=_env_int("SESSION_TTL_MINUTES", 30),
        result_retention_hours=_env_int("RESULT_RETENTION_HOURS", 24),
        allow_nonstandard_tryon=_env_bool("ALLOW_NONSTANDARD_TRYON", False),
        host=os.getenv("HOST", "0.0.0.0").strip(),
        port=_env_int("PORT", 8000),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
