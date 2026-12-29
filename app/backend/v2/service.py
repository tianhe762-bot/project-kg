"""v2 写入业务服务层（SQLite + FTS5 引擎，完整保留 Schema v4.0 规则与审计）。"""
from __future__ import annotations

import difflib
import json
import os
import sqlite3
from datetime import datetime, timezone

from .. import db, revisions
from . import identity, registry as schema, resolve, texthash
from .audit import audit
from .errors import AmbiguousRef, GatewayError

REL_TYPES = ("ORBITS", "DEPENDS_ON", "AFFECTS")
HOST_BASE = os.environ.get("KG_HOST_BASE", "/app")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _clean(value):
    if isinstance(value, str):
        return value.strip()
    return value


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _business_label(labels) -> str | None:
    for item in labels or ():
        if item in schema.ENTITY_LABELS:
            return item
    return None


def _node_rank(node: dict) -> int:
    label = node.get("label") or ""
    if label == "Core":
        return 0
    raw = node.get("rank")
    if isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= 4:
        return raw
    return int(schema.DEFAULT_RANKS.get(label, 2))


def _normalize_aliases(aliases) -> list[str]:
    if not aliases:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in aliases:
        if not isinstance(raw, str):
            continue
        text = raw.strip()
        if not text:
            continue
        low = text.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(text)
    return out


def _normalize_removed_aliases(aliases) -> list[str]:
    return _normalize_aliases(aliases)


def _find_core(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        "SELECT * FROM entities WHERE label = 'Core' AND deleted_at IS NULL LIMIT 1"
    ).fetchone()
    return resolve._row_to_entity(row) if row else None


def _orbits_parent(conn: sqlite3.Connection, entity_id: str) -> dict | None:
    row = conn.execute(
        "SELECT e.* FROM relations r JOIN entities e ON e.id = r.to_id "
        "WHERE r.type = 'ORBITS' AND r.from_id = ? AND e.deleted_at IS NULL LIMIT 1",
        (entity_id,),
    ).fetchone()
    return resolve._row_to_entity(row) if row else None


def _orbits_children(conn: sqlite3.Connection, entity_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT e.* FROM relations r JOIN entities e ON e.id = r.from_id "
        "WHERE r.type = 'ORBITS' AND r.to_id = ? AND e.deleted_at IS NULL",
        (entity_id,),
    ).fetchall()
    return [resolve._row_to_entity(r) for r in rows]


def _check_orbits_cycle(conn: sqlite3.Connection, child_id: str, new_parent_id: str) -> None:
    if child_id == new_parent_id:
        raise GatewayError("ORBITS 关系不能指向自身", status=409, code="cycle_conflict")
    cur = new_parent_id
    visited = {child_id}
    for _ in range(64):
        if cur in visited:
            raise GatewayError("ORBITS 主干归属树不允许形成环", status=409, code="cycle_conflict")
        visited.add(cur)
        row = conn.execute(
            "SELECT to_id FROM relations WHERE type = 'ORBITS' AND from_id = ? LIMIT 1",
            (cur,),
        ).fetchone()
        if not row:
            break
        cur = row["to_id"]


def _check_depends_cycle(conn: sqlite3.Connection, src_id: str, dst_id: str) -> None:
    if src_id == dst_id:
        raise GatewayError("DEPENDS_ON 不能指向自身", status=409, code="cycle_conflict")
    frontier = [dst_id]
    visited = {dst_id}
    for _ in range(32):
        if not frontier:
            break
        placeholders = ",".join("?" for _ in frontier)
        rows = conn.execute(
            f"SELECT to_id FROM relations WHERE type = 'DEPENDS_ON' AND from_id IN ({placeholders})",
            frontier,
        ).fetchall()
        nxt = []
        for r in rows:
            tid = r["to_id"]
            if tid == src_id:
                raise GatewayError("DEPENDS_ON 关系将形成环", status=409, code="cycle_conflict")
            if tid not in visited:
                visited.add(tid)
                nxt.append(tid)
        frontier = nxt


def _check_rank_with_parent(child_rank: int, parent: dict) -> None:
    parent_rank = _node_rank(parent)
    if parent_rank > child_rank:
        raise GatewayError(
            f"星级倒挂：上级 {parent['name']}（{parent_rank}级）不能高于下级（{child_rank}级）",
            status=409,
            code="rank_conflict",
        )


def _check_aliases_available(conn: sqlite3.Connection, aliases: list[str], exclude_id: str = "") -> None:
    if not aliases:
        return
    want = {a.lower() for a in aliases}
    rows = conn.execute(
        "SELECT id, key, name, aliases_json FROM entities WHERE deleted_at IS NULL"
    ).fetchall()
    for r in rows:
        if r["id"] == exclude_id:
            continue
        if r["key"] and r["key"].lower() in want:
            raise GatewayError(f"别名已被占用：{r['key']}（属于 {r['name']}）", status=409, code="alias_conflict")
        for a in json.loads(r["aliases_json"] or "[]"):
            if str(a).strip().lower() in want:
                raise GatewayError(f"别名已被占用：{a}（属于 {r['name']}）", status=409, code="alias_conflict")


