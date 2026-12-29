"""SQLite 空库自动初始化（首次启动自动建表、初始化 0 级奇点与 SchemaMeta）。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone

from . import db
from .v2.registry import SCHEMA_VERSION

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_initialized_sync() -> bool:
    cfg = db.settings()
    if not cfg.auto_init:
        return False
    db.ensure_schema()
    with db.write_conn() as conn:
        meta = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if meta and meta["value"]:
            return False
        existing = conn.execute("SELECT count(*) AS c FROM entities").fetchone()
        if existing and int(existing["c"]) > 0:
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
            return False
        now = _now_iso()
        core_name = os.environ.get("KG_CORE_NAME", "Core").strip() or "Core"
        core_key = os.environ.get("KG_CORE_KEY", "core:root").strip() or "core:root"
        props = {
            "id": core_key,
            "key": core_key,
            "name": core_name,
            "rank": 0,
            "status": "active",
            "summary": "知识图谱 0 级中心根节点",
            "aliases": [core_name],
            "created_at": now,
            "updated_at": now,
            "created_by": "bootstrap",
        }
        conn.execute(
            "INSERT OR IGNORE INTO entities("
            "id, key, label, name, status, rank, summary, props_json, aliases_json, created_at, updated_at"
            ") VALUES (?, ?, 'Core', ?, 'active', 0, ?, ?, ?, ?, ?)",
            (
                core_key,
                core_key,
                core_name,
                props["summary"],
                json.dumps(props, ensure_ascii=False),
                json.dumps([core_name], ensure_ascii=False),
                now,
                now,
            ),
        )
        db.sync_entity_fts(conn, core_key)
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (SCHEMA_VERSION,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO migrations(id, name, applied_at, props_json) VALUES (?, ?, ?, ?)",
            ("0001", "sqlite_v4_bootstrap", now, json.dumps({"version": SCHEMA_VERSION})),
        )
        logger.info("SQLite 空库初始化完成（schema=%s, core=%s）", SCHEMA_VERSION, core_key)
        return True


async def ensure_initialized() -> bool:
    return await asyncio.to_thread(ensure_initialized_sync)
