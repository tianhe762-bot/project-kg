"""空库自动初始化（面向开源 Docker 一键部署）。

仅在 KG_AUTO_INIT=true 且数据库为空（无 SchemaMeta 且无任何 :Entity 节点）时执行：
1. 创建全部唯一约束、普通索引及 CJK 全文索引（与迁移 0001 + 0007 保持一致）；
2. 创建全局唯一的 0 级奇点 (:Entity:Core)；
3. 写入 (:SchemaMeta {id:'schema', version: SCHEMA_VERSION})。
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone

from . import db
from .v2.registry import SCHEMA_VERSION

logger = logging.getLogger(__name__)

_CONSTRAINTS = (
    ("entity_id", "Entity", "id"),
    ("entity_key", "Entity", "key"),
    ("document_id", "Document", "id"),
    ("document_key", "Document", "key"),
    ("section_id", "Section", "id"),
    ("section_key", "Section", "key"),
    ("asset_id", "Asset", "id"),
    ("asset_path", "Asset", "path"),
)

_RANGE_INDEXES = (
    ("entity_name", "Entity", ["name"]),
    ("server_name", "Server", ["name"]),
    ("service_name", "Service", ["name"]),
    ("project_name", "Project", ["name"]),
    ("issue_status", "Issue", ["status"]),
    ("document_path", "Document", ["path"]),
    ("section_heading", "Section", ["heading"]),
    ("section_path_order", "Section", ["path", "order"]),
    ("archived_at", "Archived", ["archived_at"]),
)

_FULLTEXT_OPTIONS = (
    "OPTIONS {indexConfig: {"
    "`fulltext.analyzer`: 'cjk', "
    "`fulltext.eventually_consistent`: false}}"
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_initialized_sync() -> bool:
    """若为空库则初始化 v4 Schema 与 Core 根节点；返回是否执行了初始化。"""
    cfg = db.settings()
    if not cfg.auto_init:
        return False
    try:
        with db.driver().session(database=cfg.neo4j_database) as sess:
            meta = sess.run(
                "MATCH (m:SchemaMeta {id:'schema'}) RETURN m.version AS v LIMIT 1"
            ).single()
            if meta and meta["v"] is not None:
                return False
            existing = sess.run("MATCH (n:Entity) RETURN count(n) AS c").single()
            if existing and int(existing["c"]) > 0:
                logger.warning("检测到非空库但缺少 SchemaMeta，跳过自动初始化，请执行迁移脚本")
                return False

            logger.info("检测到空库且 KG_AUTO_INIT=true，开始自动初始化 Schema %s ...", SCHEMA_VERSION)
            for name, label, prop in _CONSTRAINTS:
                sess.run(
                    f"CREATE CONSTRAINT {name} IF NOT EXISTS "
                    f"FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE"
                )
            for name, label, props in _RANGE_INDEXES:
                cols = ", ".join(f"n.{p}" for p in props)
                sess.run(
                    f"CREATE INDEX {name} IF NOT EXISTS FOR (n:{label}) ON ({cols})"
                )
            sess.run(
                "CREATE FULLTEXT INDEX section_fulltext IF NOT EXISTS "
                "FOR (n:Section) ON EACH [n.text, n.heading] " + _FULLTEXT_OPTIONS
            )
            sess.run(
                "CREATE FULLTEXT INDEX entity_text_fulltext IF NOT EXISTS "
                "FOR (n:Entity) ON EACH [n.description, n.goal, n.symptom, n.notes, n.steps, n.method, n.result] "
                + _FULLTEXT_OPTIONS
            )
            sess.run(
                "CREATE FULLTEXT INDEX entity_fulltext IF NOT EXISTS "
                "FOR (n:Entity) ON EACH [n.name, n.title, n.key, n.summary, n.aliases] "
                + _FULLTEXT_OPTIONS
            )

            now = _now_iso()
            core_name = os.environ.get("KG_CORE_NAME", "Core").strip() or "Core"
            core_key = os.environ.get("KG_CORE_KEY", "core:root").strip() or "core:root"
            sess.run(
                "MERGE (c:Entity:Core {key: $key}) "
                "ON CREATE SET c.id = $key, c.name = $name, c.rank = 0, "
                "c.status = 'active', c.summary = $summary, c.aliases = [$name], "
                "c.created_at = $now, c.updated_at = $now, c.created_by = 'bootstrap'",
                key=core_key,
                name=core_name,
                summary="知识图谱 0 级中心根节点",
                now=now,
            )
            sess.run(
                "MERGE (m:SchemaMeta {id: 'schema'}) "
                "SET m.version = $ver, m.updated_at = $now, m.initialized_by = 'bootstrap'",
                ver=SCHEMA_VERSION,
                now=now,
            )
            logger.info("空库自动初始化完成（schema=%s, core=%s）", SCHEMA_VERSION, core_key)
            return True
    except Exception as exc:  # noqa: BLE001 - 库暂不可用时不阻断进程启动
        logger.warning("自动初始化跳过（数据库暂不可用或异常）：%s", exc)
        return False


async def ensure_initialized() -> bool:
    return await asyncio.to_thread(ensure_initialized_sync)
