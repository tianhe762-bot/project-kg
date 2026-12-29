"""v2 审计：图库外 SQLite（WAL），失败降级 JSONL。

原则：
- 只由写入网关进程持有；导入脚本不直连；
- 先写 Neo4j 成功，再写审计；审计失败写 fallback 并告警；
- 备份必须用 sqlite3 .backup / VACUUM INTO，禁止 cp 活库。
"""
from __future__ import annotations

import contextvars
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

from .. import config

_LOCK = threading.Lock()

# M4：请求级 request_id（HTTP 中间件写入，audit.record 自动带上）
_REQUEST_ID: contextvars.ContextVar[str] = contextvars.ContextVar("kg_request_id", default="")


def set_request_id(value: str):
    """设置当前请求的 request_id，返回 token（用于 reset）。"""
    return _REQUEST_ID.set(value or "")


def reset_request_id(token) -> None:
    try:
        _REQUEST_ID.reset(token)
    except ValueError:
        pass


def current_request_id() -> str:
    return _REQUEST_ID.get() or ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Audit:
    def __init__(self, path: str | None = None, fallback_dir: str | None = None):
        base = config.load().appdata_dir
        self.path = path or os.path.join(base, "audit.db")
        self.fallback_dir = fallback_dir or os.path.join(base, "audit-fallback")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        os.makedirs(self.fallback_dir, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init(self) -> None:
        with _LOCK:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts TEXT NOT NULL,
                        actor TEXT,
                        action TEXT NOT NULL,
                        label TEXT,
                        entity_id TEXT,
                        key TEXT,
                        before_json TEXT,
                        after_json TEXT,
                        batch TEXT,
                        request_id TEXT,
                        status TEXT
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_entity ON events(entity_id)")
                # M4 最小补强：关系事件结构化列（SQLite 不支持 ADD COLUMN IF NOT EXISTS）
                existing = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
                for name, ddl in (
                    ("rel_type", "ALTER TABLE events ADD COLUMN rel_type TEXT"),
                    ("from_id", "ALTER TABLE events ADD COLUMN from_id TEXT"),
                    ("to_id", "ALTER TABLE events ADD COLUMN to_id TEXT"),
                ):
                    if name not in existing:
                        conn.execute(ddl)

    def record(self, action: str, actor: str = "system", label: str = "", entity_id: str = "",
               key: str = "", before=None, after=None, batch: str = "", request_id: str | None = None,
               status: str = "ok", rel_type: str = "", from_id: str = "", to_id: str = "") -> None:
        row = {
            "ts": _now(), "actor": actor, "action": action, "label": label,
            "entity_id": entity_id, "key": key,
            "before_json": json.dumps(before, ensure_ascii=False, default=str) if before is not None else None,
            "after_json": json.dumps(after, ensure_ascii=False, default=str) if after is not None else None,
            "batch": batch, "request_id": request_id if request_id is not None else current_request_id(),
            "status": status, "rel_type": rel_type, "from_id": from_id, "to_id": to_id,
        }
        try:
            with _LOCK:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO events(ts,actor,action,label,entity_id,key,before_json,after_json,"
                        "batch,request_id,status,rel_type,from_id,to_id)"
                        " VALUES(:ts,:actor,:action,:label,:entity_id,:key,:before_json,:after_json,"
                        ":batch,:request_id,:status,:rel_type,:from_id,:to_id)",
                        row,
                    )
        except Exception:  # noqa: BLE001 - 审计失败不能阻断事实写入
            self._fallback(row)

    def _fallback(self, row: dict) -> None:
        path = os.path.join(self.fallback_dir, datetime.now(timezone.utc).strftime("%Y%m%d") + ".jsonl")
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass


class _FallbackAudit:
    """审计初始化失败时的降级：只写 /tmp JSONL，不影响已提交的图写入。"""

    def record(self, action: str, **kwargs) -> None:
        row = {"ts": _now(), "action": action, **kwargs}
        try:
            with open("/tmp/kg-audit-fallback.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass


_AUDIT = None


def audit(action: str | None = None, *, actor: str = "system", target: str = "", details=None, **kwargs):
    global _AUDIT
    if _AUDIT is None:
        try:
            _AUDIT = Audit()
        except Exception:  # noqa: BLE001 - 审计不可用不能阻断业务写
            _AUDIT = _FallbackAudit()
    if action is None:
        return _AUDIT
    _AUDIT.record(
        action,
        actor=actor,
        entity_id=kwargs.pop("entity_id", target),
        after=kwargs.pop("after", details),
        **kwargs,
    )
    return _AUDIT
