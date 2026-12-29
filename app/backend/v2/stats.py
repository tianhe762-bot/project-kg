"""GET /api/v2/stats —— 仪表盘聚合数据（v3）。

数据源（docs/11 D11）：
- 图库：各类型数量/状态分布、未解决 Issue、离线 Server、最近更新 20 条、Document/Section 计数；
- 文件（不挂载 backups/）：APPDATA_DIR/backup_status.json（backup.sh 收尾原子写入）、
  APPDATA_DIR/health/latest.json（graph_health_v2.py --json --save 原子写入）；
  文件缺失返回 null，不报错；带 modified_at / age_seconds 供前端“过期标黄”。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from .. import config
from . import read, registry
from .gate import GATE

RECENT_LIMIT = 20
COUNT_KEYS = {
    "Core": "cores",
    "Server": "servers",
    "Service": "services",
    "Project": "projects",
    "Issue": "issues",
    "Solution": "solutions",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _status_file(path: str) -> tuple[dict | None, dict | None]:
    """读取状态 JSON：返回 (data|None, meta|None)；缺失/损坏都不抛错。"""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (FileNotFoundError, OSError, ValueError):
        return None, None
    try:
        stat = os.stat(path)
        modified = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds")
        age = max(0, int(datetime.now(timezone.utc).timestamp() - stat.st_mtime))
    except OSError:
        modified, age = None, None
    return data, {"path": path, "modified_at": modified, "age_seconds": age}


def _distributions(sess) -> tuple[dict, dict, dict]:
    rows = sess.run(
        "MATCH (n) WHERE n:Entity AND n.deleted_at IS NULL "
        "RETURN head([l IN labels(n) WHERE l IN $labels]) AS label, "
        "coalesce(n.status, '') AS status, count(*) AS c",
        labels=list(registry.ENTITY_LABELS),
    )
    counts = {key: 0 for key in COUNT_KEYS.values()}
    active = {key: 0 for key in COUNT_KEYS.values()}
    dist: dict[str, dict[str, int]] = {label: {} for label in registry.ENTITY_LABELS}
    for row in rows:
        label = row["label"]
        if label not in dist:
            continue
        status = str(row["status"] or "")
        count = int(row["c"] or 0)
        key = COUNT_KEYS.get(label, label)
        counts[key] = counts.get(key, 0) + count
        dist[label][status] = dist[label].get(status, 0) + count
        spec = registry.ENTITY_TYPES.get(label)
        groups = (spec.status.groups if spec else {}) or {}
        if status not in set(groups.get("archived", ())):
            active[key] = active.get(key, 0) + count
    return counts, active, dist


def _label_stats(label: str, dist: dict[str, int]) -> dict:
    spec = registry.ENTITY_TYPES.get(label)
    groups = (spec.status.groups if spec else {}) or {}
    # “未解决/活跃”严格按注册表 status.groups.active 统计（Issue: open/unfixed），
    # 与 /entities?status_group=active 的列表口径一致；不再用“排除 resolved”的补集算法，
    # 避免把空状态或未登记状态算进未解决（2026-12-04 仪表盘 189 vs 33 的根因）。
    active = set(groups.get("active", ()))
    unresolved = sum(count for status, count in dist.items() if status in active)
    resolved = set(groups.get("resolved", ()))
    resolved_count = sum(count for status, count in dist.items() if status in resolved)
    return {
        "total": sum(dist.values()),
        "unresolved": unresolved,
        "resolved": resolved_count,
        "by_status": dict(sorted(dist.items())),
    }


def _recent(sess) -> list[dict]:
    rows = sess.run(
        "MATCH (n) WHERE n:Entity AND n.deleted_at IS NULL "
        "RETURN n.id AS id, n.key AS key, "
        "head([l IN labels(n) WHERE l IN $labels]) AS label, "
        "coalesce(n.name, n.id) AS name, n.status AS status, "
        "toString(n.updated_at) AS updated_at "
        "ORDER BY n.updated_at DESC, n.id LIMIT $limit",
        labels=list(registry.ENTITY_LABELS), limit=RECENT_LIMIT,
    )
    return [dict(row) for row in rows]


def _document_stats(sess) -> dict:
    documents = sess.run(
        "MATCH (d:Document) RETURN count(d) AS total, "
        "sum(CASE WHEN coalesce(d.managed_by, CASE WHEN d.path STARTS WITH 'web/' THEN 'web' ELSE 'file' END) = 'web' "
        "THEN 1 ELSE 0 END) AS web"
    ).single()
    sections = sess.run(
        "MATCH (s:Section) RETURN count(s) AS total, "
        "sum(CASE WHEN s.archived_at IS NULL THEN 1 ELSE 0 END) AS active"
    ).single()
    return {
        "documents": {
            "total": int(documents["total"] or 0),
            "web": int(documents["web"] or 0),
            "file": int((documents["total"] or 0) - (documents["web"] or 0)),
        },
        "sections": {
            "total": int(sections["total"] or 0),
            "active": int(sections["active"] or 0),
        },
    }


def stats() -> dict:
    """聚合仪表盘数据；schema 门禁降级时 degraded=true（读接口仍 200）。"""
    appdata = config.load().appdata_dir
    backup, backup_meta = _status_file(os.path.join(appdata, "backup_status.json"))
    health, health_meta = _status_file(os.path.join(appdata, "health", "latest.json"))
    with read._session() as sess:
        counts, counts_active, dist = _distributions(sess)
        issues = _label_stats("Issue", dist.get("Issue") or {})
        servers = _label_stats("Server", dist.get("Server") or {})
        offline = int((dist.get("Server") or {}).get("offline", 0))
        archived_entities = sess.run(
            "MATCH (n:Archived) WHERE coalesce(n.merged_into,'') = '' RETURN count(n) AS total"
        ).single()["total"]
        recent = _recent(sess)
        documents = _document_stats(sess)
    return {
        "generated_at": _now_iso(),
        "degraded": not GATE.ready,
        "schema": GATE.snapshot(),
        "counts": counts,
        "counts_active": counts_active,
        "total": sum(counts.values()),
        "status_distribution": dist,
        "issues": issues,
        "servers": {**servers, "offline": offline},
        "projects": _label_stats("Project", dist.get("Project") or {}),
        "services": _label_stats("Service", dist.get("Service") or {}),
        "solutions": _label_stats("Solution", dist.get("Solution") or {}),
        "archived": int(archived_entities or 0),
        "recent": recent,
        **documents,
        "backup": backup,
        "backup_meta": backup_meta,
        "health": health,
        "health_meta": health_meta,
    }
