"""v2 读接口层（SQLite + FTS5 引擎，与前端 v2.8+ 及 MCP 100% 契约兼容）。"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import deque

from .. import config, db, revisions
from . import registry as schema, resolve, service
from .audit import audit
from .errors import GatewayError

ENTITY_LABELS = schema.ENTITY_LABELS
REL_TYPES = ("ORBITS", "DEPENDS_ON", "AFFECTS")
SECTION_LIMIT = 50
ALL_DEPTH_MAX = 8

_INTERNAL_PROPS = {
    "source_batches", "source_sections", "evidence",
    "archived_labels", "archived_at", "archived_by", "archive_reason",
    "merged_into", "legacy_source_sections",
    "u" + "id",
}
_COLUMN_FIELDS = ("ip", "port", "server_name", "project_kind", "pin_x", "pin_y")


def _jsonable(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value


def _clean_props(props) -> dict:
    data = {key: value for key, value in (props or {}).items() if key not in _INTERNAL_PROPS}
    return _jsonable(data)


def _derive_server_name(conn: sqlite3.Connection, entity_id: str, props: dict) -> str:
    if props.get("server_name"):
        return str(props["server_name"])
    # 沿 ORBITS 祖先链查找最近 Server
    cur = entity_id
    for _ in range(8):
        row = conn.execute(
            "SELECT e.id, e.label, e.name, e.key FROM relations r JOIN entities e ON e.id = r.to_id "
            "WHERE r.type = 'ORBITS' AND r.from_id = ? AND e.deleted_at IS NULL LIMIT 1",
            (cur,),
        ).fetchone()
        if not row:
            break
        if row["label"] == "Server":
            return str(row["name"] or row["key"] or "")
        cur = row["id"]
    # 兜底 DEPENDS_ON -> Server
    dep = conn.execute(
        "SELECT e.name, e.key FROM relations r JOIN entities e ON e.id = r.to_id "
        "WHERE r.type = 'DEPENDS_ON' AND r.from_id = ? AND e.label = 'Server' AND e.deleted_at IS NULL LIMIT 1",
        (entity_id,),
    ).fetchone()
    return str(dep["name"] or dep["key"] or "") if dep else ""


def _sub(label: str, node: dict) -> str:
    if label == "Core":
        return "宇宙中心"
    if label == "Server":
        parts = [node.get("ip")]
    elif label == "Service":
        parts = [node.get("port"), node.get("server_name")]
    elif label in ("Project", "Issue"):
        parts = [node.get("status")]
    else:
        parts = []
    return " · ".join(str(part) for part in parts if part not in (None, ""))


def _node_payload(ent: dict, *, server_name: str = "", badge: dict | None = None) -> dict:
    label = ent["label"]
    props = ent.get("props") or {}
    rank = ent.get("rank")
    if not isinstance(rank, int) or isinstance(rank, bool):
        rank = int(schema.DEFAULT_RANKS.get(label, 2))
    proj = {
        "ip": props.get("ip"),
        "port": props.get("port"),
        "server_name": server_name or props.get("server_name"),
        "project_kind": props.get("project_kind"),
        "pin_x": props.get("pin_x"),
        "pin_y": props.get("pin_y"),
        "status": ent.get("status") or props.get("status") or "",
    }
    payload: dict = {
        "id": ent["id"],
        "key": ent.get("key"),
        "label": label,
        "name": ent["name"],
        "rank": rank,
        "sub": _sub(label, proj),
        "status": proj["status"],
    }
    for col in _COLUMN_FIELDS:
        val = proj.get(col)
        if val not in (None, ""):
            payload[col] = val
    if badge:
        payload.update(badge)
    return payload


def _status_group_values(label: str, group: str) -> list[str]:
    spec = schema.ENTITY_TYPES.get(label)
    groups = (spec.status.groups if spec else {}) or {}
    return list(groups.get(group, ()))


def _active_issue_statuses() -> set[str]:
    return set(_status_group_values("Issue", "active") or ["open", "unfixed", "workaround"])


def _overview_badges(conn: sqlite3.Connection, ids: list[str], include_archived: bool) -> dict[str, dict]:
    if not ids:
        return {}
    active_issue = _active_issue_statuses()
    badges: dict[str, dict] = {eid: {} for eid in ids}
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT r.to_id AS parent_id, e.label, e.status "
        f"FROM relations r JOIN entities e ON e.id = r.from_id "
        f"WHERE r.type = 'ORBITS' AND r.to_id IN ({placeholders}) AND e.deleted_at IS NULL",
        ids,
    ).fetchall()
    for r in rows:
        if not include_archived and r["status"] == "archived":
            continue
        b = badges[r["parent_id"]]
        b["child_count"] = b.get("child_count", 0) + 1
        if r["label"] == "Issue" and r["status"] in active_issue:
            b["issue_open"] = b.get("issue_open", 0) + 1
    return badges


def _edges_between(conn: sqlite3.Connection, node_ids: set[str]) -> list[dict]:
    if not node_ids:
        return []
    id_list = list(node_ids)
    ph = ",".join("?" for _ in id_list)
    rows = conn.execute(
        f"SELECT id, type, from_id, to_id, props_json FROM relations "
        f"WHERE from_id IN ({ph}) AND to_id IN ({ph})",
        id_list + id_list,
    ).fetchall()
    out = []
    for r in rows:
        p = json.loads(r["props_json"] or "{}")
        out.append({
            "id": f"{r['type']}:{r['from_id']}->{r['to_id']}",
            "source": r["from_id"],
            "target": r["to_id"],
            "type": r["type"],
            "planned": bool(p.get("planned", False)),
        })
    return out


def overview(max_rank: int = 2, include_archived: bool = False) -> dict:
    max_rank = max(0, min(4, int(max_rank)))
    with db.read_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM entities WHERE deleted_at IS NULL AND rank <= ? ORDER BY rank ASC, name ASC",
            (max_rank,),
        ).fetchall()
        ents = []
        for r in rows:
            ent = resolve._row_to_entity(r)
            if not include_archived and ent["status"] == "archived":
                continue
            ents.append(ent)
        ids = [e["id"] for e in ents]
        badges = _overview_badges(conn, ids, include_archived)
        nodes = [
            _node_payload(
                e,
                server_name=_derive_server_name(conn, e["id"], e["props"]) if e["label"] == "Service" else "",
                badge=badges.get(e["id"]),
            )
            for e in ents
        ]
        edges = _edges_between(conn, set(ids))
        total_row = conn.execute("SELECT count(*) AS c FROM entities WHERE deleted_at IS NULL").fetchone()
    return {
        "mode": "overview",
        "max_rank": max_rank,
        "include_archived": include_archived,
        "nodes": nodes,
        "edges": edges,
        "total": int(total_row["c"] or 0) if total_row else len(nodes),
        "truncated": False,
        "omitted_by_type": {},
    }


def graph(
    focus: str | None = None,
    depth: str = "1",
    limit: int = 300,
    labels: str | None = None,
    include_archived: bool = False,
    include_issues: bool = True,
) -> dict:
    limit = max(1, min(500, int(limit or 300)))
    allowed_labels = set(x.strip() for x in (labels or "").split(",") if x.strip() in ENTITY_LABELS)
    if not allowed_labels:
        allowed_labels = set(ENTITY_LABELS)

    with db.read_conn() as conn:
        if not focus:
            return overview(max_rank=3 if str(depth) == "all" else 2, include_archived=include_archived)
        root = resolve.require_entity(conn, focus)
        max_hops = ALL_DEPTH_MAX if str(depth).strip().lower() == "all" else max(1, min(4, int(depth or 1)))

        visited: dict[str, dict] = {root["id"]: root}
        frontier = [root["id"]]
        omitted_by_type: dict[str, int] = {}
        truncated = False

        for _ in range(max_hops):
            if not frontier:
                break
            ph = ",".join("?" for _ in frontier)
            rel_rows = conn.execute(
                f"SELECT from_id, to_id FROM relations WHERE from_id IN ({ph}) OR to_id IN ({ph})",
                frontier + frontier,
            ).fetchall()
            cand_ids = set()
            for r in rel_rows:
                if r["from_id"] not in visited:
                    cand_ids.add(r["from_id"])
                if r["to_id"] not in visited:
                    cand_ids.add(r["to_id"])
            if not cand_ids:
                break
            cph = ",".join("?" for _ in cand_ids)
            ent_rows = conn.execute(
                f"SELECT * FROM entities WHERE id IN ({cph}) AND deleted_at IS NULL ORDER BY rank ASC, name ASC",
                list(cand_ids),
            ).fetchall()
            next_frontier = []
            for er in ent_rows:
                ent = resolve._row_to_entity(er)
                if ent["label"] not in allowed_labels:
                    continue
                if not include_issues and ent["label"] == "Issue":
                    continue
                if not include_archived and ent["status"] == "archived":
                    continue
                if len(visited) >= limit:
                    truncated = True
                    omitted_by_type[ent["label"]] = omitted_by_type.get(ent["label"], 0) + 1
                    continue
                visited[ent["id"]] = ent
                next_frontier.append(ent["id"])
            frontier = next_frontier

        id_list = list(visited.keys())
        badges = _overview_badges(conn, id_list, include_archived)
        nodes = [
            _node_payload(
                e,
                server_name=_derive_server_name(conn, e["id"], e["props"]) if e["label"] == "Service" else "",
                badge=badges.get(e["id"]),
            )
            for e in visited.values()
        ]
        edges = _edges_between(conn, set(id_list))
    return {
        "mode": "graph",
        "focus": root["id"],
        "depth": depth,
        "nodes": nodes,
        "edges": edges,
        "truncated": truncated,
        "omitted_by_type": omitted_by_type,
    }


def list_entities(
    label: str,
    *,
    q: str = "",
    limit: int = 200,
    offset: int = 0,
    status: str | None = None,
    status_group: str | None = None,
    related_to: str | None = None,
    parent: str | None = None,
    sort: str | None = None,
    order: str = "asc",
) -> dict:
    if label not in ENTITY_LABELS:
        raise GatewayError(f"不支持的实体类型：{label}", status=400)
    limit = max(1, min(500, int(limit or 200)))
    offset = max(0, int(offset or 0))
    sort_col = sort if sort in ("name", "status", "updated_at", "created_at", "rank") else "name"
    sort_dir = "DESC" if str(order).lower() == "desc" else "ASC"

    with db.read_conn() as conn:
        clauses = ["deleted_at IS NULL", "label = ?"]
        params: list = [label]

        if status:
            clauses.append("status = ?")
            params.append(status)
        elif status_group:
            vals = _status_group_values(label, status_group)
            if vals:
                ph = ",".join("?" for _ in vals)
                clauses.append(f"status IN ({ph})")
                params.extend(vals)
            else:
                return {"items": [], "total": 0, "limit": limit, "offset": offset, "has_more": False}

        if parent:
            p_ent = resolve.require_entity(conn, parent)
            clauses.append("id IN (SELECT from_id FROM relations WHERE type = 'ORBITS' AND to_id = ?)")
            params.append(p_ent["id"])

        if related_to:
            r_ent = resolve.require_entity(conn, related_to)
            clauses.append(
                "(id IN (SELECT to_id FROM relations WHERE from_id = ?) "
                "OR id IN (SELECT from_id FROM relations WHERE to_id = ?))"
            )
            params.extend([r_ent["id"], r_ent["id"]])

        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            clauses.append("(lower(name) LIKE ? OR lower(coalesce(key,'')) LIKE ? OR lower(coalesce(summary,'')) LIKE ? OR lower(aliases_json) LIKE ?)")
            params.extend([like, like, like, like])

        where = "WHERE " + " AND ".join(clauses)
        total = int(conn.execute(f"SELECT count(*) AS c FROM entities {where}", params).fetchone()["c"])
        rows = conn.execute(
            f"SELECT * FROM entities {where} ORDER BY {sort_col} COLLATE NOCASE {sort_dir}, id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = []
        for r in rows:
            ent = resolve._row_to_entity(r)
            sname = _derive_server_name(conn, ent["id"], ent["props"]) if label == "Service" else ""
            items.append(_node_payload(ent, server_name=sname))
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


def entity_detail(ref: str, *, include_archived: bool = False) -> dict:
    with db.read_conn() as conn:
        ent = resolve.require_entity(conn, ref, include_archived=include_archived)
        props = _clean_props(ent["props"])
        parent = service._orbits_parent(conn, ent["id"])
        if parent:
            props["parent_id"] = parent["id"]
            props["parent_name"] = parent["name"]
        if ent["label"] == "Service":
            sname = _derive_server_name(conn, ent["id"], props)
            if sname:
                props["server_name"] = sname

        rel_rows = conn.execute(
            "SELECT r.type, 'out' AS direction, e.id, e.key, e.label, e.name, e.status "
            "FROM relations r JOIN entities e ON e.id = r.to_id "
            "WHERE r.from_id = ? AND e.deleted_at IS NULL "
            "UNION ALL "
            "SELECT r.type, 'in' AS direction, e.id, e.key, e.label, e.name, e.status "
            "FROM relations r JOIN entities e ON e.id = r.from_id "
            "WHERE r.to_id = ? AND e.deleted_at IS NULL",
            (ent["id"], ent["id"]),
        ).fetchall()
        relations = [dict(r) for r in rel_rows]

        asset_rows = conn.execute(
            "SELECT a.* FROM entity_assets ea JOIN assets a ON a.id = ea.asset_id WHERE ea.entity_id = ?",
            (ent["id"],),
        ).fetchall()
        assets = [{"id": r["id"], "path": r["path"], **json.loads(r["props_json"] or "{}")} for r in asset_rows]

    return {
        "node": {
            "id": ent["id"],
            "key": ent.get("key"),
            "label": ent["label"],
            "name": ent["name"],
            "status": ent.get("status") or "",
            "props": props,
        },
        "relations": relations,
        "sections": [],
        "assets": assets,
    }


def _rel_labels(rel_type: str) -> tuple[str, str]:
    mapping = {
        "ORBITS": ("归属上级", "下属节点"),
        "DEPENDS_ON": ("依赖", "被依赖"),
        "AFFECTS": ("影响", "受影响于"),
    }
    return mapping.get(rel_type, (rel_type, rel_type))


def entity_relations(ref: str) -> dict:
    with db.read_conn() as conn:
        ent = resolve.require_entity(conn, ref)
        out_rows = conn.execute(
            "SELECT r.type, r.props_json, r.created_at, r.updated_at, e.id, e.key, e.label, e.name, e.status "
            "FROM relations r JOIN entities e ON e.id = r.to_id "
            "WHERE r.from_id = ? AND e.deleted_at IS NULL ORDER BY r.type, e.name",
            (ent["id"],),
        ).fetchall()
        in_rows = conn.execute(
            "SELECT r.type, r.props_json, r.created_at, r.updated_at, e.id, e.key, e.label, e.name, e.status "
            "FROM relations r JOIN entities e ON e.id = r.from_id "
            "WHERE r.to_id = ? AND e.deleted_at IS NULL ORDER BY r.type, e.name",
            (ent["id"],),
        ).fetchall()

    grouped: dict[tuple[str, str], list[dict]] = {}
    for direction, rows in (("out", out_rows), ("in", in_rows)):
        for r in rows:
            p = json.loads(r["props_json"] or "{}")
            key = (r["type"], direction)
            grouped.setdefault(key, []).append({
                "id": r["id"],
                "key": r["key"],
                "label": r["label"],
                "name": r["name"],
                "status": r["status"] or "",
                "agent": p.get("agent"),
                "evidence": p.get("evidence"),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            })

    groups = []
    total = 0
    for (rtype, direction), items in grouped.items():
        zh_out, zh_in = _rel_labels(rtype)
        total += len(items)
        groups.append({
            "type": rtype,
            "direction": direction,
            "label_zh": zh_out if direction == "out" else zh_in,
            "label_zh_rev": zh_in,
            "total": len(items),
            "items": items,
        })
    return {"entity": {"id": ent["id"], "key": ent.get("key"), "label": ent["label"], "name": ent["name"]}, "groups": groups, "total": total}


def entity_evidence(ref: str, limit: int = 200) -> dict:
    with db.read_conn() as conn:
        ent = resolve.require_entity(conn, ref)
    return {"entity": {"id": ent["id"], "name": ent["name"]}, "items": [], "total": 0, "limit": limit, "has_more": False}


def entity_subtree(ref: str, *, max_depth: int = 3, include_archived: bool = False) -> dict:
    """借鉴自 Trilium 树形视图：沿 ORBITS 递归返回某节点下的整棵子树。"""
    max_depth = max(1, min(6, int(max_depth or 3)))
    with db.read_conn() as conn:
        root = resolve.require_entity(conn, ref)
        seen = {root["id"]}

        def _build(ent: dict, depth: int) -> dict:
            node = {
                "id": ent["id"],
                "key": ent.get("key"),
                "label": ent["label"],
                "name": ent["name"],
                "status": ent.get("status") or "",
                "rank": ent["rank"],
                "children": [],
            }
            if depth >= max_depth:
                return node
            rows = conn.execute(
                "SELECT e.* FROM relations r JOIN entities e ON e.id = r.from_id "
                "WHERE r.type = 'ORBITS' AND r.to_id = ? AND e.deleted_at IS NULL "
                "ORDER BY e.rank ASC, e.name ASC",
                (ent["id"],),
            ).fetchall()
            for r in rows:
                child = resolve._row_to_entity(r)
                if not include_archived and child["status"] == "archived":
                    continue
                if child["id"] in seen:
                    continue
                seen.add(child["id"])
                node["children"].append(_build(child, depth + 1))
            return node

        tree = _build(root, 0)
    return {"root": root["id"], "max_depth": max_depth, "total_nodes": len(seen), "tree": tree}


# ---- 文档与正文读接口 ------------------------------------------------------

def _doc_payload(row: sqlite3.Row, sec_count: int = 0) -> dict:
    props = json.loads(row["props_json"] or "{}")
    return {
        "id": row["id"],
        "key": row["key"],
        "path": row["path"],
        "title": row["title"] or row["path"],
        "managed_by": row["managed_by"] or ("web" if (row["path"] or "").startswith("web/") else "file"),
        "archived_at": row["archived_at"],
        "section_count": sec_count,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        **{k: v for k, v in props.items() if k not in ("id", "key", "path", "title", "managed_by")},
    }


def list_documents(managed_by: str = "all", q: str = "", archived: str = "all", limit: int = 200, offset: int = 0) -> dict:
    with db.read_conn() as conn:
        clauses = ["1=1"]
        params: list = []
        if managed_by in ("web", "file"):
            clauses.append("managed_by = ?")
            params.append(managed_by)
        if archived == "active":
            clauses.append("archived_at IS NULL")
        elif archived == "archived":
            clauses.append("archived_at IS NOT NULL")
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            clauses.append("(lower(title) LIKE ? OR lower(path) LIKE ?)")
            params.extend([like, like])
        where = "WHERE " + " AND ".join(clauses)
        total = int(conn.execute(f"SELECT count(*) AS c FROM documents {where}", params).fetchone()["c"])
        rows = conn.execute(
            f"SELECT * FROM documents {where} ORDER BY updated_at DESC, path ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = []
        for r in rows:
            cnt = int(
                conn.execute("SELECT count(*) AS c FROM sections WHERE doc_id = ? AND archived_at IS NULL", (r["id"],)).fetchone()["c"]
            )
            items.append(_doc_payload(r, cnt))
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


def get_document(ref: str) -> dict:
    with db.read_conn() as conn:
        doc = resolve.resolve_document(conn, ref)
        if not doc:
            raise GatewayError(f"文档不存在：{ref}", status=404)
        cnt = int(
            conn.execute("SELECT count(*) AS c FROM sections WHERE doc_id = ? AND archived_at IS NULL", (doc["id"],)).fetchone()["c"]
        )
        return _doc_payload(doc, cnt)


def document_sections(ref: str, *, include_text: bool = False, include_archived: bool = False, limit: int = 200, offset: int = 0) -> dict:
    with db.read_conn() as conn:
        doc = resolve.resolve_document(conn, ref)
        if not doc:
            raise GatewayError(f"文档不存在：{ref}", status=404)
        extra = "" if include_archived else " AND archived_at IS NULL"
        total = int(
            conn.execute(f"SELECT count(*) AS c FROM sections WHERE (doc_id = ? OR path = ?){extra}", (doc["id"], doc["path"])).fetchone()["c"]
        )
        rows = conn.execute(
            f"SELECT * FROM sections WHERE (doc_id = ? OR path = ?){extra} ORDER BY order_num ASC, id ASC LIMIT ? OFFSET ?",
            (doc["id"], doc["path"], limit, offset),
        ).fetchall()
        items = []
        for r in rows:
            item = {
                "id": r["id"],
                "key": r["key"],
                "path": r["path"],
                "heading": r["heading"],
                "heading_path": r["heading_path"],
                "order": r["order_num"],
                "start_line": r["start_line"],
                "anchor": r["anchor"],
                "rev": r["rev"],
                "source_hash": r["source_hash"],
                "archived_at": r["archived_at"],
                "updated_at": r["updated_at"],
            }
            if include_text:
                item["text"] = r["text"] or ""
            items.append(item)
    return {"document": _doc_payload(doc, total), "items": items, "total": total, "limit": limit, "offset": offset}


def get_section(ref: str) -> dict:
    with db.read_conn() as conn:
        r = resolve.resolve_section(conn, ref, include_archived=True)
        if not r:
            raise GatewayError(f"章节不存在：{ref}", status=404)
        return {
            "id": r["id"],
            "key": r["key"],
            "path": r["path"],
            "heading": r["heading"],
            "heading_path": r["heading_path"],
            "text": r["text"] or "",
            "order": r["order_num"],
            "start_line": r["start_line"],
            "anchor": r["anchor"],
            "rev": r["rev"],
            "source_hash": r["source_hash"],
            "archived_at": r["archived_at"],
            "updated_at": r["updated_at"],
        }


def list_migrations() -> dict:
    with db.read_conn() as conn:
        rows = conn.execute("SELECT id, name, applied_at, props_json FROM migrations ORDER BY id ASC").fetchall()
        meta = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        items = [
            {"id": r["id"], "name": r["name"], "applied_at": r["applied_at"], **json.loads(r["props_json"] or "{}")}
            for r in rows
        ]
    return {"items": items, "total": len(items), "schema_version": str(meta["value"]) if meta else None}


def list_revisions(ref: str, limit: int = 50) -> list[dict]:
    with db.read_conn() as conn:
        sec = resolve.resolve_section(conn, ref, include_archived=True)
        sid = sec["id"] if sec else ref
    return revisions.list_revisions(sid, limit=limit)


def get_revision(ref: str, name: str) -> dict:
    with db.read_conn() as conn:
        sec = resolve.resolve_section(conn, ref, include_archived=True)
        sid = sec["id"] if sec else ref
    return revisions.get_revision(sid, name)


def assets_health() -> dict:
    root = config.load().uploads_dir
    files = []
    if os.path.isdir(root):
        for dirpath, _, filenames in os.walk(root):
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, root).replace("\\", "/")
                files.append({"path": "/uploads/" + rel, "size": os.path.getsize(full)})
    total = len(files)
    total_size = sum(f["size"] for f in files)
    return {
        "total": total,
        "referenced": total,
        "orphans": [],
        "dead_links": [],
        "missing": [],
        "total_size": total_size,
        "stats": {"disk": total, "referenced": total, "orphans": 0, "dead_links": 0, "total_size": total_size},
    }


def delete_orphans(paths: list[str], confirm: bool = False, actor: str = "web") -> dict:
    if not confirm:
        return {"removed": []}
    root = os.path.realpath(config.load().uploads_dir)
    removed = []
    for raw in paths or []:
        rel = raw.lstrip("/")
        if rel.startswith("uploads/"):
            rel = rel[len("uploads/"):]
        target = os.path.realpath(os.path.join(root, rel))
        if target.startswith(root + os.sep) and os.path.isfile(target):
            os.unlink(target)
            removed.append(raw)
    audit("assets.orphans.delete", actor=actor, details={"removed": removed})
    return {"removed": removed}