def _set_orbits(conn: sqlite3.Connection, child_id: str, parent_id: str, now: str) -> None:
    conn.execute("DELETE FROM relations WHERE type = 'ORBITS' AND from_id = ?", (child_id,))
    conn.execute(
        "INSERT OR REPLACE INTO relations(type, from_id, to_id, props_json, created_at, updated_at) "
        "VALUES ('ORBITS', ?, ?, '{}', ?, ?)",
        (child_id, parent_id, now, now),
    )


def _save_entity_row(
    conn: sqlite3.Connection,
    *,
    entity_id: str,
    key: str | None,
    label: str,
    props: dict,
    aliases: list[str],
    created_at: str,
    updated_at: str,
) -> dict:
    name = str(props.get("name") or key or entity_id)
    status = str(props.get("status") or "")
    rank = int(props.get("rank")) if isinstance(props.get("rank"), int) and not isinstance(props.get("rank"), bool) else int(schema.DEFAULT_RANKS.get(label, 2))
    summary = str(props.get("summary") or "")
    props["id"] = entity_id
    if key:
        props["key"] = key
    props["name"] = name
    props["rank"] = rank
    if status:
        props["status"] = status
    props["aliases"] = aliases
    props["created_at"] = created_at
    props["updated_at"] = updated_at

    conn.execute(
        "INSERT OR REPLACE INTO entities("
        "id, key, label, name, status, rank, summary, props_json, aliases_json, "
        "deleted_at, deleted_by, delete_reason, merged_into, created_at, updated_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, '', '', '', ?, ?)",
        (
            entity_id,
            key,
            label,
            name,
            status,
            rank,
            summary,
            json.dumps(props, ensure_ascii=False),
            json.dumps(aliases, ensure_ascii=False),
            created_at,
            updated_at,
        ),
    )
    db.sync_entity_fts(conn, entity_id)
    return {
        "id": entity_id,
        "key": key,
        "label": label,
        "name": name,
        "status": status,
        "rank": rank,
        "props": props,
    }


def _entity_response(entity: dict) -> dict:
    return {
        "id": entity["id"],
        "key": entity.get("key"),
        "label": entity["label"],
        "name": entity["name"],
        "status": entity.get("status", ""),
        "rank": entity.get("rank", 2),
        "props": entity.get("props") or {},
    }


def get_entity(ref: str) -> dict:
    with db.read_conn() as conn:
        ent = resolve.require_entity(conn, ref)
        parent = _orbits_parent(conn, ent["id"])
        if parent:
            ent["props"]["parent_id"] = parent["id"]
            ent["props"]["parent_name"] = parent["name"]
    return _entity_response(ent)


def upsert_entity(
    label: str,
    properties: dict,
    *,
    actor: str = "web",
    batch: str = "",
    key_hint: str | None = None,
    create_only: bool = False,
    host: str | None = None,
    parent: str | None = None,
) -> dict:
    if label not in schema.ENTITY_LABELS:
        raise GatewayError(f"不支持的实体类型：{label}", status=400, code="invalid_label")
    raw_props = dict(properties or {})
    aliases = _normalize_aliases(raw_props.pop("aliases", None))
    clean_props = schema.validate_entity(label, raw_props)

    parent_ref = (parent or host or "").strip()
    now = _now()

    with db.write_conn() as conn:
        if label == "Core":
            existing_core = _find_core(conn)
            if existing_core:
                if create_only:
                    raise GatewayError("全局只允许存在 1 个 0 级奇点（Core）", status=409, code="singleton_core")
                return update_entity(existing_core["id"], clean_props, actor=actor, aliases_add=aliases)
            key = key_hint or identity.key_for("Core", clean_props)
            entity_id = key
            clean_props["rank"] = 0
            clean_props.setdefault("status", "active")
            saved = _save_entity_row(
                conn,
                entity_id=entity_id,
                key=key,
                label="Core",
                props=clean_props,
                aliases=aliases,
                created_at=now,
                updated_at=now,
            )
            audit("entity.create", actor=actor, target=entity_id, details={"label": "Core", "batch": batch})
            return saved

        # 解析上级（ORBITS）
        parent_node: dict | None = None
        if parent_ref:
            parent_node = resolve.require_entity(conn, parent_ref)
        elif label == "Service":
            raise GatewayError("新建 Service 必须指定归属上级（parent / host）", status=400, code="parent_required")
        else:
            parent_node = _find_core(conn)

        host_name = parent_node["name"] if (label == "Service" and parent_node) else None
        key = (key_hint or "").strip() or identity.key_for(label, clean_props, host_name=host_name)

        # 检查是否已存在同 key
        existing = resolve.resolve_entity(conn, key) if key else None
        if existing:
            if create_only:
                raise GatewayError(f"实体已存在（key={key}）", status=409, code="already_exists")
            return update_entity(
                existing["id"],
                clean_props,
                actor=actor,
                aliases_add=aliases,
                parent=parent_node["id"] if parent_node else None,
            )

        rank = clean_props.get("rank")
        if not isinstance(rank, int) or isinstance(rank, bool):
            rank = int(schema.DEFAULT_RANKS.get(label, 2))
        clean_props["rank"] = rank
        if parent_node:
            _check_rank_with_parent(rank, parent_node)

        _check_aliases_available(conn, aliases)
        entity_id = identity.new_id(label)
        if not key:
            key = entity_id

        clean_props["created_by"] = actor
        saved = _save_entity_row(
            conn,
            entity_id=entity_id,
            key=key,
            label=label,
            props=clean_props,
            aliases=aliases,
            created_at=now,
            updated_at=now,
        )
        if parent_node:
            _set_orbits(conn, entity_id, parent_node["id"], now)
            saved["props"]["parent_id"] = parent_node["id"]
            saved["props"]["parent_name"] = parent_node["name"]

        audit("entity.create", actor=actor, target=entity_id, details={"label": label, "key": key, "batch": batch})
        return saved


