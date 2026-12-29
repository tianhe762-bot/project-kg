"""GET /api/v2/search —— 全局搜索与 facets 聚合（SQLite FTS5 + LIKE 兜底）。"""
from __future__ import annotations

import json
import re

from .. import db
from . import read, registry as schema, resolve
from .errors import GatewayError

_FTS_STRIP_RE = re.compile(r'["\'*^:(){}\[\]\\/+-]')


def _snippet(text: str | None, keyword: str, radius: int = 45) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if not keyword:
        return raw[: radius * 2]
    idx = raw.lower().find(keyword.lower())
    if idx < 0:
        return raw[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(raw), idx + len(keyword) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(raw) else ""
    return prefix + raw[start:end] + suffix


def _fts_query(q: str) -> str:
    cleaned = _FTS_STRIP_RE.sub(" ", q).strip()
    parts = [p for p in cleaned.split() if p]
    if not parts:
        return ""
    return " AND ".join(f'"{p}"*' for p in parts[:6])


def _parse_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [x.strip() for x in str(raw).split(",") if x.strip()]


def search_global(
    q: str = "",
    *,
    limit: int = 20,
    offset: int = 0,
    types: str | None = None,
    status: str | None = None,
    status_group: str | None = None,
    include_archived: bool = False,
    **_extra,
) -> dict:
    keyword = (q or "").strip()
    limit = max(1, min(200, int(limit or 20)))
    offset = max(0, int(offset or 0))
    req_types = [t for t in _parse_csv(types) if t in schema.ENTITY_LABELS]
    req_statuses = set(_parse_csv(status))
    if status_group and not req_statuses:
        for lbl in (req_types or list(schema.ENTITY_LABELS)):
            req_statuses.update(read._status_group_values(lbl, status_group))

    with db.read_conn() as conn:
        # 1. 先用 FTS5 拿高相关候选 ID
        fts_scores: dict[str, float] = {}
        if keyword:
            fq = _fts_query(keyword)
            if fq:
                try:
                    rows = conn.execute(
                        "SELECT entity_id, bm25(entities_fts) AS rank_score "
                        "FROM entities_fts WHERE entities_fts MATCH ? ORDER BY rank_score LIMIT 200",
                        (fq,),
                    ).fetchall()
                    for idx, r in enumerate(rows):
                        fts_scores[r["entity_id"]] = round(10.0 / (1.0 + idx * 0.1), 4)
                except Exception:
                    pass

        # 2. 全表过滤 + LIKE 兜底（几百~几万节点下耗时 <2ms，且保证中文任意子串 100% 命中）
        all_rows = conn.execute("SELECT * FROM entities WHERE deleted_at IS NULL").fetchall()
        matched_ents: list[tuple[float, dict]] = []
        low = keyword.lower()

        for r in all_rows:
            ent = resolve._row_to_entity(r)
            if not include_archived and ent["status"] == "archived":
                continue
            if req_types and ent["label"] not in req_types:
                continue
            if req_statuses and ent["status"] not in req_statuses:
                continue

            if not keyword:
                score = 1.0
                match_field = "all"
            else:
                name_l = ent["name"].lower()
                key_l = str(ent.get("key") or "").lower()
                sum_l = str(ent.get("summary") or "").lower()
                notes_l = str(ent["props"].get("notes") or "").lower()
                aliases_l = " ".join(str(a).lower() for a in ent["aliases"])
                score = fts_scores.get(ent["id"], 0.0)
                match_field = "fts"
                if name_l == low or key_l == low:
                    score += 100.0
                    match_field = "exact"
                elif low in name_l:
                    score += 50.0
                    match_field = "name"
                elif low in aliases_l or low in key_l:
                    score += 30.0
                    match_field = "alias"
                elif low in sum_l:
                    score += 15.0
                    match_field = "summary"
                elif low in notes_l:
                    score += 8.0
                    match_field = "notes"
                if score <= 0:
                    continue

            ent["_score"] = round(score, 3)
            ent["_match"] = match_field
            matched_ents.append((score, ent))

        matched_ents.sort(key=lambda x: (-x[0], x[1]["rank"], x[1]["name"]))
        total_nodes = len(matched_ents)
        facets_type: dict[str, int] = {}
        facets_status: dict[str, int] = {}
        for _, e in matched_ents:
            facets_type[e["label"]] = facets_type.get(e["label"], 0) + 1
            if e["status"]:
                facets_status[e["status"]] = facets_status.get(e["status"], 0) + 1

        page_ents = matched_ents[offset : offset + limit]
        nodes = []
        for score, e in page_ents:
            sname = read._derive_server_name(conn, e["id"], e["props"]) if e["label"] == "Service" else ""
            item = read._node_payload(e, server_name=sname)
            item["score"] = score
            item["match"] = e["_match"]
            item["snippet"] = _snippet(e.get("summary") or e["props"].get("notes"), keyword)
            nodes.append(item)

        # 3. 章节正文搜索
        sections = []
        total_sections = 0
        if keyword:
            like = f"%{low}%"
            sec_rows = conn.execute(
                "SELECT id, key, path, heading, heading_path, text, order_num, updated_at "
                "FROM sections WHERE archived_at IS NULL AND (lower(heading) LIKE ? OR lower(text) LIKE ?) "
                "ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (like, like, limit, offset),
            ).fetchall()
            total_sections = int(
                conn.execute(
                    "SELECT count(*) AS c FROM sections WHERE archived_at IS NULL AND (lower(heading) LIKE ? OR lower(text) LIKE ?)",
                    (like, like),
                ).fetchone()["c"]
            )
            for s in sec_rows:
                sections.append({
                    "id": s["id"],
                    "key": s["key"],
                    "path": s["path"],
                    "heading": s["heading"],
                    "heading_path": s["heading_path"],
                    "snippet": _snippet(s["text"], keyword),
                    "order": s["order_num"],
                    "updated_at": s["updated_at"],
                })

    return {
        "q": keyword,
        "nodes": nodes,
        "sections": sections,
        "total_nodes": total_nodes,
        "total_sections": total_sections,
        "total": total_nodes + total_sections,
        "limit": limit,
        "offset": offset,
        "facets": {
            "type": [{"value": k, "count": v} for k, v in sorted(facets_type.items(), key=lambda x: -x[1])],
            "status": [{"value": k, "count": v} for k, v in sorted(facets_status.items(), key=lambda x: -x[1])],
        },
    }
