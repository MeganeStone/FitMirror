"""离线联调用 MockProvider：不调用任何外部服务，在人物图上加水印返回占位效果图。"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

from app.services.tryon.base import TryOnInput, TryOnOutput, TryOnProviderError


class MockProvider:
    name = "mock"

    def generate(self, request: TryOnInput) -> TryOnOutput:
        try:
            with Image.open(io.BytesIO(request.person_data)) as person:
                base = person.convert("RGB")
        except Exception as exc:
            raise TryOnProviderError(f"人物图无法解析：{exc}") from exc

        overlay = Image.new("RGB", base.size, (20, 28, 40))
        canvas = Image.blend(base, overlay, 0.18)
        draw = ImageDraw.Draw(canvas)
        bar_height = max(70, canvas.height // 12)
        draw.rectangle([0, canvas.height - bar_height, canvas.width, canvas.height], fill=(20, 28, 40))
        draw.text((24, canvas.height - bar_height + 24), "MOCK TRY-ON (offline)", fill=(255, 255, 255))

        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=88)
        return TryOnOutput(image_bytes=buf.getvalue(), cost_yuan=0.0)
