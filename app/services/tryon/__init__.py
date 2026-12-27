"""虚拟试衣 Provider 工厂。"""

from __future__ import annotations

from app.config import Settings
from app.services.tryon.aidge import AidgeProvider
from app.services.tryon.base import (
    TryOnGarment,
    TryOnInput,
    TryOnOutput,
    TryOnProvider,
    TryOnProviderError,
)
from app.services.tryon.mock import MockProvider

__all__ = [
    "AidgeProvider",
    "MockProvider",
    "TryOnGarment",
    "TryOnInput",
    "TryOnOutput",
    "TryOnProvider",
    "TryOnProviderError",
    "get_provider",
]


def get_provider(settings: Settings) -> TryOnProvider:
    name = (settings.tryon_provider or "aidge").strip().lower()
    if name == "mock":
        return MockProvider()
    if name in {"aidge", "aidge_aitryon"}:
        return AidgeProvider(settings)
    raise TryOnProviderError(f"不支持的 TRYON_PROVIDER：{settings.tryon_provider}")
