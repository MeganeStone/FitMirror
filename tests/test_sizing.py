"""M1：BMI 分档与尺码匹配规则测试。"""

from __future__ import annotations

import pytest

from app.db import db_session, init_db
from app.services import sizing


@pytest.fixture()
def conn(settings):
    init_db(settings)
    with db_session(settings) as connection:
        yield connection


def test_calc_bmi_and_build_thresholds():
    assert sizing.calc_bmi(175, 68) == 22.2
    assert sizing.bmi_build(18.4) == "偏瘦"
    assert sizing.bmi_build(18.5) == "标准"
    assert sizing.bmi_build(23.9) == "标准"
    assert sizing.bmi_build(24.0) == "偏壮"
    assert sizing.bmi_build(27.9) == "偏壮"
    assert sizing.bmi_build(28.0) == "壮实"
    assert sizing.bmi_build(sizing.calc_bmi(180, 92)) == "壮实"


def test_size_advice_175_68_suggests_l(conn):
    advice = sizing.get_size_advice(conn, 175, 68)
    assert advice["bmi"] == 22.2
    assert advice["build"] == "标准"
    assert advice["top_size"] == "L"
    assert advice["bottom_size"] == "L"
    assert advice["notes"] == []


def test_size_advice_165_55_suggests_m(conn):
    advice = sizing.get_size_advice(conn, 165, 55)
    assert advice["top_size"] == "M"
    assert advice["bottom_size"] == "M"


def test_size_advice_overlap_picks_larger_and_explains(conn):
    # 170 / 61 同时落在上装 M(162–172, 52–62) 与 L(168–178, 60–70) → 取较大码 L 并提示
    advice = sizing.get_size_advice(conn, 170, 61)
    assert advice["top_size"] == "L"
    assert advice["bottom_size"] == "L"
    assert any("处于 M 与 L 之间" in note for note in advice["notes"])


def test_size_advice_out_of_range_picks_nearest_with_note(conn):
    advice = sizing.get_size_advice(conn, 160, 48)
    assert advice["top_size"] == "S"
    # 下装没有 S 码，取最接近的 M，并提示到店试穿
    assert advice["bottom_size"] == "M"
    assert any("超出标准尺码区间" in note for note in advice["notes"])


def test_size_advice_large_sizes(conn):
    advice = sizing.get_size_advice(conn, 185, 85)
    assert advice["build"] == "偏壮"
    assert advice["top_size"] == "XXL"
    assert advice["bottom_size"] == "XXL"
