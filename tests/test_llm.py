"""百炼 OpenAI 兼容客户端与 JSON 解析工具单测（用 httpx.MockTransport，不发真实请求）。"""

from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest

from app.services.llm import DashScopeClient, LLMError, parse_json_loose


def test_chat_sends_payload_and_parses_content(settings):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": " 好的 "}}]}
        )

    s = replace(settings, dashscope_api_key="sk-test", qwen_enable_thinking=False)
    client = DashScopeClient(s, transport=httpx.MockTransport(handler))
    text = client.chat(
        model="qwen3.7-flash",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.1,
        max_tokens=16,
    )
    assert text == "好的"
    assert captured["url"] == s.dashscope_base_url + "/chat/completions"
    assert captured["auth"] == "Bearer sk-test"
    payload = captured["json"]
    assert payload["model"] == "qwen3.7-flash"
    assert payload["max_tokens"] == 16
    assert payload["enable_thinking"] is False


def test_chat_enable_thinking_override(settings):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    s = replace(settings, dashscope_api_key="sk-test")
    client = DashScopeClient(s, transport=httpx.MockTransport(handler))
    client.chat(model="m", messages=[], enable_thinking=True)
    assert captured["json"]["enable_thinking"] is True


def test_chat_http_error_raises_llm_error(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"error": {"code": "InvalidApiKey", "message": "bad key"}}
        )

    s = replace(settings, dashscope_api_key="sk-test")
    client = DashScopeClient(s, transport=httpx.MockTransport(handler))
    with pytest.raises(LLMError) as excinfo:
        client.chat(model="qwen3.7-flash", messages=[{"role": "user", "content": "hi"}])
    assert "InvalidApiKey" in str(excinfo.value)


def test_chat_without_api_key_raises(settings):
    with pytest.raises(LLMError):
        DashScopeClient(settings).chat(model="qwen3.7-flash", messages=[])


def test_parse_json_loose_variants():
    assert parse_json_loose('{"a": 1}') == {"a": 1}
    assert parse_json_loose('```json\n{"a": 2}\n```') == {"a": 2}
    assert parse_json_loose('说明文字 {"a": 3} 结尾') == {"a": 3}
    with pytest.raises(ValueError):
        parse_json_loose("完全不是 JSON")
