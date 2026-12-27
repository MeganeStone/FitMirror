"""定时清理：删除超过保留期的试衣效果图。"""

from __future__ import annotations

import time

from app.config import Settings


def cleanup_generated(settings: Settings) -> int:
    """清理 data/generated 下超过 RESULT_RETENTION_HOURS 的图片，返回删除数量。"""
    root = settings.generated_dir
    if not root.is_dir():
        return 0
    cutoff = time.time() - settings.result_retention_hours * 3600
    removed = 0
    for sub in root.iterdir():
        if not sub.is_dir():
            continue
        for file in sub.iterdir():
            if file.is_file() and file.stat().st_mtime < cutoff:
                file.unlink(missing_ok=True)
                removed += 1
        try:
            if not any(sub.iterdir()):
                sub.rmdir()
        except OSError:
            pass
    return removed