def update_entity(
    ref: str,
    properties: dict | None = None,
    *,
    actor: str = "web",
    aliases_add: list[str] | None = None,
    aliases_remove: list[str] | None = None,
    parent: str | None = None,
    append_notes: str | None = None,
) -> dict:
    raw_props = dict(properties or {})
    if "aliases" in raw_props:
        raise GatewayError("别名更新请使用 aliases_add / aliases_remove", status=400, code="aliases_via_patch")

    now = _now()
    with db.write_conn() as conn:
        ent = resolve.require_entity(conn, ref)
        label = ent["label"]

        if append_notes and str(append_notes).strip():
            prev_notes = str(ent["props"].get("notes") or "").rstrip()
            addition = str(append_notes).strip()
            raw_props["notes"] = (prev_notes + "\n\n" + addition) if prev_notes else addition

        validated = schema.validate_properties(label, raw_props, require_name=False) if raw_props else {}
        if label == "Core" and "rank" in validated and validated["rank"] != 0:
            raise GatewayError("Core 的星级恒为 0，不可修改", status=400, code="invalid_rank")

        merged_props = dict(ent["props"])
        merged_props.update(validated)
        new_rank = int(merged_props.get("rank", ent["rank"]))

        # 处理上级改挂 + 星级校验
        target_parent = _orbits_parent(conn, ent["id"])
        if parent is not None and str(parent).strip():
            if label == "Core":
                raise GatewayError("Core 是全局根节点，不能设置上级", status=400, code="core_no_parent")
            new_parent = resolve.require_entity(conn, str(parent).strip())
            _check_orbits_cycle(conn, ent["id"], new_parent["id"])
            target_parent = new_parent

        if target_parent and label != "Core":
            _check_rank_with_parent(new_rank, target_parent)

        # 校验所有子节点不发生星级倒挂
        for child in _orbits_children(conn, ent["id"]):
            if new_rank > _node_rank(child):
                raise GatewayError(
                    f"星级倒挂：下级 {child['name']}（{_node_rank(child)}级）低于新星级（{new_rank}级）",
                    status=409,
                    code="rank_conflict",
                )

        # 处理别名增删
        aliases = list(ent["aliases"])
        add_list = _normalize_aliases(aliases_add)
        rem_set = {a.lower() for a in _normalize_removed_aliases(aliases_remove)}
        if rem_set:
            aliases = [a for a in aliases if a.lower() not in rem_set]
        if add_list:
            _check_aliases_available(conn, add_list, exclude_id=ent["id"])
            existing_low = {a.lower() for a in aliases}
            for a in add_list:
                if a.lower() not in existing_low:
                    aliases.append(a)
                    existing_low.add(a.lower())

        merged_props["updated_by"] = actor
        saved = _save_entity_row(
            conn,
            entity_id=ent["id"],
            key=ent.get("key"),
            label=label,
            props=merged_props,
            aliases=aliases,
            created_at=ent["created_at"] or now,
            updated_at=now,
        )
        if parent is not None and str(parent).strip() and target_parent:
            _set_orbits(conn, ent["id"], target_parent["id"], now)
        if target_parent:
            saved["props"]["parent_id"] = target_parent["id"]
            saved["props"]["parent_name"] = target_parent["name"]

        audit("entity.update", actor=actor, target=ent["id"], details={"fields": list(validated.keys()), "parent": parent})
        return saved


