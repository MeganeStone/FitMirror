"""M2：推荐 Agent（候选筛选、结构化校验、重试、规则降级、换一批、带图推荐）与推荐接口测试。"""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from app.db import db_session, init_db
from app.services import agent, catalog
from app.services.llm import LLMError

HEADER = (
    "商品编号,商品名称,品类,子品类,颜色,材质,版型,季节,风格标签,"
    "尺码库存,价格,卖点描述,商品展示图,试衣规范图,上架状态"
)
SAMPLE_ROWS = [
    "SH001,牛津纺长袖衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤|简约,"
    "M:2|L:3|XL:1,219,通勤百搭,SH001_d.jpg,SH001_t.jpg,在售",
    "SH002,格纹法兰绒衬衫,上装,衬衫,棕色,法兰绒,宽松,秋冬,复古|休闲,"
    "L:2|XL:2,259,复古格纹,SH002_d.jpg,,在售",
    "TS001,纯棉圆领T恤,上装,T恤,白,精梳棉,合身,夏季,休闲|简约,"
    "M:3|L:4,129,基础百搭,TS001_d.jpg,,在售",
    "PT003,卡其直筒休闲裤,下装,休闲裤,卡其,棉氨混纺,直筒,春秋,通勤|休闲,"
    "L:2|XL:2,239,直筒修饰腿型,PT003_d.jpg,PT003_t.jpg,在售",
    "JN001,直筒深色牛仔裤,下装,牛仔裤,深蓝,丹宁布,直筒,四季,休闲|复古,"
    "M:2|L:3,299,经典直筒,JN001_d.jpg,JN001_t.jpg,在售",
    "JK001,多袋工装夹克,外套,夹克,军绿,斜纹棉,宽松,春秋,街头|休闲,"
    "L:1|XL:2,399,立体多袋,JK001_d.jpg,,在售",
    "FS001,经典小白鞋,鞋,板鞋,白,头层牛皮,合身,四季,休闲|简约,"
    "41:2|42:1,399,百搭小白鞋,,,在售",
]
SAMPLE_CSV = ("\n".join([HEADER, *SAMPLE_ROWS]) + "\n").encode("utf-8-sig")


