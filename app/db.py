"""SQLite 访问与初始化（表结构见 docs/04-数据设计.md）。"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import Settings

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS products (
    product_id     TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    category       TEXT NOT NULL,
    subcategory    TEXT DEFAULT '',
    color          TEXT DEFAULT '',
    material       TEXT DEFAULT '',
    fit            TEXT DEFAULT '合身',
    season         TEXT DEFAULT '四季',
    style_tags     TEXT DEFAULT '',
    price          REAL NOT NULL,
    description    TEXT DEFAULT '',
    image_display  TEXT DEFAULT '',
    image_tryon    TEXT DEFAULT '',
    status         TEXT DEFAULT '在售',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_sizes (
    product_id TEXT NOT NULL,
    size       TEXT NOT NULL,
    stock      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (product_id, size)
);

CREATE TABLE IF NOT EXISTS size_chart (
    category   TEXT NOT NULL,
    size       TEXT NOT NULL,
    height_min REAL NOT NULL,
    height_max REAL NOT NULL,
    weight_min REAL NOT NULL,
    weight_max REAL NOT NULL,
    note       TEXT DEFAULT '',
    PRIMARY KEY (category, size)
);

CREATE TABLE IF NOT EXISTS import_batches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    filename   TEXT NOT NULL,
    total      INTEGER NOT NULL,
    created    INTEGER NOT NULL,
    updated    INTEGER NOT NULL,
    skipped    INTEGER NOT NULL,
    errors     TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tryon_tasks (
    id               TEXT PRIMARY KEY,
    session_id       TEXT NOT NULL,
    outfit_json      TEXT NOT NULL,
    status           TEXT NOT NULL,
    provider_task_id TEXT,
    result_file      TEXT,
    error            TEXT,
    cost_yuan        REAL DEFAULT 0,
    created_at       TEXT NOT NULL,
    finished_at      TEXT
);

CREATE TABLE IF NOT EXISTS tryon_usage (
    day   TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0
);
"""

# 默认尺码表（占位，等店主提供真实尺码表后替换 data/size_chart.csv 再导入）
DEFAULT_SIZE_CHART: list[tuple[str, str, float, float, float, float, str]] = [
    ("上装", "S", 160, 168, 50, 58, ""),
    ("上装", "M", 165, 173, 56, 65, ""),
    ("上装", "L", 170, 178, 63, 73, ""),
    ("上装", "XL", 175, 183, 70, 82, ""),
    ("上装", "XXL", 180, 188, 78, 92, ""),
    ("下装", "M", 165, 173, 56, 65, ""),
    ("下装", "L", 170, 178, 63, 73, ""),
    ("下装", "XL", 175, 183, 70, 82, ""),
    ("下装", "XXL", 180, 188, 78, 92, ""),
]


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session(settings: Settings) -> Iterator[sqlite3.Connection]:
    """一次请求 / 任务一个连接：正常结束提交，异常回滚。"""
    conn = connect(settings.db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(settings: Settings) -> None:
    """建表，并在尺码表为空时写入默认尺码表。"""
    settings.ensure_dirs()
    with db_session(settings) as conn:
        conn.executescript(SCHEMA_SQL)
        count = conn.execute("SELECT COUNT(*) AS c FROM size_chart").fetchone()["c"]
        if count == 0:
            conn.executemany(
                "INSERT INTO size_chart "
                "(category, size, height_min, height_max, weight_min, weight_max, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                DEFAULT_SIZE_CHART,
            )