def create_relation(
    rel_type: str,
    from_ref: str,
    to_ref: str,
    evidence: dict | None = None,
    *,
    actor: str = "web",
    batch: str = "",
    cycle_ok: bool = False,
) -> dict:
    if rel_type not in REL_TYPES:
        raise GatewayError(f"不支持的关系类型：{rel_type}（允许：{', '.join(REL_TYPES)}）", status=400, code="invalid_relation")
    now = _now()
    with db.write_conn() as conn:
        src = resolve.require_entity(conn, from_ref)
        dst = resolve.require_entity(conn, to_ref)
        if src["id"] == dst["id"]:
            raise GatewayError("不能建立指向自身的关系", status=400, code="self_relation")

        if rel_type == "ORBITS":
            if src["label"] == "Core":
                raise GatewayError("Core 是根节点，不能建立 ORBITS 出边", status=400, code="core_no_parent")
            _check_orbits_cycle(conn, src["id"], dst["id"])
            _check_rank_with_parent(_node_rank(src), dst)
            _set_orbits(conn, src["id"], dst["id"], now)
        elif rel_type == "DEPENDS_ON":
            if not cycle_ok:
                _check_depends_cycle(conn, src["id"], dst["id"])
            props = {"agent": actor}
            if evidence:
                props["evidence"] = evidence
            conn.execute(
                "INSERT OR REPLACE INTO relations(type, from_id, to_id, props_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (rel_type, src["id"], dst["id"], json.dumps(props, ensure_ascii=False), now, now),
            )
        else:
            props = {"agent": actor}
            if evidence:
                props["evidence"] = evidence
            conn.execute(
                "INSERT OR REPLACE INTO relations(type, from_id, to_id, props_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (rel_type, src["id"], dst["id"], json.dumps(props, ensure_ascii=False), now, now),
            )

        audit("relation.create", actor=actor, target=src["id"], details={"type": rel_type, "to": dst["id"], "batch": batch})
        return {"created": True, "type": rel_type, "from": src["id"], "to": dst["id"]}


def delete_relation(rel_type: str, from_ref: str, to_ref: str, *, actor: str = "web") -> None:
    if rel_type not in REL_TYPES:
        raise GatewayError(f"不支持的关系类型：{rel_type}", status=400)
    with db.write_conn() as conn:
        src = resolve.require_entity(conn, from_ref)
        dst = resolve.require_entity(conn, to_ref)
        cur = conn.execute(
            "DELETE FROM relations WHERE type = ? AND from_id = ? AND to_id = ?",
            (rel_type, src["id"], dst["id"]),
        )
        if cur.rowcount == 0:
            raise GatewayError("关系不存在", status=404, code="not_found")
        audit("relation.delete", actor=actor, target=src["id"], details={"type": rel_type, "to": dst["id"]})


def archive_entity(ref: str, *, actor: str = "web", reason: str = "", merged_into: str = "") -> dict:
    now = _now()
    with db.write_conn() as conn:
        ent = resolve.require_entity(conn, ref)
        if ent["label"] == "Core":
            raise GatewayError("0 级奇点（Core）不可删除或移入回收站", status=400, code="core_protected")
        conn.execute(
            "UPDATE entities SET deleted_at = ?, deleted_by = ?, delete_reason = ?, merged_into = ?, updated_at = ? "
            "WHERE id = ?",
            (now, actor, reason or "", merged_into or "", now, ent["id"]),
        )
        db.sync_entity_fts(conn, ent["id"])
        audit("entity.archive", actor=actor, target=ent["id"], details={"reason": reason, "merged_into": merged_into})
        return {"archived": True, "id": ent["id"], "deleted_at": now}


def restore_entity(ref: str, *, actor: str = "web", reason: str = "") -> dict:
    now = _now()
    with db.write_conn() as conn:
        ent = resolve.require_entity(conn, ref, include_archived=True)
        if ent["deleted_at"] is None:
            raise GatewayError("实体已在活跃状态，无需恢复", status=409, code="already_active")
        conn.execute(
            "UPDATE entities SET deleted_at = NULL, deleted_by = '', delete_reason = '', merged_into = '', updated_at = ? "
            "WHERE id = ?",
            (now, ent["id"]),
        )
        # 若没有 ORBITS 上级，兜底挂到 Core
        if ent["label"] != "Core" and not _orbits_parent(conn, ent["id"]):
            core = _find_core(conn)
            if core:
                _set_orbits(conn, ent["id"], core["id"], now)
        db.sync_entity_fts(conn, ent["id"])
        audit("entity.restore", actor=actor, target=ent["id"], details={"reason": reason})
        restored = resolve.require_entity(conn, ent["id"])
        return _entity_response(restored)


def archive_business(ref: str, *, cascade: bool = False, reason: str = "", actor: str = "web") -> dict:
    now = _now()
    with db.write_conn() as conn:
        ent = resolve.require_entity(conn, ref)
        if ent["label"] == "Core":
            raise GatewayError("Core 不可业务归档", status=400)
        props = dict(ent["props"])
        props["status"] = "archived"
        if reason:
            props["archive_reason"] = reason
        _save_entity_row(
            conn,
            entity_id=ent["id"],
            key=ent.get("key"),
            label=ent["label"],
            props=props,
            aliases=ent["aliases"],
            created_at=ent["created_at"] or now,
            updated_at=now,
        )
        cascaded = {"issues": 0, "services": 0}
        if cascade and ent["label"] == "Project":
            for child in _orbits_children(conn, ent["id"]):
                if child["label"] in ("Issue", "Service") and child["status"] != "archived":
                    cp = dict(child["props"])
                    cp["status"] = "archived"
                    _save_entity_row(
                        conn,
                        entity_id=child["id"],
                        key=child.get("key"),
                        label=child["label"],
                        props=cp,
                        aliases=child["aliases"],
                        created_at=child["created_at"] or now,
                        updated_at=now,
                    )
                    if child["label"] == "Issue":
                        cascaded["issues"] += 1
                    else:
                        cascaded["services"] += 1
        audit("entity.archive_business", actor=actor, target=ent["id"], details={"cascade": cascade, "cascaded": cascaded})
        return {
            "id": ent["id"],
            "label": ent["label"],
            "status": "archived",
            "cascade": cascade,
            "cascaded": cascaded,
        }