class FakeClient:
    """按顺序返回预设响应（字符串或异常）的假 LLM 客户端。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("FakeClient 响应已用尽")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def raw_outfit(
    top_id: str,
    bottom_id: str,
    *,
    style: str = "通勤简约",
    name: str = "",
    top_size: str = "L",
    bottom_size: str = "L",
    extra_items: list[dict] | None = None,
    reason: str = "整体干净利落，适合通勤场合",
    tips: list[str] | None = None,
) -> dict:
    items = [
        {"product_id": top_id, "role": "top", "recommended_size": top_size, "reason": "上装理由"},
        {"product_id": bottom_id, "role": "bottom", "recommended_size": bottom_size, "reason": "下装理由"},
    ]
    if extra_items:
        items.extend(extra_items)
    return {
        "outfit_id": "x",
        "name": name or f"{style} · {top_id} + {bottom_id}",
        "style": style,
        "items": items,
        "price_total": 0,
        "reason": reason,
        "tips": tips or ["小贴士一"],
        "confidence": 0.85,
    }


def llm_json(*outfits: dict) -> str:
    return json.dumps({"profile_summary": "175cm / 68kg · 标准 · 通勤", "outfits": list(outfits)}, ensure_ascii=False)


def test_winter_season_expands_when_no_tryon_top(settings):
    """当季候选充足但上装都没有试衣规范图时，放开为全季节，保证有可 AI 试衣的搭配。"""
    init_db(settings)
    for name in ("WB1_t.jpg", "WB2_t.jpg", "SB1_t.jpg", "ST1_t.jpg"):
        (settings.products_tryon_dir / name).write_bytes(b"fake-tryon-image")
    rows = [
        "WT1,冬季衬衫A,上装,衬衫,白,纯棉,合身,冬季,通勤,L:2,200,保暖,WT1_d.jpg,,在售",
        "WT2,冬季衬衫B,上装,衬衫,蓝,纯棉,合身,秋冬,通勤,L:2,200,保暖,WT2_d.jpg,,在售",
        "WB1,冬季裤A,下装,休闲裤,黑,棉氨,直筒,冬季,通勤,L:2,200,百搭,WB1_d.jpg,WB1_t.jpg,在售",
        "WB2,冬季裤B,下装,休闲裤,灰,棉氨,直筒,秋冬,通勤,L:2,200,百搭,WB2_d.jpg,WB2_t.jpg,在售",
        "WS1,冬季靴子,鞋,靴子,棕,牛皮,合身,冬季,通勤,42:2,300,保暖,,,在售",
        "WA1,羊毛围巾,配饰,围巾,灰,羊毛,合身,冬季,通勤,均码:2,100,保暖,,,在售",
        "ST1,春秋衬衫,上装,衬衫,浅蓝,纯棉牛津纺,合身,春秋,通勤,M:2|L:2,219,通勤百搭,ST1_d.jpg,ST1_t.jpg,在售",
        "SB1,四季休闲裤,下装,休闲裤,卡其,棉氨,直筒,四季,通勤,L:2,239,百搭,SB1_d.jpg,SB1_t.jpg,在售",
    ]
    content = ("\n".join([HEADER, *rows]) + "\n").encode("utf-8-sig")
    with db_session(settings) as conn:
        catalog.import_products(settings, conn, "winter.csv", content)
        winter = catalog.get_candidate_products(settings, conn, season="冬", style_preference=["通勤"])

    ids = [p["product_id"] for p in winter]
    # 当季 6 件 + 放开后的全季节 2 件都在候选里
    assert len(ids) == 8
    assert "WT1" in ids and "ST1" in ids
    # 当季商品仍排在前面，可试衣的春秋衬衫排在其后
    assert ids.index("WT1") < ids.index("ST1")
    assert next(p for p in winter if p["product_id"] == "ST1")["tryon_ready"] is True


@pytest.fixture()
def settings_ready(settings):
    """带商品数据（含试衣规范图）的测试环境。"""
    init_db(settings)
    for name in ("SH001_t.jpg", "PT003_t.jpg", "JN001_t.jpg"):
        (settings.products_tryon_dir / name).write_bytes(b"fake-tryon-image")
    with db_session(settings) as conn:
        catalog.import_products(settings, conn, "sample.csv", SAMPLE_CSV)
    return settings


@pytest.fixture()
def conn(settings_ready):
    with db_session(settings_ready) as connection:
        yield connection


def two_valid_outfits() -> tuple[dict, dict]:
    first = raw_outfit("SH001", "PT003", style="通勤简约", name="通勤简约 · 浅蓝牛津衬衫 + 卡其直筒裤")
    second = raw_outfit("SH002", "JN001", style="休闲日常", name="休闲日常 · 格纹衬衫 + 深色牛仔裤")
    return first, second


# ---------- Agent 主流程 ----------


def test_recommend_degrades_without_api_key(settings_ready, conn):
    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤"
    )
    assert result["degraded"] is True
    assert result["recommendation_id"].startswith("rec_")
    assert result["profile"]["summary"] == "175cm / 68kg · 标准 · 通勤"
    assert result["profile"]["bmi"] == 22.2
    assert result["size_advice"]["top_size"] == "L"
    assert result["size_advice"]["bottom_size"] == "L"

    outfits = result["outfits"]
    assert 1 <= len(outfits) <= 2
    assert [o["outfit_id"] for o in outfits] == [f"o{i}" for i in range(1, len(outfits) + 1)]

    # 规则降级：优先 tryon_ready 商品 → (SH001, PT003) 可试衣；第二套 (TS001, JN001) 含不可试衣单品
    first = outfits[0]
    assert [it["product_id"] for it in first["items"]] == ["SH001", "PT003"]
    assert first["price_total"] == 458
    assert first["tryon_supported"] is True
    assert first["tryon_unsupported_reason"] is None
    shirt = first["items"][0]
    assert shirt["name"] == "牛津纺长袖衬衫"
    assert shirt["color"] == "浅蓝"
    assert shirt["recommended_size"] == "L"
    assert shirt["price"] == 219
    assert shirt["image_url"] == "/files/products/tryon/SH001_t.jpg"

    second = outfits[1]
    assert second["tryon_supported"] is False
    assert "纯棉圆领T恤" in second["tryon_unsupported_reason"]
    assert "暂未准备试衣图" in second["tryon_unsupported_reason"]


def test_recommend_llm_success(settings_ready, conn):
    first, second = two_valid_outfits()
    fake = FakeClient([llm_json(first, second)])
    result = agent.recommend(
        settings_ready,
        conn,
        height_cm=175,
        weight_kg=68,
        occasion="通勤",
        style_preference=["简约"],
        budget=1000,
        notes="不喜欢太紧身",
        client=fake,
    )
    assert result["degraded"] is False
    assert len(result["outfits"]) == 2
    assert result["outfits"][0]["price_total"] == 458
    assert result["outfits"][1]["price_total"] == 558
    assert result["outfits"][0]["style"] == "通勤简约"
    assert result["outfits"][0]["tryon_supported"] is True
    # 第二套含 SH002（无试衣规范图）→ 不可试衣并说明原因
    assert result["outfits"][1]["tryon_supported"] is False
    assert "格纹法兰绒衬衫" in result["outfits"][1]["tryon_unsupported_reason"]
    assert "confidence" not in result["outfits"][0]

    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["model"] == settings_ready.qwen_text_model
    assert call["messages"][0]["role"] == "system"
    user_text = call["messages"][1]["content"]
    assert "【顾客画像】" in user_text
    assert "上装基准码：L" in user_text
    assert "不喜欢太紧身" in user_text
    assert "SH001" in user_text and "PT003" in user_text
    assert "image_url" not in user_text


def test_recommend_sends_photo_to_multimodal_llm(settings_ready, conn):
    """推荐模型支持看图时，把全身照以 data URL 附图 + 文字提示一起发送。"""
    first, second = two_valid_outfits()
    fake = FakeClient([llm_json(first, second)])
    photo_check = {
        "usable": True,
        "checked": True,
        "body_observation": {"build": "偏瘦", "shoulder": "偏窄"},
        "styling_hints": ["浅色上装能提亮气色"],
    }
    result = agent.recommend(
        settings_ready,
        conn,
        height_cm=175,
        weight_kg=68,
        occasion="通勤",
        photo_check=photo_check,
        photo_for_llm=b"\xff\xd8\xff-fake-jpeg",
        client=fake,
    )
    assert result["degraded"] is False
    user_content = fake.calls[0]["messages"][1]["content"]
    assert isinstance(user_content, list)
    assert user_content[0]["type"] == "text"
    text = user_content[0]["text"]
    assert "【顾客全身照】见附图" in text
    assert "体型 偏瘦" in text
    image_part = user_content[1]
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_recommend_photo_error_falls_back_to_text(settings_ready, conn):
    """带图请求失败（如模型不支持图片）时，自动退回纯文本再试一次。"""
    first, second = two_valid_outfits()
    fake = FakeClient([LLMError("invalid image"), llm_json(first, second)])
    result = agent.recommend(
        settings_ready,
        conn,
        height_cm=175,
        weight_kg=68,
        occasion="通勤",
        photo_for_llm=b"\xff\xd8fake",
        client=fake,
    )
    assert result["degraded"] is False
    assert len(fake.calls) == 2
    assert isinstance(fake.calls[0]["messages"][1]["content"], list)
    assert isinstance(fake.calls[1]["messages"][1]["content"], str)


def test_recommend_retries_on_invalid_output_then_succeeds(settings_ready, conn):
    bad = raw_outfit("FAKE001", "PT003", style="通勤简约")  # 编造商品
    bad["items"] = [bad["items"][0]]  # 同时缺下装
    first, second = two_valid_outfits()
    fake = FakeClient([llm_json(bad), llm_json(first, second)])

    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", client=fake
    )
    assert result["degraded"] is False
    assert len(result["outfits"]) == 2
    assert len(fake.calls) == 2

    retry_messages = fake.calls[1]["messages"]
    assert retry_messages[-2]["role"] == "assistant"
    feedback = retry_messages[-1]
    assert feedback["role"] == "user"
    assert "不在候选清单" in feedback["content"]
    assert "下装" in feedback["content"]


def test_recommend_falls_back_when_retry_also_fails(settings_ready, conn):
    bad = raw_outfit("FAKE001", "PT003")
    bad["items"] = [bad["items"][0]]
    fake = FakeClient([llm_json(bad), llm_json(bad)])

    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", client=fake
    )
    assert result["degraded"] is True
    assert len(fake.calls) == 2
    product_ids = {it["product_id"] for outfit in result["outfits"] for it in outfit["items"]}
    assert product_ids <= {"SH001", "SH002", "TS001", "PT003", "JN001", "JK001", "FS001"}


def test_recommend_degrades_immediately_on_llm_error(settings_ready, conn):
    fake = FakeClient([LLMError("网络超时")])
    result = agent.recommend(
        settings_ready, conn, height_cm=165, weight_kg=55, occasion="约会", client=fake
    )
    assert result["degraded"] is True
    assert len(fake.calls) == 1
    assert result["size_advice"]["top_size"] == "M"


def test_recommend_degrades_on_non_json_output(settings_ready, conn):
    fake = FakeClient(["抱歉，我无法完成这个请求", "还是不行"])
    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", client=fake
    )
    assert result["degraded"] is True
    assert len(fake.calls) == 2
    assert len(result["outfits"]) >= 1


def test_budget_exceeded_rejected_then_degrades_within_budget(settings_ready, conn):
    first = raw_outfit("SH001", "PT003", style="通勤简约")
    over_budget = raw_outfit("SH002", "JN001", style="休闲日常")  # 259 + 299 = 558 > 500
    fake = FakeClient([llm_json(first, over_budget), llm_json(first, over_budget)])

    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", budget=500, client=fake
    )
    assert result["degraded"] is True
    assert len(fake.calls) == 2
    assert "预算" in fake.calls[1]["messages"][-1]["content"]
    for outfit in result["outfits"]:
        assert outfit["price_total"] <= 500


def test_excluded_outfit_ids_are_rejected_and_avoided(settings_ready, conn):
    excluded = raw_outfit("SH001", "PT003", style="通勤简约")
    second = raw_outfit("SH002", "JN001", style="休闲日常")
    fake_first = llm_json(excluded, second)
    ok_first = raw_outfit("TS001", "PT003", style="休闲基础", name="休闲基础 · 白T + 卡其裤")
    fake = FakeClient([fake_first, llm_json(ok_first, second)])

    result = agent.recommend(
        settings_ready,
        conn,
        height_cm=175,
        weight_kg=68,
        occasion="通勤",
        exclude_outfit_ids=["SH001+PT003"],
        client=fake,
    )
    assert result["degraded"] is False
    assert len(fake.calls) == 2
    assert "避免重复的单品组合" in fake.calls[1]["messages"][-1]["content"]
    signatures = {
        "+".join(sorted(it["product_id"] for it in outfit["items"])) for outfit in result["outfits"]
    }
    assert "PT003+SH001" not in signatures


def test_fallback_respects_budget(settings_ready, conn):
    result = agent.recommend(
        settings_ready, conn, height_cm=165, weight_kg=62, occasion="约会", budget=400
    )
    assert result["degraded"] is True
    assert len(result["outfits"]) == 1
    outfit = result["outfits"][0]
    assert {it["product_id"] for it in outfit["items"]} == {"TS001", "PT003"}
    assert outfit["price_total"] == 368
    assert outfit["price_total"] <= 400


def test_fallback_avoids_excluded_combination(settings_ready, conn):
    result = agent.recommend(
        settings_ready,
        conn,
        height_cm=175,
        weight_kg=68,
        occasion="通勤",
        exclude_outfit_ids=["SH001+PT003"],
    )
    assert result["degraded"] is True
    signatures = [
        "+".join(sorted(it["product_id"] for it in outfit["items"])) for outfit in result["outfits"]
    ]
    assert all(sig != "PT003+SH001" for sig in signatures)
    assert len(signatures) >= 1


def test_outfit_with_outer_item_is_not_tryon_supported(settings_ready, conn):
    outer = {"product_id": "JK001", "role": "outer", "recommended_size": "L", "reason": "外套"}
    first = raw_outfit("SH001", "PT003", style="通勤简约", extra_items=[outer])
    second = raw_outfit("TS001", "PT003", style="休闲基础")
    fake = FakeClient([llm_json(first, second)])

    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", client=fake
    )
    assert result["degraded"] is False
    outfit = result["outfits"][0]
    assert outfit["tryon_supported"] is False
    assert "外套" in outfit["tryon_unsupported_reason"]
    assert "只支持上装 + 下装" in outfit["tryon_unsupported_reason"]
    assert outfit["price_total"] == 219 + 239 + 399


def test_wrong_size_triggers_retry(settings_ready, conn):
    # SH001 的 XL 有货但与基准码 L 不符（只允许 L/XL → XL 合法）；用 M 则不合规
    first = raw_outfit("SH001", "PT003", style="通勤简约", top_size="M")
    second = raw_outfit("SH002", "JN001", style="休闲日常")
    ok_first = raw_outfit("SH001", "PT003", style="通勤简约", top_size="XL")
    fake = FakeClient([llm_json(first, second), llm_json(ok_first, second)])

    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", client=fake
    )
    assert result["degraded"] is False
    assert len(fake.calls) == 2
    assert "尺码" in fake.calls[1]["messages"][-1]["content"]
    assert result["outfits"][0]["items"][0]["recommended_size"] == "XL"


def test_sizing_helpers():
    slim = {"category": "下装", "fit": "修身", "sizes_in_stock": ["L", "XL"]}
    assert agent._allowed_sizes(slim, "L") == ["L", "XL"]
    assert agent._pick_size(slim, "L") == "XL"

    regular = {"category": "上装", "fit": "合身", "sizes_in_stock": ["M", "L", "XL"]}
    assert agent._pick_size(regular, "L") == "L"
    assert agent._pick_size(regular, "XXL") == "XL"  # 基准码无货 → 取最接近的

    shoes = {"category": "鞋", "fit": "合身", "sizes_in_stock": ["41", "42"]}
    assert agent._allowed_sizes(shoes, "L") == ["41", "42"]
    assert agent._pick_size(shoes, None) == "41"


def test_current_season():
    assert agent.current_season(12) == "冬"
    assert agent.current_season(1) == "冬"
    assert agent.current_season(4) == "春"
    assert agent.current_season(7) == "夏"
    assert agent.current_season(10) == "秋"


# ---------- 候选筛选 ----------


def test_candidate_products_filter_and_sort(settings_ready, conn):
    all_items = catalog.get_candidate_products(settings_ready, conn, style_preference=["通勤"])
    ids = [p["product_id"] for p in all_items]
    assert len(ids) == 7
    # 风格命中「通勤」的商品排在前面；同为试衣就绪时按价格升序
    assert ids[:2] == ["SH001", "PT003"]

    within_budget = catalog.get_candidate_products(
        settings_ready, conn, style_preference=["通勤"], budget=300
    )
    budget_ids = {p["product_id"] for p in within_budget}
    assert "FS001" not in budget_ids and "JK001" not in budget_ids
    assert all(p["price"] <= 300 for p in within_budget)

    # 冬季：当季商品只有 2 件（不足回退全季节），但冬季商品排在前面
    winter = catalog.get_candidate_products(settings_ready, conn, season="冬")
    assert len(winter) == 7
    assert {p["product_id"] for p in winter[:2]} == {"JN001", "SH002"}

    # 候选商品字段齐全
    shirt = next(p for p in all_items if p["product_id"] == "SH001")
    assert shirt["sizes_in_stock"] == ["M", "L", "XL"]
    assert shirt["tryon_ready"] is True
    assert shirt["image_url"] == "/files/products/tryon/SH001_t.jpg"
    tshirt = next(p for p in all_items if p["product_id"] == "TS001")
    assert tshirt["tryon_ready"] is False
    assert tshirt["image_url"] is None


# ---------- 购买意向 / 季节与地域 ----------


def test_matches_target_rules():
    jeans = {"category": "下装", "subcategory": "牛仔裤", "name": "直筒深色牛仔裤", "description": ""}
    shorts = {"category": "下装", "subcategory": "短裤", "name": "纯棉五分短裤", "description": ""}
    knit = {"category": "上装", "subcategory": "针织衫", "name": "半高领针织衫", "description": ""}
    tee = {"category": "上装", "subcategory": "T恤", "name": "纯棉圆领T恤", "description": ""}
    shirt = {"category": "上装", "subcategory": "衬衫", "name": "牛津纺长袖衬衫", "description": ""}
    shoes = {"category": "鞋", "subcategory": "板鞋", "name": "经典小白鞋", "description": ""}
    polo = {"category": "上装", "subcategory": "Polo衫", "name": "长袖珠地棉Polo衫", "description": ""}
    down = {"category": "外套", "subcategory": "羽绒服", "name": "轻薄羽绒服", "description": ""}
    coat = {"category": "外套", "subcategory": "大衣", "name": "双面呢短大衣", "description": ""}
    trench = {"category": "外套", "subcategory": "风衣", "name": "中长款翻领风衣", "description": ""}
    cargo = {"category": "下装", "subcategory": "休闲裤", "name": "多袋工装裤", "description": ""}
    cargo_jacket = {"category": "外套", "subcategory": "夹克", "name": "多袋工装夹克", "description": ""}
    jogger = {"category": "下装", "subcategory": "运动裤", "name": "针织束脚运动裤", "description": ""}
    thermal = {"category": "上装", "subcategory": "T恤", "name": "德绒保暖打底衫", "description": ""}
    assert catalog.matches_target(jeans, "裤子") is True
    assert catalog.matches_target(shorts, "裤子") is False
    assert catalog.matches_target(shorts, "短裤") is True
    assert catalog.matches_target(knit, "针织衫") is True
    assert catalog.matches_target(tee, "T恤") is True
    assert catalog.matches_target(shoes, "鞋") is True
    assert catalog.matches_target(shirt, "针织衫") is False
    assert catalog.matches_target(shirt, None) is False
    assert catalog.matches_target(polo, "Polo衫") is True
    assert catalog.matches_target(down, "羽绒服") is True
    assert catalog.matches_target(coat, "大衣") is True
    assert catalog.matches_target(trench, "风衣") is True
    assert catalog.matches_target(jeans, "牛仔裤") is True
    assert catalog.matches_target(cargo, "工装裤") is True
    assert catalog.matches_target(cargo_jacket, "工装裤") is False
    assert catalog.matches_target(jogger, "运动裤") is True
    assert catalog.matches_target(thermal, "打底衫") is True
    assert catalog.matches_target(tee, "羽绒服") is False


def test_candidate_products_prioritize_target_item_and_expand_season(settings_ready, conn):
    # 冬季当季没有 T恤 → 放开全季节，且意向单品排在候选最前
    tees = catalog.get_candidate_products(settings_ready, conn, season="冬", target_item="T恤")
    ids = [p["product_id"] for p in tees]
    assert "TS001" in ids
    assert ids[0] == "TS001"

    # 意向是外套（非上装/下装）→ 外套排最前
    outers = catalog.get_candidate_products(settings_ready, conn, season="冬", target_item="外套")
    assert outers[0]["product_id"] == "JK001"

    # 多字符季节「春秋」：季节含春或秋的商品算命中（SH001 春秋命中，TS001 夏季不命中）
    spring_autumn = catalog.get_candidate_products(
        settings_ready, conn, season="春秋", target_item="衬衫"
    )
    assert [p["product_id"] for p in spring_autumn][:2] == ["SH001", "SH002"]


def test_recommend_prompt_includes_context_and_intent(settings_ready, conn):
    first = raw_outfit("TS001", "PT003", style="夏日清爽", name="夏日清爽 · 白T + 卡其裤")
    second = raw_outfit("TS001", "JN001", style="休闲日常", name="休闲日常 · 白T + 牛仔裤")
    fake = FakeClient([llm_json(first, second)])

    result = agent.recommend(
        settings_ready,
        conn,
        height_cm=175,
        weight_kg=68,
        occasion="日常休闲",
        target_item="T恤",
        season_intent="夏",
        thickness="薄款",
        client=fake,
    )
    assert result["degraded"] is False
    user_text = fake.calls[0]["messages"][1]["content"]
    assert "当前环境：" in user_text and "店铺所在地区：中国" in user_text
    assert "购买意向" in user_text and "「T恤」" in user_text
    assert "季节意向" in user_text and "夏" in user_text
    assert "厚薄偏好" in user_text and "薄款" in user_text
    profile = result["profile"]
    assert profile["season"] == "夏"
    assert profile["season_intent"] == "夏"
    assert profile["target_item"] == "T恤"
    assert profile["thickness"] == "薄款"
    assert profile["region"] == "中国"


def test_recommend_requires_target_item_in_every_outfit(settings_ready, conn):
    missing = raw_outfit("SH001", "PT003", style="通勤简约")  # 不含 T恤
    fixed = raw_outfit("TS001", "PT003", style="通勤简约")
    other = raw_outfit("TS001", "JN001", style="休闲日常")
    fake = FakeClient([llm_json(missing, other), llm_json(fixed, other)])

    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", target_item="T恤", client=fake
    )
    assert result["degraded"] is False
    assert len(fake.calls) == 2
    feedback = fake.calls[1]["messages"][-1]["content"]
    assert "购买意向" in feedback and "T恤" in feedback


def test_fallback_prioritizes_target_item(settings_ready, conn):
    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", target_item="T恤"
    )
    assert result["degraded"] is True
    for outfit in result["outfits"]:
        assert any(it["product_id"] == "TS001" for it in outfit["items"])


def test_fallback_adds_target_outerwear(settings_ready, conn):
    result = agent.recommend(
        settings_ready, conn, height_cm=175, weight_kg=68, occasion="通勤", target_item="外套"
    )
    assert result["degraded"] is True
    for outfit in result["outfits"]:
        assert "outer" in [it["role"] for it in outfit["items"]]
        assert outfit["tryon_supported"] is False
        assert "外套" in outfit["tryon_unsupported_reason"]


# ---------- 接口 ----------


def _post_import(client) -> None:
    resp = client.post(
        "/api/admin/products/import",
        files={"file": ("sample.csv", SAMPLE_CSV, "text/csv")},
    )
    assert resp.status_code == 200, resp.text


def _make_jpeg() -> bytes:
    img = Image.new("RGB", (800, 1200), (120, 140, 170))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def test_recommendation_endpoint_saves_into_session(client, settings):
    _post_import(client)
    photo_resp = client.post(
        "/api/sessions/photos",
        files={"file": ("p.jpg", _make_jpeg(), "image/jpeg")},
    )
    assert photo_resp.status_code == 200
    session_id = photo_resp.json()["session_id"]

    resp = client.post(
        "/api/recommendations",
        json={
            "session_id": session_id,
            "height_cm": 175,
            "weight_kg": 68,
            "occasion": "通勤",
            "style_preference": ["简约"],
            "budget": 1000,
            "notes": "",
            "exclude_outfit_ids": [],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["degraded"] is True  # 测试环境未配置 API Key → 规则引擎降级
    assert body["profile"]["summary"] == "175cm / 68kg · 标准 · 通勤"
    assert body["size_advice"]["top_size"] == "L"
    assert 1 <= len(body["outfits"]) <= 2
    outfit = body["outfits"][0]
    assert {it["role"] for it in outfit["items"]} == {"top", "bottom"}
    assert outfit["price_total"] == sum(it["price"] for it in outfit["items"])

    session = client.app.state.sessions.get(session_id)
    assert session is not None
    assert session.recommendation is not None
    assert session.recommendation["recommendation_id"] == body["recommendation_id"]
    assert set(session.outfits) == {o["outfit_id"] for o in body["outfits"]}


def test_recommendation_endpoint_forwards_photo_to_recommender(client, settings, monkeypatch):
    """会话里有可用全身照时，推荐接口把缩略图（JPEG 字节）交给推荐模型参考。"""
    _post_import(client)
    photo_resp = client.post(
        "/api/sessions/photos",
        files={"file": ("p.jpg", _make_jpeg(), "image/jpeg")},
    )
    assert photo_resp.status_code == 200
    assert photo_resp.json()["photo_check"]["usable"] is True
    session_id = photo_resp.json()["session_id"]

    captured: dict = {}

    def fake_recommend(settings_arg, conn, **kwargs):
        captured.update(kwargs)
        raise agent.NoCandidateProductsError("测试中止")

    monkeypatch.setattr(agent, "recommend", fake_recommend)
    resp = client.post(
        "/api/recommendations",
        json={"session_id": session_id, "height_cm": 175, "weight_kg": 68, "occasion": "通勤"},
    )
    assert resp.status_code == 422
    photo = captured.get("photo_for_llm")
    assert isinstance(photo, bytes) and photo.startswith(b"\xff\xd8")
    assert captured["photo_check"]["usable"] is True


def test_recommendation_without_session_id_works(client):
    _post_import(client)
    resp = client.post(
        "/api/recommendations",
        json={"height_cm": 165, "weight_kg": 55, "occasion": "约会"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["size_advice"]["top_size"] == "M"
    assert len(body["outfits"]) >= 1


def test_recommendation_with_intent_fields(client):
    _post_import(client)
    resp = client.post(
        "/api/recommendations",
        json={
            "height_cm": 175,
            "weight_kg": 68,
            "occasion": "日常休闲",
            "target_item": "T恤",
            "season_intent": "夏",
            "thickness": "薄款",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["degraded"] is True  # 未配置 API Key → 规则降级，仍按意向优先
    assert body["profile"]["target_item"] == "T恤"
    assert body["profile"]["season_intent"] == "夏"
    assert body["profile"]["thickness"] == "薄款"
    assert body["profile"]["season"] == "夏"
    assert body["profile"]["region"] == "中国"
    for outfit in body["outfits"]:
        assert any(it["product_id"] == "TS001" for it in outfit["items"])

    # 店内没有意向单品 → 422 并说明是意向问题
    resp = client.post(
        "/api/recommendations",
        json={"height_cm": 175, "weight_kg": 68, "occasion": "通勤", "target_item": "针织衫"},
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "NO_CANDIDATE_PRODUCTS"
    assert "针织衫" in error["message"]

    # 不在选项内的意向值 → 422 参数校验错误
    resp = client.post(
        "/api/recommendations",
        json={"height_cm": 175, "weight_kg": 68, "occasion": "通勤", "target_item": "羽绒裤"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_recommendation_unknown_session_returns_400(client):
    _post_import(client)
    resp = client.post(
        "/api/recommendations",
        json={"session_id": "not-exist", "height_cm": 175, "weight_kg": 68, "occasion": "通勤"},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "SESSION_NOT_FOUND"


def test_recommendation_validation_errors(client):
    _post_import(client)
    resp = client.post(
        "/api/recommendations",
        json={"height_cm": 120, "weight_kg": 68, "occasion": "通勤"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"

    resp = client.post(
        "/api/recommendations",
        json={"height_cm": 175, "weight_kg": 68, "occasion": "上班"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_recommendation_no_candidates_returns_422(client):
    _post_import(client)
    resp = client.post(
        "/api/recommendations",
        json={"height_cm": 175, "weight_kg": 68, "occasion": "通勤", "budget": 100},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "NO_CANDIDATE_PRODUCTS"

    # 单件都在预算内，但凑不出一套「上装 + 下装」
    resp = client.post(
        "/api/recommendations",
        json={"height_cm": 175, "weight_kg": 68, "occasion": "通勤", "budget": 250},
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "NO_CANDIDATE_PRODUCTS"
    assert "预算" in error["message"]
