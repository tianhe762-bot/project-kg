"""实体/文档/章节统一寻址（SQLite 版：id → key → aliases → name，多命中抛 AmbiguousRef 409）。"""
from __future__ import annotations

import json
import sqlite3

from .errors import AmbiguousRef, GatewayError


def _row_to_entity(row: sqlite3.Row) -> dict:
    props = json.loads(row["props_json"] or "{}")
    aliases = json.loads(row["aliases_json"] or "[]")
    props["id"] = row["id"]
    if row["key"]:
        props["key"] = row["key"]
    props["name"] = row["name"]
    if row["status"] is not None:
        props["status"] = row["status"]
    props["rank"] = int(row["rank"])
    if row["summary"] is not None:
        props["summary"] = row["summary"]
    props["aliases"] = aliases
    if row["created_at"]:
        props.setdefault("created_at", row["created_at"])
    if row["updated_at"]:
        props["updated_at"] = row["updated_at"]
    return {
        "id": row["id"],
        "key": row["key"],
        "label": row["label"],
        "labels": ["Entity", row["label"]],
        "name": row["name"],
        "status": row["status"] or "",
        "rank": int(row["rank"]),
        "summary": row["summary"] or "",
        "aliases": aliases,
        "props": props,
        "deleted_at": row["deleted_at"],
        "deleted_by": row["deleted_by"] or "",
        "delete_reason": row["delete_reason"] or "",
        "merged_into": row["merged_into"] or "",
        "created_at": row["created_at"] or "",
        "updated_at": row["updated_at"] or "",
    }


def resolve_entity(
    conn: sqlite3.Connection,
    ref: str,
    *,
    include_archived: bool = False,
    label: str | None = None,
) -> dict | None:
    """按 id -> key -> aliases -> name 顺序解析实体；多命中抛 AmbiguousRef(409)。"""
    text = (ref or "").strip()
    if not text:
        return None
    where_alive = "" if include_archived else " AND deleted_at IS NULL"
    where_lbl = " AND label = ?" if label else ""
    extra = (label,) if label else ()

    # 1. id 精确匹配
    row = conn.execute(
        f"SELECT * FROM entities WHERE id = ?{where_alive}{where_lbl} LIMIT 1",
        (text, *extra),
    ).fetchone()
    if row:
        return _row_to_entity(row)

    # 2. key 精确匹配
    row = conn.execute(
        f"SELECT * FROM entities WHERE key = ?{where_alive}{where_lbl} LIMIT 1",
        (text, *extra),
    ).fetchone()
    if row:
        return _row_to_entity(row)

    # 3. aliases 精确匹配（大小写不敏感）
    lowered = text.lower()
    rows = conn.execute(
        f"SELECT * FROM entities WHERE aliases_json != '[]'{where_alive}{where_lbl}",
        extra,
    ).fetchall()
    alias_hits = []
    for r in rows:
        aliases = json.loads(r["aliases_json"] or "[]")
        if any(str(a).strip().lower() == lowered for a in aliases):
            alias_hits.append(_row_to_entity(r))
    if len(alias_hits) == 1:
        return alias_hits[0]
    if len(alias_hits) > 1:
        raise AmbiguousRef(
            f"别名 '{text}' 命中 {len(alias_hits)} 个实体，请改用 id 或 key",
            candidates=[{"id": x["id"], "key": x["key"], "label": x["label"], "name": x["name"]} for x in alias_hits[:10]],
        )

    # 4. name 精确匹配（大小写不敏感）
    name_rows = conn.execute(
        f"SELECT * FROM entities WHERE lower(name) = ?{where_alive}{where_lbl}",
        (lowered, *extra),
    ).fetchall()
    if len(name_rows) == 1:
        return _row_to_entity(name_rows[0])
    if len(name_rows) > 1:
        hits = [_row_to_entity(r) for r in name_rows]
        raise AmbiguousRef(
            f"名称 '{text}' 命中 {len(hits)} 个实体，请改用 id 或 key",
            candidates=[{"id": x["id"], "key": x["key"], "label": x["label"], "name": x["name"]} for x in hits[:10]],
        )
    return None


def require_entity(
    conn: sqlite3.Connection,
    ref: str,
    *,
    include_archived: bool = False,
    label: str | None = None,
) -> dict:
    hit = resolve_entity(conn, ref, include_archived=include_archived, label=label)
    if not hit:
        raise GatewayError(f"实体不存在：{ref}", status=404, code="not_found")
    return hit


def resolve_document(conn: sqlite3.Connection, ref: str) -> sqlite3.Row | None:
    text = (ref or "").strip()
    if not text:
        return None
    for col in ("id", "key", "path"):
        row = conn.execute(f"SELECT * FROM documents WHERE {col} = ? LIMIT 1", (text,)).fetchone()
        if row:
            return row
    return None


def resolve_section(conn: sqlite3.Connection, ref: str, *, include_archived: bool = True) -> sqlite3.Row | None:
    text = (ref or "").strip()
    if not text:
        return None
    extra = "" if include_archived else " AND archived_at IS NULL"
    for col in ("id", "key"):
        row = conn.execute(f"SELECT * FROM sections WHERE {col} = ?{extra} LIMIT 1", (text,)).fetchone()
        if row:
            return row
    return None
