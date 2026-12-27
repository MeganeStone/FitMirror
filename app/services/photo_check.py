"""全身照预检：用视觉模型（qwen3.7-flash）判断照片是否可用于试衣，并给出中性的体型观察。"""

from __future__ import annotations

import base64
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app.config import Settings
from app.services.llm import DashScopeClient, LLMError, parse_json_loose

SYSTEM_PROMPT = """你是男装店的试衣照片质检员。只做客观判断，不评价外貌，不推测身份。

请检查这张照片是否符合 AI 虚拟试衣的输入要求：
1. 画面中有且仅有一个人（单人）
2. 正面全身照：从头顶到脚部完整入镜，站姿自然（非侧身、坐姿、躺姿、半身、特写）
3. 手部完整可见，手臂自然垂放，无交叉遮挡，不拿包或手机挡住身体
4. 面部和身体无明显遮挡（不戴墨镜/口罩、无明显遮挡物）
5. 光线充足、画面清晰（不过暗、不过曝、不严重模糊）

同时给出中性的体型观察（仅用于搭配建议，用词必须客观中性）：
- build：偏瘦 / 标准 / 偏壮 / 微胖 / 壮实 之一
- shoulder：肩宽偏窄 / 肩宽适中 / 肩宽偏宽 之一
- proportion：上下身比例观察（如「均匀」「上身偏长」「下身偏长」）
- skin_tone：肤色倾向（如「自然偏白」「自然」「偏深」）
- styling_hints：0~3 条简短搭配提示（如「浅色上装能提亮气色」）

如果照片不可用（usable=false），issues 中必须给出 1~3 条可操作的中文整改建议，例如：
「检测到画面中有两个人，请单独拍摄」「照片只拍到膝盖，需要正面全身照」「光线偏暗，请面向光源重拍」「手臂交叉遮挡了衣服，请自然垂放」。

严格按以下 JSON 结构输出，不要输出 Markdown 代码块或任何多余文字：
{"usable": true, "is_full_body": true, "is_front_facing": true, "single_person": true, "lighting_ok": true, "hands_visible": true, "occluded": false, "issues": [], "body_observation": {"build": "标准", "shoulder": "肩宽适中", "proportion": "均匀", "skin_tone": "自然"}, "styling_hints": ["..."]}"""


class BodyObservation(BaseModel):
    build: str = ""
    shoulder: str = ""
    proportion: str = ""
    skin_tone: str = ""


class PhotoCheckResult(BaseModel):
    usable: bool = True
    checked: bool = True
    is_full_body: bool = True
    is_front_facing: bool = True
    single_person: bool = True
    lighting_ok: bool = True
    hands_visible: bool = True
    occluded: bool = False
    issues: list[str] = Field(default_factory=list)
    body_observation: BodyObservation = Field(default_factory=BodyObservation)
    styling_hints: list[str] = Field(default_factory=list)


def unchecked_result() -> dict[str, Any]:
    """未检查 / 检查失败时的放行结果（不阻塞流程）。"""
    return PhotoCheckResult(usable=True, checked=False).model_dump()


def parse_result(text: str) -> dict[str, Any]:
    """解析并校验视觉模型输出；不合法时抛 ValueError / ValidationError。"""
    data = parse_json_loose(text)
    if not isinstance(data, dict):
        raise ValueError("模型输出不是 JSON 对象")
    data.pop("checked", None)
    result = PhotoCheckResult.model_validate(data)
    if result.usable:
        result.issues = []
    elif not result.issues:
        result.issues = ["照片不符合试衣要求，请重新拍摄一张正面全身照"]
    return result.model_dump()


def precheck(
    settings: Settings,
    jpeg_bytes: bytes,
    *,
    client: DashScopeClient | None = None,
) -> dict[str, Any]:
    """调用视觉模型检查照片；未配置 Key 或调用/解析异常时返回 checked=False 的放行结果。"""
    if not settings.dashscope_api_key:
        return unchecked_result()
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode("ascii")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "请检查这张照片并按要求的 JSON 输出。"},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]
    client = client or DashScopeClient(settings)
    try:
        text = client.chat(
            model=settings.qwen_vl_model,
            messages=messages,
            temperature=0.1,
            max_tokens=1500,
        )
        return parse_result(text)
    except (LLMError, ValueError, ValidationError):
        return unchecked_result()
