"""阿里云 Aidge「AiTryOn 虚拟试穿」Provider（API Key Bearer 方式，同步接口）。

文档：https://help.aliyun.com/zh/aidge/api-aidge-2026-04-28-aitryon
调用方式（参考 Aidge API Key 接入示例）：
- POST https://aidge.cn-beijing.aliyuncs.com/
- 请求头：Authorization: Bearer <AIDGE_API_KEY>、x-acs-action: AiTryOn、x-acs-version: 2026-04-28、
  x-acs-date、x-acs-signature-nonce、x-acs-content-sha256（空请求体摘要）、Accept: application/json
- 业务参数放在 URL 查询参数中（无请求体）：ModelImageUrl、ClothImageUrl（逗号分隔，最多 2 张）、
  ClothType、Resolution=1K、TryonType=singletryon|multitryon、Mode=plus、Quality=high、Format=JSON
- 响应：Success + Data.ImageUrl（临时链接，需立即下载转存）
- 计费：1K 0.4 元/张，仅成功计费
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import Settings
from app.services.tryon.base import TryOnInput, TryOnOutput, TryOnProviderError

CLOTH_TYPE_BY_ROLE = {"top": "tops", "bottom": "bottoms"}
AIDGE_ACTION = "AiTryOn"
AIDGE_VERSION = "2026-04-28"
EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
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

    def _build_params(self, request: TryOnInput) -> dict[str, str]:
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

        params: dict[str, str] = {
            "ModelImageUrl": request.person_url,
            "ClothImageUrl": ",".join(cloth_urls),
            "Resolution": "1K",
            "TryonType": "multitryon" if len(cloth_urls) > 1 else "singletryon",
            "Mode": self._settings.aidge_mode or "plus",
            "Quality": self._settings.aidge_quality or "high",
        }
        if cloth_types:
            params["ClothType"] = ",".join(cloth_types)
        return params

    def generate(self, request: TryOnInput) -> TryOnOutput:
        if not self._settings.aidge_api_key:
            raise TryOnProviderError("未配置 AIDGE_API_KEY")
        params: dict[str, str] = {"Format": "JSON", **self._build_params(request)}
        url = self._settings.aidge_base_url.rstrip("/") + "/"
        headers = {
            "Authorization": f"Bearer {self._settings.aidge_api_key}",
            "x-acs-action": AIDGE_ACTION,
            "x-acs-version": AIDGE_VERSION,
            "x-acs-date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "x-acs-signature-nonce": str(uuid.uuid4()),
            "x-acs-content-sha256": EMPTY_SHA256,
            "Accept": "application/json",
        }

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                resp = client.post(url, headers=headers, params=params)
        except httpx.TimeoutException as exc:
            raise TryOnProviderError("AI 试衣服务响应超时，请稍后重试", code="TRYON_TIMEOUT") from exc
        except httpx.HTTPError as exc:
            raise TryOnProviderError(f"请求 Aidge 接口失败：{exc}") from exc

        try:
            data: Any = resp.json()
        except ValueError as exc:
            raise TryOnProviderError(f"Aidge 返回非 JSON（HTTP {resp.status_code}）") from exc

        if resp.status_code != 200 or not isinstance(data, dict) or not data.get("Success"):
            code = data.get("Code") if isinstance(data, dict) else None
            message = data.get("Message") if isinstance(data, dict) else None
            raise TryOnProviderError(
                f"Aidge 试衣失败（{code or resp.status_code}）：{message or '未知错误'}"
            )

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
