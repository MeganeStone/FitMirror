"""阿里云百炼（DashScope）OpenAI 兼容接口客户端：文本与视觉对话。"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.config import Settings


class LLMError(Exception):
    """模型调用失败（网络 / HTTP 错误 / 返回结构异常）。"""


def _extract_error(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        error = data.get("error") or {}
        message = error.get("message") or data.get("message") or ""
        code = error.get("code") or data.get("code") or resp.status_code
        if message:
            return f"百炼接口错误（{code}）：{message}"
        return f"百炼接口错误（{code}）"
    except ValueError:
        return f"百炼接口错误（HTTP {resp.status_code}）"


def parse_json_loose(text: str) -> Any:
    """从模型输出中尽力解析 JSON（兼容 ```json 代码块与前后多余文字）。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise ValueError("模型输出不是合法 JSON") from None


class DashScopeClient:
    """OpenAI 兼容模式的对话客户端（同步调用，供 FastAPI 同步路由的线程池使用）。"""

    def __init__(
        self,
        settings: Settings,
        *,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._timeout = timeout
        self._transport = transport

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.2,
        max_tokens: int | None = None,
        enable_thinking: bool | None = None,
    ) -> str:
        if not self._settings.dashscope_api_key:
            raise LLMError("未配置 DASHSCOPE_API_KEY")
        url = self._settings.dashscope_base_url.rstrip("/") + "/chat/completions"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if enable_thinking is None:
            enable_thinking = self._settings.qwen_enable_thinking
        # 混合思考模型（如 qwen3.7-flash）可关闭深度思考，降低延迟与 token 消耗
        payload["enable_thinking"] = bool(enable_thinking)
        headers = {
            "Authorization": f"Bearer {self._settings.dashscope_api_key}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                resp = client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise LLMError(f"请求百炼接口失败：{exc}") from exc
        if resp.status_code != 200:
            raise LLMError(_extract_error(resp))
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("百炼返回结构异常") from exc
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return (content or "").strip()
