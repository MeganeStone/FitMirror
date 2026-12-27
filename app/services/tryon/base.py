"""虚拟试衣 Provider 抽象：输入人物图 + 单品图，输出试穿效果图字节。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class TryOnGarment:
    """一件待试穿的单品图。"""

    role: str  # top / bottom
    product_id: str
    data: bytes  # 试衣规范图字节（本地）
    url: str | None = None  # 公网可访问 URL（云端 API 必需）


@dataclass
class TryOnInput:
    person_data: bytes
    person_url: str | None
    garments: list[TryOnGarment] = field(default_factory=list)


@dataclass
class TryOnOutput:
    image_bytes: bytes
    cost_yuan: float = 0.0
    provider_task_id: str | None = None


class TryOnProviderError(Exception):
    """试衣服务调用失败。"""

    def __init__(self, message: str, code: str = "TRYON_PROVIDER_ERROR") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class TryOnProvider(Protocol):
    name: str

    def generate(self, request: TryOnInput) -> TryOnOutput: ...