def list_archived(*, label: str = "", limit: int = 200, offset: int = 0) -> dict:
    with db.read_conn() as conn:
        where = "WHERE deleted_at IS NOT NULL AND coalesce(merged_into, '') = ''"
        params: list = []
        if label:
            where += " AND label = ?"
            params.append(label)
        total = int(conn.execute(f"SELECT count(*) AS c FROM entities {where}", params).fetchone()["c"])
        rows = conn.execute(
            f"SELECT * FROM entities {where} ORDER BY deleted_at DESC, id LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = [
            {
                "id": r["id"],
                "key": r["key"],
                "label": r["label"],
                "name": r["name"],
                "summary": r["summary"] or "",
                "status": r["status"] or "",
                "deleted_at": r["deleted_at"],
                "deleted_by": r["deleted_by"] or "",
                "reason": r["delete_reason"] or "",
            }
            for r in rows
        ]
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


def purge_trash(
    *,
    ids: list[str] | None = None,
    label: str = "",
    confirm: bool = False,
    purge_all: bool = False,
    actor: str = "web",
) -> dict:
    if not confirm and not ids and not purge_all:
        raise GatewayError("清空回收站需要 confirm=true", status=400)
    with db.write_conn() as conn:
        if ids:
            target_ids = [str(x).strip() for x in ids if str(x).strip()]
        else:
            sql = "SELECT id FROM entities WHERE deleted_at IS NOT NULL AND coalesce(merged_into, '') = ''"
            params: list = []
            if label:
                sql += " AND label = ?"
                params.append(label)
            target_ids = [r["id"] for r in conn.execute(sql, params).fetchall()]
        removed: list[str] = []
        for tid in target_ids:
            row = conn.execute("SELECT id FROM entities WHERE id = ? AND deleted_at IS NOT NULL", (tid,)).fetchone()
            if not row:
                continue
            conn.execute("DELETE FROM relations WHERE from_id = ? OR to_id = ?", (tid, tid))
            conn.execute("DELETE FROM entity_assets WHERE entity_id = ?", (tid,))
            conn.execute("DELETE FROM entities_fts WHERE entity_id = ?", (tid,))
            conn.execute("DELETE FROM entities WHERE id = ?", (tid,))
            removed.append(tid)
        audit("trash.purge", actor=actor, details={"count": len(removed), "label": label})
        return {"purged": len(removed), "ids": removed}


purge_archived = purge_trash


def merge_entities(
    survivor_ref: str,
    victim_ref: str,
    *,
    canonical_key: str = "",
    canonical_name: str = "",
    actor: str = "web",
) -> dict:
    now = _now()
    with db.write_conn() as conn:
        surv = resolve.require_entity(conn, survivor_ref)
        vict = resolve.require_entity(conn, victim_ref)
        if surv["id"] == vict["id"]:
            raise GatewayError("不能将实体合并到自身", status=400)
        if vict["label"] == "Core":
            raise GatewayError("Core 不可作为被合并方", status=400)

        # 合并关系到 survivor
        out_rels = conn.execute("SELECT type, to_id, props_json FROM relations WHERE from_id = ?", (vict["id"],)).fetchall()
        for r in out_rels:
            if r["to_id"] == surv["id"] or r["type"] == "ORBITS":
                continue
            conn.execute(
                "INSERT OR IGNORE INTO relations(type, from_id, to_id, props_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (r["type"], surv["id"], r["to_id"], r["props_json"], now, now),
            )
        in_rels = conn.execute("SELECT type, from_id, props_json FROM relations WHERE to_id = ?", (vict["id"],)).fetchall()
        for r in in_rels:
            if r["from_id"] == surv["id"]:
                continue
            if r["type"] == "ORBITS":
                conn.execute("DELETE FROM relations WHERE type = 'ORBITS' AND from_id = ?", (r["from_id"],))
            conn.execute(
                "INSERT OR IGNORE INTO relations(type, from_id, to_id, props_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (r["type"], r["from_id"], surv["id"], r["props_json"], now, now),
            )

        # 合并别名与备注
        aliases = list(surv["aliases"])
        existing_low = {a.lower() for a in aliases}
        for cand in [vict["name"], vict.get("key"), *vict["aliases"]]:
            if cand and str(cand).strip().lower() not in existing_low and str(cand) != surv["name"]:
                aliases.append(str(cand).strip())
                existing_low.add(str(cand).strip().lower())

        props = dict(surv["props"])
        if canonical_name.strip():
            props["name"] = canonical_name.strip()
        if vict["props"].get("notes"):
            prev = str(props.get("notes") or "").rstrip()
            v_notes = str(vict["props"]["notes"]).strip()
            props["notes"] = (prev + f"\n\n---\n*(合并自 {vict['name']})*\n" + v_notes) if prev else v_notes

        new_key = canonical_key.strip() or surv.get("key")
        if new_key and new_key != surv.get("key"):
            conflict = conn.execute(
                "SELECT id FROM entities WHERE key = ? AND id != ? AND id != ?",
                (new_key, surv["id"], vict["id"]),
            ).fetchone()
            if conflict:
                raise GatewayError(f"canonical_key 冲突：{new_key}", status=409, code="canonical_key_conflict")

        # 软删 victim 并释放其 key
        conn.execute(
            "UPDATE entities SET key = NULL, deleted_at = ?, deleted_by = ?, delete_reason = 'merged', merged_into = ?, updated_at = ? "
            "WHERE id = ?",
            (now, actor, surv["id"], now, vict["id"]),
        )
        db.sync_entity_fts(conn, vict["id"])

        saved = _save_entity_row(
            conn,
            entity_id=surv["id"],
            key=new_key,
            label=surv["label"],
            props=props,
            aliases=aliases,
            created_at=surv["created_at"] or now,
            updated_at=now,
        )
        audit("entity.merge", actor=actor, target=surv["id"], details={"victim": vict["id"]})
        return {"survivor": saved, "victim_id": vict["id"], "merged": True}


