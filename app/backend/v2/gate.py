"""SchemaGate —— SQLite 数据版本门禁。"""
from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timezone

from .. import db
from .registry import SCHEMA_VERSION


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SchemaGate:
    """进程内数据版本门禁（线程安全快照，与 v4 API 契约保持完全一致）。"""

    def __init__(self, expected: str | None = None):
        self.expected = expected or SCHEMA_VERSION
        self.ready = False
        self.actual: str | None = None
        self.error = ""
        self.checked_at: str | None = None
        self._last_check_mono: float = 0.0
        self._lock = threading.Lock()
        self._check_lock = threading.Lock()

    def check_sync(self) -> dict:
        actual: str | None = None
        error = ""
        try:
            with db.read_conn() as conn:
                row = conn.execute(
                    "SELECT value FROM meta WHERE key = 'schema_version'"
                ).fetchone()
            actual = str(row["value"]) if row and row["value"] is not None else None
        except Exception as exc:  # noqa: BLE001
            error = str(exc)[:300]
        ready = (not error) and actual is not None and actual == self.expected
        if not error and actual is None:
            error = "缺少 schema_version 元数据"
        with self._lock:
            self.actual = actual
            self.error = error
            self.ready = ready
            self.checked_at = _now_iso()
            self._last_check_mono = time.monotonic()
        return self.snapshot()

    async def check(self) -> dict:
        return await asyncio.to_thread(self.check_sync)

    def reset_debounce(self) -> None:
        with self._lock:
            self._last_check_mono = 0.0

    def _should_recheck(self, min_interval_sec: float) -> bool:
        with self._lock:
            if self.ready:
                return False
            interval = max(0.0, float(min_interval_sec))
            if self._last_check_mono > 0.0 and (time.monotonic() - self._last_check_mono) < interval:
                return False
            return True

    def ensure_ready_sync(self, min_interval_sec: float = 2.0) -> bool:
        if self.ready:
            return True
        if not self._should_recheck(min_interval_sec):
            return self.ready
        with self._check_lock:
            if self.ready or not self._should_recheck(min_interval_sec):
                return self.ready
            self.check_sync()
            return self.ready

    async def ensure_ready(self, min_interval_sec: float = 2.0) -> bool:
        if self.ready:
            return True
        if not self._should_recheck(min_interval_sec):
            return self.ready
        return await asyncio.to_thread(self.ensure_ready_sync, min_interval_sec)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "ready": self.ready,
                "expected": self.expected,
                "actual": self.actual,
                "error": self.error,
                "checked_at": self.checked_at,
            }

    def write_block_reason(self) -> str:
        snap = self.snapshot()
        actual = snap["actual"] if snap["actual"] is not None else "缺失"
        return (
            f"知识图谱数据版本未就绪（当前 {actual}，期望 {snap['expected']}）："
            "写入已暂停，读取降级可用。"
        )


GATE = SchemaGate()
