"""M3：试衣 Provider（Mock / Aidge 请求构造与响应解析）、水印、清理工具单测。"""

from __future__ import annotations

import io
import json
import os
import time
from dataclasses import replace

import httpx
import pytest
from PIL import Image

from app.services import cleanup, tryon_service
from app.services.tryon import (
    AidgeProvider,
    MockProvider,
    TryOnGarment,
    TryOnInput,
    TryOnProviderError,
    get_provider,
)


def make_jpeg(width: int = 400, height: int = 600) -> bytes:
    img = Image.new("RGB", (width, height), (120, 140, 170))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def test_get_provider_factory(settings):
    assert isinstance(get_provider(replace(settings, tryon_provider="mock")), MockProvider)
    assert isinstance(get_provider(replace(settings, tryon_provider="aidge")), AidgeProvider)
    assert isinstance(
        get_provider(replace(settings, tryon_provider="AIDGE_AITRYON")), AidgeProvider
    )
    with pytest.raises(TryOnProviderError):
        get_provider(replace(settings, tryon_provider="unknown"))


def test_mock_provider_generate(settings):
    provider = MockProvider()
    person = make_jpeg(400, 600)
    output = provider.generate(TryOnInput(person_data=person, person_url=None, garments=[]))
    assert output.cost_yuan == 0.0
    img = Image.open(io.BytesIO(output.image_bytes))
    assert img.format == "JPEG"
    assert img.size == (400, 600)


def _aidge_settings(settings):
    return replace(
        settings,
        tryon_provider="aidge",
        aidge_base_url="https://aidge.example",
        aidge_api_key="sk-aidge-test",
    )


def test_aidge_provider_multigarment_request_and_download(settings):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "Success": True,
                    "Code": "200",
                    "Message": "success",
                    "RequestId": "req-1",
                    "Data": {"ImageUrl": "https://img.example/result.jpg"},
                },
            )
        return httpx.Response(200, content=b"RESULT-IMAGE-BYTES")

    provider = AidgeProvider(_aidge_settings(settings), transport=httpx.MockTransport(handler))
    output = provider.generate(
        TryOnInput(
            person_data=b"person",
            person_url="https://oss.test/person.jpg",
            garments=[
                TryOnGarment("top", "SH001", b"t", "https://oss.test/top.jpg"),
                TryOnGarment("bottom", "PT003", b"b", "https://oss.test/bottom.jpg"),
            ],
        )
    )

    assert output.image_bytes == b"RESULT-IMAGE-BYTES"
    assert output.cost_yuan == 0.4
    assert output.provider_task_id == "req-1"
    assert len(calls) == 2

    submit = calls[0]
    assert submit.method == "POST"
    assert submit.url.host == "aidge.example"
    assert submit.url.path == "/"
    assert submit.headers["authorization"] == "Bearer sk-aidge-test"
    assert submit.headers["x-acs-action"] == "AiTryOn"
    assert submit.headers["x-acs-version"] == "2026-04-28"
    assert submit.headers["x-acs-date"].endswith("Z")
    assert submit.headers["x-acs-signature-nonce"]
    assert submit.headers["x-acs-content-sha256"] == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert submit.headers["accept"] == "application/json"
    assert submit.content == b""  # 业务参数在查询串里，无请求体
    params = submit.url.params
    assert params["Format"] == "JSON"
    assert params["ModelImageUrl"] == "https://oss.test/person.jpg"
    assert params["ClothImageUrl"] == "https://oss.test/top.jpg,https://oss.test/bottom.jpg"
    assert params["ClothType"] == "tops,bottoms"
    assert params["TryonType"] == "multitryon"
    assert params["Resolution"] == "1K"
    assert params["Mode"] == "plus"
    assert params["Quality"] == "high"
    assert str(calls[1].url) == "https://img.example/result.jpg"


def test_aidge_provider_single_garment_uses_singletryon(settings):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            captured.update(dict(request.url.params))
            return httpx.Response(
                200, json={"Success": True, "Data": {"ImageUrl": "https://img.example/r.jpg"}}
            )
        return httpx.Response(200, content=b"IMG")

    provider = AidgeProvider(_aidge_settings(settings), transport=httpx.MockTransport(handler))
    output = provider.generate(
        TryOnInput(
            person_data=b"p",
            person_url="https://oss.test/person.jpg",
            garments=[TryOnGarment("top", "SH001", b"t", "https://oss.test/top.jpg")],
        )
    )
    assert output.image_bytes == b"IMG"
    assert captured["TryonType"] == "singletryon"
    assert captured["ClothType"] == "tops"


def test_aidge_provider_requires_public_urls(settings):
    provider = AidgeProvider(_aidge_settings(settings), transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(TryOnProviderError) as excinfo:
        provider.generate(TryOnInput(person_data=b"p", person_url=None, garments=[]))
    assert "公网 URL" in str(excinfo.value)

    with pytest.raises(TryOnProviderError) as excinfo2:
        provider.generate(
            TryOnInput(
                person_data=b"p",
                person_url="https://oss.test/person.jpg",
                garments=[TryOnGarment("top", "SH001", b"t", None)],
            )
        )
    assert "公网 URL" in str(excinfo2.value)


def test_aidge_provider_api_failure_raises(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"Success": False, "Code": "InvalidParameter", "Message": "bad image"}
        )

    provider = AidgeProvider(_aidge_settings(settings), transport=httpx.MockTransport(handler))
    with pytest.raises(TryOnProviderError) as excinfo:
        provider.generate(
            TryOnInput(
                person_data=b"p",
                person_url="https://oss.test/person.jpg",
                garments=[TryOnGarment("top", "SH001", b"t", "https://oss.test/top.jpg")],
            )
        )
    assert "InvalidParameter" in str(excinfo.value)
    assert "bad image" in str(excinfo.value)


def test_aidge_provider_without_api_key_raises(settings):
    provider = AidgeProvider(replace(settings, aidge_api_key=""))
    with pytest.raises(TryOnProviderError) as excinfo:
        provider.generate(
            TryOnInput(
                person_data=b"p",
                person_url="https://oss.test/person.jpg",
                garments=[TryOnGarment("top", "SH001", b"t", "https://oss.test/top.jpg")],
            )
        )
    assert "AIDGE_API_KEY" in str(excinfo.value)


def test_add_ai_watermark_keeps_dimensions():
    source = make_jpeg(600, 800)
    watermarked = tryon_service.add_ai_watermark(source)
    img = Image.open(io.BytesIO(watermarked))
    assert img.format == "JPEG"
    assert img.size == (600, 800)


def test_cleanup_generated_removes_only_expired(settings):
    settings.ensure_dirs()
    sub = settings.generated_dir / "sess"
    sub.mkdir(parents=True, exist_ok=True)
    old_file = sub / "old.jpg"
    new_file = sub / "new.jpg"
    old_file.write_bytes(b"old")
    new_file.write_bytes(b"new")
    old_time = time.time() - (settings.result_retention_hours + 1) * 3600
    os.utime(old_file, (old_time, old_time))

    removed = cleanup.cleanup_generated(settings)
    assert removed == 1
    assert not old_file.exists()
    assert new_file.exists()
