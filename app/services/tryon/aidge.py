"""阿里云 Aidge「AiTryOn 虚拟试穿」Provider（同步接口，Bearer API Key）。

文档：https://help.aliyun.com/zh/aidge/api-aidge-2026-04-28-aitryon
- 输入：ModelImageUrl（人物公网 URL）+ ClothImageUrl（逗号分隔的商品图 URL，最多 2 张）+ ClothType + Resolution(1K)
- 多件搭配：TryonType=multitryon（上装 + 下装）
- 输出：Data.ImageUrl（临时链接，需立即下载转存）
- 计费：1K 0.4 元/张，仅成功计费
"""

from __future__ import annotations

from typing import Any

import httpx

from app.config import Settings
from app.services.tryon.base import TryOnInput, TryOnOutput, TryOnProviderError

CLOTH_TYPE_BY_ROLE = {"top": "tops", "bottom": "bottoms"}
AIDGE_ACTION = "AiTryOn"
AIDGE_VERSION = "2026-04-28"
COST_YUAN_1K = 0.4


class AidgeProvider:
    name = "aidge"

    def __init__(
        self,
        settings: Settings,
        *,
        timeout: float = 150.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._timeout = timeout
        self._transport = transport

    def _build_payload(self, request: TryOnInput) -> dict[str, Any]:
        if not request.person_url:
            raise TryOnProviderError("缺少人物图公网 URL（请检查 OSS 配置）")
        cloth_urls: list[str] = []
        cloth_types: list[str] = []
        for garment in request.garments:
            if not garment.url:
                raise TryOnProviderError("缺少商品图公网 URL（请检查 OSS 配置）")
            cloth_urls.append(garment.url)
            cloth_type = CLOTH_TYPE_BY_ROLE.get(garment.role)
            if cloth_type and cloth_type not in cloth_types:
                cloth_types.append(cloth_type)
        if not cloth_urls:
            raise TryOnProviderError("缺少要试穿的单品图")

        payload: dict[str, Any] = {
            "ModelImageUrl": request.person_url,
            "ClothImageUrl": ",".join(cloth_urls),
            "Resolution": "1K",
            "TryonType": "multitryon" if len(cloth_urls) > 1 else "singletryon",
            "Mode": self._settings.aidge_mode or "plus",
            "Quality": self._settings.aidge_quality or "high",
        }
        if cloth_types:
            payload["ClothType"] = ",".join(cloth_types)
        return payload

    def generate(self, request: TryOnInput) -> TryOnOutput:
        if not self._settings.aidge_api_key:
            raise TryOnProviderError("未配置 AIDGE_API_KEY")
        payload = self._build_payload(request)
        url = self._settings.aidge_base_url.rstrip("/") + "/"
        headers = {
            "Authorization": f"Bearer {self._settings.aidge_api_key}",
            "Content-Type": "application/json",
        }
        params = {"Action": AIDGE_ACTION, "Version": AIDGE_VERSION}

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                resp = client.post(url, headers=headers, params=params, json=payload)
        except httpx.TimeoutException as exc:
            raise TryOnProviderError("AI 试衣服务响应超时，请稍后重试", code="TRYON_TIMEOUT") from exc
        except httpx.HTTPError as exc:
            raise TryOnProviderError(f"请求 Aidge 接口失败：{exc}") from exc

        try:
            data = resp.json()
        except ValueError as exc:
            raise TryOnProviderError(f"Aidge 返回非 JSON（HTTP {resp.status_code}）") from exc

        if resp.status_code != 200 or not data.get("Success"):
            code = data.get("Code") or resp.status_code
            message = data.get("Message") or "AI 试衣服务返回失败"
            raise TryOnProviderError(f"Aidge 试衣失败（{code}）：{message}")

        result = data.get("Data") or {}
        image_url = result.get("ImageUrl")
        if not image_url:
            raise TryOnProviderError("Aidge 返回结果缺少 ImageUrl")

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                img_resp = client.get(image_url)
        except httpx.HTTPError as exc:
            raise TryOnProviderError(f"下载试衣结果失败：{exc}") from exc
        if img_resp.status_code != 200 or not img_resp.content:
            raise TryOnProviderError(f"下载试衣结果失败（HTTP {img_resp.status_code}）")

        return TryOnOutput(
            image_bytes=img_resp.content,
            cost_yuan=COST_YUAN_1K,
            provider_task_id=data.get("RequestId"),
        )
