"""M1：全身照上传（本地校验 + 压缩），视觉预检解析与降级，会话生命周期测试。"""

from __future__ import annotations

import io
from dataclasses import replace
from datetime import datetime, timedelta

from PIL import Image, ImageDraw

from app.services import llm, photo_check


def make_jpeg(width: int = 800, height: int = 1200, color=(120, 140, 170)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([width // 4, height // 4, width * 3 // 4, height * 3 // 4], fill=(40, 60, 90))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def upload(client, content: bytes, filename: str = "person.jpg", content_type: str = "image/jpeg"):
    return client.post(
        "/api/sessions/photos", files={"file": (filename, content, content_type)}
    )


def test_upload_photo_without_api_key_degrades_to_unchecked(client, settings):
    resp = upload(client, make_jpeg())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["session_id"]
    check = body["photo_check"]
    assert check["usable"] is True
    assert check["checked"] is False
    assert check["issues"] == []

    saved_path = settings.tmp_dir / body["session_id"] / "person.jpg"
    assert saved_path.is_file()
    saved = Image.open(saved_path)
    assert saved.format == "JPEG"
    assert max(saved.size) <= 2048

    preview = client.get(f"/api/sessions/{body['session_id']}/photo")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("image/jpeg")


def test_oversized_photo_is_resized_to_2048(client, settings):
    resp = upload(client, make_jpeg(3000, 4000))
    assert resp.status_code == 200, resp.text
    sid = resp.json()["session_id"]
    saved = Image.open(settings.tmp_dir / sid / "person.jpg")
    assert max(saved.size) == 2048
    assert saved.size == (1536, 2048)


def test_transparent_png_is_flattened_to_jpeg(client, settings):
    img = Image.new("RGBA", (800, 1200), (200, 60, 60, 128))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    resp = upload(client, buf.getvalue(), filename="person.png", content_type="image/png")
    assert resp.status_code == 200, resp.text
    saved = Image.open(settings.tmp_dir / resp.json()["session_id"] / "person.jpg")
    assert saved.format == "JPEG"
    assert saved.mode == "RGB"


def test_non_image_returns_400(client):
    resp = upload(client, b"this is not an image", filename="a.jpg")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "PHOTO_FORMAT_UNSUPPORTED"


def test_gif_format_is_rejected(client):
    img = Image.new("RGB", (800, 1200), (100, 100, 100))
    buf = io.BytesIO()
    img.save(buf, format="GIF")
    resp = upload(client, buf.getvalue(), filename="person.gif", content_type="image/gif")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "PHOTO_FORMAT_UNSUPPORTED"


def test_too_small_photo_returns_400(client):
    resp = upload(client, make_jpeg(200, 200))
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "PHOTO_TOO_SMALL"
    assert "分辨率" in error["message"]


def test_too_large_file_returns_400(client):
    resp = upload(client, b"\x00" * (10 * 1024 * 1024 + 1))
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "PHOTO_TOO_LARGE"


def test_empty_file_returns_400(client):
    resp = upload(client, b"")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "PHOTO_FORMAT_UNSUPPORTED"


def test_unknown_session_photo_returns_404(client):
    resp = client.get("/api/sessions/not-exist/photo")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "SESSION_NOT_FOUND"


def test_expired_session_removes_photo(client, settings):
    resp = upload(client, make_jpeg())
    sid = resp.json()["session_id"]
    session = client.app.state.sessions.get(sid)
    assert session is not None
    session.expires_at = datetime.now() - timedelta(seconds=1)

    again = client.get(f"/api/sessions/{sid}/photo")
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "SESSION_NOT_FOUND"
    assert not (settings.tmp_dir / sid).exists()


# ---------- 视觉预检解析 / 降级（用假客户端，不发起真实网络请求） ----------


class FakeClient:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict] = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return self.content


class RaisingClient:
    def chat(self, **kwargs):
        raise llm.LLMError("网络超时")


def test_precheck_uses_vision_model_and_parses(settings):
    s = replace(settings, dashscope_api_key="sk-test")
    model_output = (
        '```json\n{"usable": false, "is_full_body": false, "single_person": true, '
        '"issues": ["照片只拍到膝盖，需要正面全身照"], '
        '"body_observation": {"build": "标准"}, "styling_hints": []}\n```'
    )
    fake = FakeClient(model_output)
    result = photo_check.precheck(s, b"\xff\xd8fake-jpeg", client=fake)

    assert result["usable"] is False
    assert result["checked"] is True
    assert result["issues"] == ["照片只拍到膝盖，需要正面全身照"]
    assert result["body_observation"]["build"] == "标准"

    call = fake.calls[0]
    assert call["model"] == s.qwen_vl_model
    message_content = call["messages"][1]["content"]
    assert message_content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_precheck_degrades_when_model_output_is_not_json(settings):
    s = replace(settings, dashscope_api_key="sk-test")
    result = photo_check.precheck(s, b"fake", client=FakeClient("抱歉，我无法处理这张图片"))
    assert result["usable"] is True
    assert result["checked"] is False
    assert result["issues"] == []


def test_precheck_degrades_when_client_raises(settings):
    s = replace(settings, dashscope_api_key="sk-test")
    result = photo_check.precheck(s, b"fake", client=RaisingClient())
    assert result["usable"] is True
    assert result["checked"] is False


def test_parse_result_clears_issues_when_usable():
    result = photo_check.parse_result('{"usable": true, "issues": ["无关紧要的小问题"]}')
    assert result["usable"] is True
    assert result["checked"] is True
    assert result["issues"] == []


def test_parse_result_adds_default_issue_when_unusable_without_issues():
    result = photo_check.parse_result('{"usable": false}')
    assert result["usable"] is False
    assert len(result["issues"]) == 1
    assert "正面全身照" in result["issues"][0]


def test_upload_returns_model_issues_when_precheck_rejects(client, monkeypatch):
    rejected = {
        "usable": False,
        "checked": True,
        "issues": ["检测到画面中有两个人，请单独拍摄"],
    }
    monkeypatch.setattr(
        "app.services.photo_check.precheck", lambda settings, data: rejected
    )
    resp = upload(client, make_jpeg())
    assert resp.status_code == 200
    check = resp.json()["photo_check"]
    assert check["usable"] is False
    assert check["issues"] == ["检测到画面中有两个人，请单独拍摄"]