def similar_entities(label: str, text: str = "", *, limit: int = 10) -> dict:
    q = (text or "").strip().lower()
    if not q:
        return {"items": []}
    with db.read_conn() as conn:
        rows = conn.execute(
            "SELECT id, key, label, name, status, summary FROM entities "
            "WHERE label = ? AND deleted_at IS NULL",
            (label,),
        ).fetchall()
    scored = []
    for r in rows:
        name = str(r["name"] or "")
        ratio = difflib.SequenceMatcher(None, q, name.lower()).ratio()
        if q in name.lower():
            ratio = max(ratio, 0.85)
        if ratio >= 0.42:
            scored.append((
                ratio,
                {
                    "id": r["id"],
                    "key": r["key"],
                    "label": r["label"],
                    "name": name,
                    "sub": r["status"] or "",
                    "score": round(ratio, 3),
                },
            ))
    scored.sort(key=lambda x: -x[0])
    return {"items": [item for _, item in scored[:limit]]}


def import_batch(items: list[dict], *, actor: str = "import", batch: str = "") -> dict:
    created = 0
    errors = []
    for idx, item in enumerate(items or []):
        try:
            upsert_entity(
                item["label"],
                item.get("properties") or {},
                actor=actor,
                batch=batch,
                key_hint=item.get("key"),
                parent=item.get("parent") or item.get("host"),
            )
            created += 1
        except Exception as exc:  # noqa: BLE001
            errors.append({"index": idx, "error": str(exc)})
    return {"processed": created, "errors": errors}


# ---- 文档与正文 ------------------------------------------------------------

def create_document(
    path: str,
    *,
    title: str = "",
    managed_by: str = "web",
    create_only: bool = False,
    actor: str = "web",
    batch: str = "",
    **_extra,
) -> dict:
    clean_path = (path or "").strip()
    if not clean_path:
        raise GatewayError("文档 path 不能为空", status=400)
    now = _now()
    doc_id = identity.new_id("Document")
    key = "doc:" + clean_path
    with db.write_conn() as conn:
        existing = resolve.resolve_document(conn, clean_path)
        if existing:
            return dict(existing)
        props = {"path": clean_path, "title": title or clean_path, "managed_by": managed_by}
        conn.execute(
            "INSERT INTO documents(id, key, path, title, managed_by, props_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (doc_id, key, clean_path, title or clean_path, managed_by, json.dumps(props, ensure_ascii=False), now, now),
        )
        audit("document.create", actor=actor, target=doc_id, details={"path": clean_path, "batch": batch})
    return {"id": doc_id, "key": key, "path": clean_path, "title": title or clean_path, "managed_by": managed_by}


def archive_document(ref: str, *, actor: str = "web", reason: str = "") -> dict:
    now = _now()
    with db.write_conn() as conn:
        doc = resolve.resolve_document(conn, ref)
        if not doc:
            raise GatewayError(f"文档不存在：{ref}", status=404)
        conn.execute("UPDATE documents SET archived_at = ?, updated_at = ? WHERE id = ?", (now, now, doc["id"]))
        audit("document.archive", actor=actor, target=doc["id"], details={"reason": reason})
        return {"id": doc["id"], "archived_at": now}


def restore_document(ref: str, *, actor: str = "web", reason: str = "") -> dict:
    now = _now()
    with db.write_conn() as conn:
        doc = resolve.resolve_document(conn, ref)
        if not doc:
            raise GatewayError(f"文档不存在：{ref}", status=404)
        conn.execute("UPDATE documents SET archived_at = NULL, updated_at = ? WHERE id = ?", (now, doc["id"]))
        audit("document.restore", actor=actor, target=doc["id"], details={"reason": reason})
        return {"id": doc["id"], "restored": True}


