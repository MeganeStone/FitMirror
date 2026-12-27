"""尺码规则引擎：BMI 分档、按尺码表匹配上装/下装建议尺码（规则见 docs/03 §4）。"""

from __future__ import annotations

import sqlite3
from typing import Any

# 尺码从小到大排序（用于「取较大码」与提示）
SIZE_ORDER = {"S": 0, "M": 1, "L": 2, "XL": 3, "XXL": 4, "XXXL": 5}
CATEGORY_TOP = "上装"
CATEGORY_BOTTOM = "下装"


def calc_bmi(height_cm: float, weight_kg: float) -> float:
    height_m = height_cm / 100.0
    return round(weight_kg / (height_m * height_m), 1)


def bmi_build(bmi: float) -> str:
    """BMI 分档：<18.5 偏瘦；18.5–23.9 标准；24.0–27.9 偏壮；≥28.0 壮实。"""
    if bmi < 18.5:
        return "偏瘦"
    if bmi < 24.0:
        return "标准"
    if bmi < 28.0:
        return "偏壮"
    return "壮实"


def _interval_distance(value: float, low: float, high: float) -> float:
    if value < low:
        return low - value
    if value > high:
        return value - high
    return 0.0


def _size_rank(size: str) -> tuple[int, str]:
    return SIZE_ORDER.get(size.upper(), 99), size


def _load_chart(conn: sqlite3.Connection, category: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT size, height_min, height_max, weight_min, weight_max, note "
        "FROM size_chart WHERE category = ?",
        (category,),
    ).fetchall()


def match_size(
    chart_rows: list[sqlite3.Row], height_cm: float, weight_kg: float
) -> tuple[str | None, list[str]]:
    """按尺码表匹配单个品类的建议尺码，返回 (尺码, 提示列表)。

    规则：身高、体重都落在区间内则距离为 0；多个尺码命中（区间重叠）时取较大码并提示；
    无任何命中时取距离最小的尺码并提示到店试穿。
    """
    if not chart_rows:
        return None, []

    scored: list[tuple[float, sqlite3.Row]] = []
    for row in chart_rows:
        distance = _interval_distance(height_cm, row["height_min"], row["height_max"]) + _interval_distance(
            weight_kg, row["weight_min"], row["weight_max"]
        )
        scored.append((distance, row))

    best_distance = min(distance for distance, _ in scored)
    best_rows = [row for distance, row in scored if distance == best_distance]
    best_rows.sort(key=lambda row: _size_rank(row["size"]))
    chosen = best_rows[-1]  # 距离相同（含区间重叠/并列最近）时取较大码
    notes: list[str] = []

    if best_distance == 0.0:
        if len(best_rows) > 1:
            smaller = best_rows[0]["size"]
            notes.append(
                f"处于 {smaller} 与 {chosen['size']} 之间，推荐 {chosen['size']}；喜欢合身可考虑 {smaller}"
            )
    else:
        notes.append(
            f"身高体重超出标准尺码区间，已推荐最接近的 {chosen['size']}，建议到店试穿确认"
        )
    return chosen["size"], notes


def get_size_advice(
    conn: sqlite3.Connection, height_cm: float, weight_kg: float
) -> dict[str, Any]:
    """根据身高体重给出体型分档与上装/下装建议尺码。"""
    bmi = calc_bmi(height_cm, weight_kg)
    build = bmi_build(bmi)

    top_rows = _load_chart(conn, CATEGORY_TOP)
    bottom_rows = _load_chart(conn, CATEGORY_BOTTOM)
    if not top_rows and not bottom_rows:
        # 尺码表为空时退回内置默认表，保证推荐流程可用
        from app.db import DEFAULT_SIZE_CHART

        top_rows = [
            {"size": s, "height_min": h1, "height_max": h2, "weight_min": w1, "weight_max": w2, "note": n}
            for cat, s, h1, h2, w1, w2, n in DEFAULT_SIZE_CHART
            if cat == CATEGORY_TOP
        ]
        bottom_rows = [
            {"size": s, "height_min": h1, "height_max": h2, "weight_min": w1, "weight_max": w2, "note": n}
            for cat, s, h1, h2, w1, w2, n in DEFAULT_SIZE_CHART
            if cat == CATEGORY_BOTTOM
        ]

    top_size, top_notes = match_size(top_rows, height_cm, weight_kg)
    bottom_size, bottom_notes = match_size(bottom_rows, height_cm, weight_kg)

    notes: list[str] = []
    for note in [*top_notes, *bottom_notes]:
        if note not in notes:
            notes.append(note)

    return {
        "bmi": bmi,
        "build": build,
        "top_size": top_size,
        "bottom_size": bottom_size,
        "notes": notes,
    }
