"""GET /api/v2/stats —— 仪表盘聚合数据（SQLite 版）。"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from .. import config, db
from . import registry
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


def _label_stats(label: str, dist: dict[str, int]) -> dict:
    spec = registry.ENTITY_TYPES.get(label)
    groups = (spec.status.groups if spec else {}) or {}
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


def stats() -> dict:
    appdata = config.load().appdata_dir
    backup, backup_meta = _status_file(os.path.join(appdata, "backup_status.json"))
    health_data, health_meta = _status_file(os.path.join(appdata, "health", "latest.json"))

    counts = {key: 0 for key in COUNT_KEYS.values()}
    counts_active = {key: 0 for key in COUNT_KEYS.values()}
    dist: dict[str, dict[str, int]] = {label: {} for label in registry.ENTITY_LABELS}

    with db.read_conn() as conn:
        rows = conn.execute(
            "SELECT label, coalesce(status, '') AS status, count(*) AS c "
            "FROM entities WHERE deleted_at IS NULL GROUP BY label, coalesce(status, '')"
        ).fetchall()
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
                counts_active[key] = counts_active.get(key, 0) + count

        archived_row = conn.execute(
            "SELECT count(*) AS total FROM entities "
            "WHERE deleted_at IS NOT NULL AND coalesce(merged_into, '') = ''"
        ).fetchone()
        archived_entities = int(archived_row["total"] or 0) if archived_row else 0

        recent_rows = conn.execute(
            "SELECT id, key, label, name, status, updated_at FROM entities "
            "WHERE deleted_at IS NULL ORDER BY updated_at DESC, id LIMIT ?",
            (RECENT_LIMIT,),
        ).fetchall()
        recent = [dict(r) for r in recent_rows]

        doc_row = conn.execute(
            "SELECT count(*) AS total, "
            "sum(CASE WHEN coalesce(managed_by, CASE WHEN path LIKE 'web/%' THEN 'web' ELSE 'file' END) = 'web' "
            "THEN 1 ELSE 0 END) AS web FROM documents"
        ).fetchone()
        sec_row = conn.execute(
            "SELECT count(*) AS total, "
            "sum(CASE WHEN archived_at IS NULL THEN 1 ELSE 0 END) AS active FROM sections"
        ).fetchone()

    doc_total = int(doc_row["total"] or 0) if doc_row else 0
    doc_web = int(doc_row["web"] or 0) if doc_row else 0
    sec_total = int(sec_row["total"] or 0) if sec_row else 0
    sec_active = int(sec_row["active"] or 0) if sec_row else 0

    issues = _label_stats("Issue", dist.get("Issue") or {})
    servers = _label_stats("Server", dist.get("Server") or {})
    offline = int((dist.get("Server") or {}).get("offline", 0))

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
        "archived": archived_entities,
        "recent": recent,
        "documents": {"total": doc_total, "web": doc_web, "file": doc_total - doc_web},
        "sections": {"total": sec_total, "active": sec_active},
        "backup": backup,
        "backup_meta": backup_meta,
        "health": health_data,
        "health_meta": health_meta,
    }