def convert_document(ref: str, managed_by: str = "web", *, actor: str = "web", **_extra) -> dict:
    now = _now()
    with db.write_conn() as conn:
        doc = resolve.resolve_document(conn, ref)
        if not doc:
            raise GatewayError(f"文档不存在：{ref}", status=404)
        props = json.loads(doc["props_json"] or "{}")
        props["managed_by"] = managed_by
        conn.execute(
            "UPDATE documents SET managed_by = ?, props_json = ?, updated_at = ? WHERE id = ?",
            (managed_by, json.dumps(props, ensure_ascii=False), now, doc["id"]),
        )
        audit("document.convert", actor=actor, target=doc["id"], details={"managed_by": managed_by})
        return {"id": doc["id"], "managed_by": managed_by}


def purge_document(ref: str, *, actor: str = "web") -> dict:
    with db.write_conn() as conn:
        doc = resolve.resolve_document(conn, ref)
        if not doc:
            raise GatewayError(f"文档不存在：{ref}", status=404)
        secs = conn.execute("SELECT id FROM sections WHERE doc_id = ? OR path = ?", (doc["id"], doc["path"])).fetchall()
        for s in secs:
            conn.execute("DELETE FROM sections_fts WHERE section_id = ?", (s["id"],))
        conn.execute("DELETE FROM sections WHERE doc_id = ? OR path = ?", (doc["id"], doc["path"]))
        conn.execute("DELETE FROM documents WHERE id = ?", (doc["id"],))
        audit("document.purge", actor=actor, target=doc["id"])
        return {"purged": True, "id": doc["id"]}


def create_entity_section(ref: str, heading: str = "", text: str = "", *, actor: str = "web", batch: str = "", **_extra) -> dict:
    return create_section(entity_ref=ref, heading=heading, text=text, actor=actor, batch=batch)


def create_section(
    path: str = "",
    heading: str = "",
    text: str = "",
    *,
    title: str = "",
    order: int = 0,
    anchor: str = "",
    heading_path: str = "",
    entity_ref: str | None = None,
    actor: str = "web",
    batch: str = "",
    sync: bool = False,
    **_extra,
) -> dict:
    now = _now()
    sec_id = identity.new_id("Section")
    with db.write_conn() as conn:
        doc_path = (path or "").strip()
        if entity_ref and not doc_path:
            ent = resolve.require_entity(conn, entity_ref)
            doc_path = f"web/{ent['label'].lower()}/{ent['id']}.md"
        if not doc_path:
            doc_path = f"web/{sec_id}.md"
        doc = resolve.resolve_document(conn, doc_path)
        if not doc:
            doc_id = identity.new_id("Document")
            conn.execute(
                "INSERT INTO documents(id, key, path, title, managed_by, props_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'web', '{}', ?, ?)",
                (doc_id, "doc:" + doc_path, doc_path, heading or doc_path, now, now),
            )
        else:
            doc_id = doc["id"]
        if not order:
            row = conn.execute("SELECT coalesce(max(order_num), 0) AS m FROM sections WHERE doc_id = ?", (doc_id,)).fetchone()
            order = int(row["m"] or 0) + 1
        key = f"sec:{doc_path}#{order}"
        shash = texthash.text_hash(text or "")
        conn.execute(
            "INSERT INTO sections(id, key, doc_id, path, heading, heading_path, text, order_num, rev, source_hash, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (sec_id, key, doc_id, doc_path, heading or "", heading or "", text or "", order, shash, now, now),
        )
        db.sync_section_fts(conn, sec_id)
        audit("section.create", actor=actor, target=sec_id, details={"path": doc_path, "batch": batch})
        return {"section_id": sec_id, "id": sec_id, "key": key, "path": doc_path, "rev": 1, "source_hash": shash}


def update_section(
    ref: str,
    text: str = "",
    *,
    heading: str | None = None,
    heading_path: str | None = None,
    order: int | None = None,
    anchor: str | None = None,
    aliases: list[str] | None = None,
    rev: int | None = None,
    expected_rev: int | None = None,
    expected_hash: str | None = None,
    actor: str = "web",
    sync: bool = False,
    file_write: bool = False,
    allow_file_managed: bool = False,
    **_extra,
) -> dict:
    if expected_rev is None and rev is not None:
        expected_rev = rev
    now = _now()
    with db.write_conn() as conn:
        sec = resolve.resolve_section(conn, ref)
        if not sec:
            raise GatewayError(f"章节不存在：{ref}", status=404)
        cur_rev = int(sec["rev"] or 1)
        if expected_rev is not None and int(expected_rev) != cur_rev:
            raise GatewayError(f"版本冲突（期望 rev={expected_rev}，实际 {cur_rev}）", status=409, code="rev_conflict")
        if expected_hash and sec["source_hash"] and expected_hash != sec["source_hash"]:
            raise GatewayError("内容哈希冲突，请刷新后重试", status=409, code="sync_conflict")
        revisions.save(sec["id"], sec["text"] or "", actor=actor)
        new_rev = cur_rev + 1
        new_hash = texthash.text_hash(text or "")
        new_heading = sec["heading"] if heading is None else heading
        conn.execute(
            "UPDATE sections SET heading = ?, text = ?, rev = ?, source_hash = ?, updated_at = ? WHERE id = ?",
            (new_heading, text or "", new_rev, new_hash, now, sec["id"]),
        )
        db.sync_section_fts(conn, sec["id"])
        audit("section.update", actor=actor, target=sec["id"], details={"rev": new_rev})
        return {"id": sec["id"], "rev": new_rev, "source_hash": new_hash, "updated_at": now}


