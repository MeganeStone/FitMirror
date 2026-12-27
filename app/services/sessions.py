"""顾客会话：进程内存储（不落库），带 TTL，保存临时照片与预检结果。"""

from __future__ import annotations

import shutil
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


@dataclass
class Session:
    session_id: str
    created_at: datetime
    expires_at: datetime
    photo_path: Path | None = None
    photo_check: dict[str, Any] | None = None
    recommendation: dict[str, Any] | None = None
    outfits: dict[str, dict[str, Any]] = field(default_factory=dict)


class SessionStore:
    def __init__(self, tmp_dir: Path, ttl_minutes: int = 30) -> None:
        self._tmp_dir = tmp_dir
        self._ttl = timedelta(minutes=ttl_minutes)
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def create(self) -> Session:
        now = datetime.now()
        session = Session(
            session_id=uuid.uuid4().hex,
            created_at=now,
            expires_at=now + self._ttl,
        )
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if session.expires_at <= datetime.now():
                self._sessions.pop(session_id, None)
                self._remove_files(session)
                return None
            return session

    def session_dir(self, session_id: str) -> Path:
        return self._tmp_dir / session_id

    def purge_expired(self) -> int:
        now = datetime.now()
        with self._lock:
            expired = [s for s in self._sessions.values() if s.expires_at <= now]
            for session in expired:
                self._sessions.pop(session.session_id, None)
                self._remove_files(session)
            return len(expired)

    def _remove_files(self, session: Session) -> None:
        directory = self._tmp_dir / session.session_id
        if directory.is_dir():
            shutil.rmtree(directory, ignore_errors=True)