def archive_section(ref: str, *, actor: str = "web", reason: str = "") -> dict:
    now = _now()
    with db.write_conn() as conn:
        sec = resolve.resolve_section(conn, ref)
        if not sec:
            raise GatewayError(f"章节不存在：{ref}", status=404)
        conn.execute("UPDATE sections SET archived_at = ?, updated_at = ? WHERE id = ?", (now, now, sec["id"]))
        db.sync_section_fts(conn, sec["id"])
        audit("section.archive", actor=actor, target=sec["id"], details={"reason": reason})
        return {"id": sec["id"], "archived_at": now}


def restore_section(ref: str, *, actor: str = "web", reason: str = "") -> dict:
    now = _now()
    with db.write_conn() as conn:
        sec = resolve.resolve_section(conn, ref, include_archived=True)
        if not sec:
            raise GatewayError(f"章节不存在：{ref}", status=404)
        conn.execute("UPDATE sections SET archived_at = NULL, updated_at = ? WHERE id = ?", (now, sec["id"]))
        db.sync_section_fts(conn, sec["id"])
        audit("section.restore", actor=actor, target=sec["id"], details={"reason": reason})
        return {"id": sec["id"], "restored": True}


def purge_section(ref: str, *, actor: str = "web") -> dict:
    with db.write_conn() as conn:
        sec = resolve.resolve_section(conn, ref, include_archived=True)
        if not sec:
            raise GatewayError(f"章节不存在：{ref}", status=404)
        conn.execute("DELETE FROM sections_fts WHERE section_id = ?", (sec["id"],))
        conn.execute("DELETE FROM sections WHERE id = ?", (sec["id"],))
        audit("section.purge", actor=actor, target=sec["id"])
        return {"purged": True, "id": sec["id"]}


# ---- 附件与证据（兼容接口） -----------------------------------------------

def add_asset(
    entity_ref: str,
    path: str,
    title: str = "",
    mime: str = "",
    size: int = 0,
    sha256: str = "",
    original_name: str = "",
    *,
    actor: str = "web",
    **_extra,
) -> dict:
    now = _now()
    asset_id = identity.new_id("Asset")
    with db.write_conn() as conn:
        ent = resolve.require_entity(conn, entity_ref)
        existing = conn.execute("SELECT id FROM assets WHERE path = ?", (path,)).fetchone()
        if existing:
            asset_id = existing["id"]
        else:
            props = {"path": path, "title": title, "mime": mime, "size": size, "sha256": sha256}
            conn.execute(
                "INSERT INTO assets(id, path, props_json, created_at) VALUES (?, ?, ?, ?)",
                (asset_id, path, json.dumps(props, ensure_ascii=False), now),
            )
        conn.execute("INSERT OR IGNORE INTO entity_assets(entity_id, asset_id) VALUES (?, ?)", (ent["id"], asset_id))
        audit("asset.add", actor=actor, target=ent["id"], details={"path": path})
        return {"id": asset_id, "path": path, "title": title}


def list_assets(entity_ref: str) -> dict:
    with db.read_conn() as conn:
        ent = resolve.require_entity(conn, entity_ref)
        rows = conn.execute(
            "SELECT a.* FROM entity_assets ea JOIN assets a ON a.id = ea.asset_id WHERE ea.entity_id = ?",
            (ent["id"],),
        ).fetchall()
        items = []
        for r in rows:
            p = json.loads(r["props_json"] or "{}")
            items.append({"id": r["id"], "path": r["path"], **p, "created_at": r["created_at"]})
        return {"items": items}


def remove_asset(asset_ref: str, entity_ref: str, *, actor: str = "web") -> None:
    with db.write_conn() as conn:
        ent = resolve.require_entity(conn, entity_ref)
        row = conn.execute("SELECT id FROM assets WHERE id = ? OR path = ?", (asset_ref, asset_ref)).fetchone()
        if not row:
            raise GatewayError("附件不存在", status=404)
        conn.execute("DELETE FROM entity_assets WHERE entity_id = ? AND asset_id = ?", (ent["id"], row["id"]))
        audit("asset.remove", actor=actor, target=ent["id"], details={"asset": row["id"]})


def add_evidence(entity_ref: str, section_ref: str, evidence: dict | None = None, *, actor: str = "web", **_extra) -> dict:
    return {"ok": True, "entity_ref": entity_ref, "section_ref": section_ref}
