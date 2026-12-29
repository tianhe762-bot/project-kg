"""v3.0 全局检索（/api/v2/search）：实体双索引 RRF + Section 全文（cjk）。

设计（docs/11 3.6）：
- 实体：entity_fulltext（权重 2，名称类字段）+ entity_text_fulltext（权重 1，长字段），
  按 RRF 融合：score = 2/(60+rank1) + 1/(60+rank2)（rank 从 1 起；未命中该索引项计 0）；
- Section：section_fulltext（cjk）按 score 排序；
- 索引缺失 / 非法 Lucene 语法 / 查询异常：逐级回退（双索引 → 单 entity_fulltext → CONTAINS），
  保证不返回 5xx（旧行为兼容）；
- 返回结构向后兼容 {nodes, sections, limit, has_more, totals{nodes,sections}}，
  v3 追加 offset/types 回显与 rrf/score/match 字段。
"""
from __future__ import annotations

from . import read, registry as schema
from .service import GatewayError

# 索引名固定（不可参数化）；迁移 0007 创建 entity_text_fulltext / 重建 section_fulltext(cjk)
ENTITY_INDEX = "entity_fulltext"
ENTITY_TEXT_INDEX = "entity_text_fulltext"
SECTION_INDEX = "section_fulltext"

ENTITY_WEIGHT = 2.0
TEXT_WEIGHT = 1.0
RRF_K = 60

SEARCH_ENTITY_LIMIT = 3


def _parse_types(types) -> list[str]:
    """types 参数：None/"" → []（不过滤）；逗号分隔的实体 label，非法值 400。"""
    if not types:
        return []
    selected: list[str] = []
    raw = types.split(",") if isinstance(types, str) else list(types)
    for part in raw:
        label = str(part).strip()
        if not label:
            continue
        try:
            schema.validate_label(label)
        except schema.SchemaError as exc:
            raise GatewayError(str(exc), status=400) from exc
        if label not in selected:
            selected.append(label)
    return selected


def _type_predicate() -> str:
    return "($types = [] OR ANY(l IN labels(n) WHERE l IN $types))"


def _entity_candidates(sess, keyword: str, types: list[str],
                       fetch: int | None = None) -> dict[str, float]:
    """双索引候选（id -> RRF 分）。异常时逐级降级到单索引。"""
    lucene = read._escape_lucene(keyword)
    if not lucene:
        return {}
    limit_clause = " LIMIT $fetch" if fetch is not None else ""
    fetch_params = {"fetch": fetch} if fetch is not None else {}
    rrf: dict[str, float] = {}
    try:
        for index, weight, rank_key in (
            (ENTITY_INDEX, ENTITY_WEIGHT, 1),
            (ENTITY_TEXT_INDEX, TEXT_WEIGHT, 2),
        ):
            rows = sess.run(
                "CALL db.index.fulltext.queryNodes('" + index + "', $q) YIELD node AS n, score "
                "WHERE n:Entity AND n.deleted_at IS NULL AND " + _type_predicate() + " "
                "RETURN n.id AS id, score ORDER BY score DESC" + limit_clause,
                q=lucene, types=types, **fetch_params,
            )
            for rank, row in enumerate(rows, start=1):
                node_id = str(row["id"] or "")
                if node_id:
                    rrf[node_id] = rrf.get(node_id, 0.0) + weight / (RRF_K + rank)
        return rrf
    except Exception:  # noqa: BLE001 - entity_text_fulltext 缺失（迁移前）→ 单索引
        pass
    try:
        rows = sess.run(
            "CALL db.index.fulltext.queryNodes('" + ENTITY_INDEX + "', $q) YIELD node AS n, score "
            "WHERE n:Entity AND n.deleted_at IS NULL AND " + _type_predicate() + " "
            "RETURN n.id AS id, score ORDER BY score DESC" + limit_clause,
            q=lucene, types=types, **fetch_params,
        )
        for rank, row in enumerate(rows, start=1):
            node_id = str(row["id"] or "")
            if node_id:
                rrf[node_id] = rrf.get(node_id, 0.0) + ENTITY_WEIGHT / (RRF_K + rank)
        return rrf
    except Exception:  # noqa: BLE001 - 全索引不可用 → 调用方走 CONTAINS
        return {}


def _entity_total(sess, keyword: str, types: list[str]) -> int | None:
    lucene = read._escape_lucene(keyword)
    if not lucene:
        return 0
    query = (
        "CALL { "
        "  CALL db.index.fulltext.queryNodes('" + ENTITY_INDEX + "', $q) YIELD node AS n "
        "  WHERE n:Entity AND n.deleted_at IS NULL AND " + _type_predicate() + " RETURN n.id AS id "
        "  UNION "
        "  CALL db.index.fulltext.queryNodes('" + ENTITY_TEXT_INDEX + "', $q) YIELD node AS n "
        "  WHERE n:Entity AND n.deleted_at IS NULL AND " + _type_predicate() + " RETURN n.id AS id "
        "} RETURN count(*) AS total"
    )
    try:
        return int(sess.run(query, q=lucene, types=types).single()["total"])
    except Exception:  # noqa: BLE001 - 降级：单索引 count，再不行 None（调用方 CONTAINS）
        try:
            row = sess.run(
                "CALL db.index.fulltext.queryNodes('" + ENTITY_INDEX + "', $q) YIELD node AS n "
                "WHERE n:Entity AND n.deleted_at IS NULL AND " + _type_predicate() +
                " RETURN count(n) AS total",
                q=lucene, types=types,
            ).single()
            return int(row["total"])
        except Exception:  # noqa: BLE001
            return None


def _entities_contains(sess, keyword: str, types: list[str], limit: int, offset: int) -> tuple[list[dict], int]:
    """CONTAINS 回退（旧行为，索引缺失时保证可用）。"""
    type_pred = "($types = [] OR head([l IN labels(n) WHERE l IN " + read._ENTITY_LITERAL + "]) IN $types)"
    rows = sess.run(
        "MATCH (n) WHERE " + read._alive() + " AND " + read._ENTITY_CONTAINS + " "
        "AND " + type_pred + " "
        "RETURN " + read._node_map() + " AS node, n.aliases AS aliases, n.summary AS summary "
        "ORDER BY CASE WHEN toLower(coalesce(n.name,n.key,n.id)) CONTAINS $q THEN 0 ELSE 1 END, "
        "coalesce(n.name,n.id) SKIP $offset LIMIT $limit",
        q=keyword, types=types, limit=limit, offset=offset,
    )
    items = []
    for row in rows:
        node = read._node_payload(row["node"])
        node["summary"] = row["summary"] or ""
        node["match"] = read._search_match(row["node"], row["aliases"], row["summary"], keyword, 0.0)
        node["rrf"] = 0.0
        items.append(node)
    total_row = sess.run(
        "MATCH (n) WHERE " + read._alive() + " AND " + read._ENTITY_CONTAINS + " "
        "AND " + type_pred + " RETURN count(*) AS total",
        q=keyword, types=types,
    ).single()
    return items, int(total_row["total"])


def _entities_contains_ids(sess, keyword: str, types: list[str]) -> list[str]:
    """CONTAINS 回退的全量候选 id（不设 500 上限；排序与分面后续在内存中完成）。"""
    type_pred = "($types = [] OR head([l IN labels(n) WHERE l IN " + read._ENTITY_LITERAL + "]) IN $types)"
    rows = sess.run(
        "MATCH (n) WHERE " + read._alive() + " AND " + read._ENTITY_CONTAINS + " "
        "AND " + type_pred + " "
        "RETURN n.id AS id "
        "ORDER BY CASE WHEN toLower(coalesce(n.name,n.key,n.id)) CONTAINS $q THEN 0 ELSE 1 END, "
        "coalesce(n.name,n.id)",
        q=keyword, types=types,
    ).data()
    return [str(row["id"]) for row in rows if row.get("id")]


def _entity_nodes(sess, ids: list[str], rrf: dict[str, float], keyword: str) -> list[dict]:
    if not ids:
        return []
    rows = sess.run(
        "MATCH (n:Entity) WHERE n.id IN $ids AND n.deleted_at IS NULL "
        "RETURN " + read._node_map() + " AS node, n.aliases AS aliases, n.summary AS summary",
        ids=ids,
    ).data()
    by_id = {str(row["node"].get("id")): row for row in rows}
    items: list[dict] = []
    for node_id in ids:
        row = by_id.get(node_id)
        if row is None:
            continue
        node = read._node_payload(row["node"])
        node["summary"] = row.get("summary") or ""
        node["match"] = read._search_match(row["node"], row["aliases"], row["summary"], keyword, 0.0)
        node["rrf"] = round(float(rrf.get(node_id, 0.0)), 6)
        items.append(node)
    return items


def _entity_search(sess, keyword: str, types: list[str], limit: int, offset: int) -> tuple[list[dict], int]:
    lowered = keyword.lower()
    rrf = _entity_candidates(sess, keyword, types, fetch=None)
    if not rrf:
        return _entities_contains(sess, lowered, types, limit, offset)
    total = _entity_total(sess, keyword, types)
    if total is None:  # 双索引都不可用 → CONTAINS
        return _entities_contains(sess, lowered, types, limit, offset)
    ordered = sorted(rrf, key=lambda node_id: (-rrf[node_id], node_id))
    page = ordered[offset:offset + limit]
    return _entity_nodes(sess, page, rrf, lowered), total


# ---------------------------------------------------------------------------
# Section 检索
# ---------------------------------------------------------------------------

_SECTION_SELECT = (
    "RETURN s.id AS id, s.key AS key, s.path AS path, s.heading AS heading, "
    "s.heading_path AS heading_path, s.order AS sort_order, s.text AS text, "
    "weighted AS score, entities, toString(s.archived_at) AS archived_at"
)

# A 方案：Evidence 不再指向 Section，原文节结果不再关联“引用实体”。
_SECTION_ENTITIES = "WITH s, d, weighted, [] AS entities "


def _section_fulltext(sess, keyword: str, limit: int, offset: int,
                      include_archived: bool = False):
    lucene = read._escape_lucene(keyword)
    if not lucene:
        return [], 0
    arch_where = "" if include_archived else "WHERE s.archived_at IS NULL AND d.archived_at IS NULL "
    try:
        rows = sess.run(
            "CALL db.index.fulltext.queryNodes('" + SECTION_INDEX + "', $q) YIELD node AS s, score "
            "MATCH (d:Document)-[:HAS_SECTION]->(s) "
            + arch_where +
            "WITH s, d, score AS weighted "
            + _SECTION_ENTITIES + _SECTION_SELECT +
            " ORDER BY weighted DESC, s.path, s.order SKIP $offset LIMIT $limit",
            q=lucene, offset=offset, limit=limit,
        ).data()
        total_row = sess.run(
            "CALL db.index.fulltext.queryNodes('" + SECTION_INDEX + "', $q) YIELD node AS s, score "
            "MATCH (d:Document)-[:HAS_SECTION]->(s) "
            + arch_where +
            "RETURN count(s) AS total",
            q=lucene,
        ).single()
        return rows, int(total_row["total"])
    except Exception:  # noqa: BLE001 - 索引缺失/语法错误 → CONTAINS
        return _section_contains(sess, keyword.lower(), limit, offset, include_archived=include_archived)


def _section_contains(sess, keyword: str, limit: int, offset: int,
                      include_archived: bool = False):
    arch_condition = "" if include_archived else "s.archived_at IS NULL AND d.archived_at IS NULL AND "
    where = (
        "MATCH (d:Document)-[:HAS_SECTION]->(s:Section) "
        "WHERE " + arch_condition +
        "(toLower(coalesce(s.text,'')) CONTAINS $q OR toLower(coalesce(s.heading,'')) CONTAINS $q) "
    )
    rows = sess.run(
        where +
        "WITH s, d, 1.0 AS weighted "
        + _SECTION_ENTITIES + _SECTION_SELECT +
        " ORDER BY weighted DESC, s.path, s.order SKIP $offset LIMIT $limit",
        q=keyword, offset=offset, limit=limit,
    ).data()
    total_row = sess.run(where + " RETURN count(s) AS total", q=keyword).single()
    return rows, int(total_row["total"])


def _section_items(rows: list[dict], keyword: str) -> list[dict]:
    items = []
    for row in rows:
        items.append({
            "id": row["id"],
            "key": row["key"],
            "path": row["path"],
            "heading": row["heading"],
            "heading_path": row.get("heading_path"),
            "order": row.get("sort_order"),
            "snippet": read._snippet(row.get("text"), keyword),
            "score": round(float(row["score"] or 0.0), 6),
            "archived_at": row.get("archived_at"),
            "entities": [],
        })
    return items

# ---------------------------------------------------------------------------
# 分面筛选（2026-12-11）
# ---------------------------------------------------------------------------
# 设计：实体总量是百级（当前 275），把「关键词命中的候选实体」一次取出属性，
# 在内存里做筛选与分面计数。相比把 5 个维度的过滤都写进 Cypher，这样做：
# - 每个维度的 facet 计数可以「排除它自己的筛选」后再算（标准分面语义），
#   否则一旦选了某值，其它值就都变 0，用户看不到还能切到哪；
# - 不存在「后过滤导致候选被切光、分页失真」的问题。
# 关键词为空时用全量实体做分面（用户可以先点选再看结果）。

FACET_DIMENSIONS = ("type", "status", "host", "project")
FACET_TOP_N = 30


def _parse_csv(value, *, allowed: set[str] | None = None, field: str = "") -> list[str]:
    """逗号分隔参数 → 去空去重的字符串列表；给了 allowed 就校验。"""
    if not value:
        return []
    raw = value.split(",") if isinstance(value, str) else list(value)
    out: list[str] = []
    for part in raw:
        item = str(part).strip()
        if not item:
            continue
        if allowed is not None and item not in allowed:
            raise GatewayError(f"非法 {field}：{item}", status=400)
        if item not in out:
            out.append(item)
    return out


def _all_status_values() -> set[str]:
    """全部实体类型的状态枚举并集（statuses 参数用）。"""
    allowed: set[str] = set()
    for values in getattr(schema, "STATUS_ENUMS", {}).values():
        allowed.update(values)
    return allowed


def _load_entity_attrs(sess, ids: list[str]) -> dict[str, dict]:
    """一次取出候选实体的分面所需属性（状态/归属），不带长文本。"""
    if not ids:
        return {}
    rows = sess.run(
        "MATCH (n:Entity) WHERE n.id IN $ids AND n.deleted_at IS NULL "
        "RETURN n.id AS id, "
        "  head([l IN labels(n) WHERE l IN " + read._ENTITY_LITERAL + "]) AS label, "
        "  n.status AS status, "
        "  coalesce([(n)-[:ORBITS*1..8]->(sv:Server) | coalesce(sv.key, sv.id)][0], "
        "           [(n)-[:DEPENDS_ON]->(sv:Server) | coalesce(sv.key, sv.id)][0]) AS host_key, "
        "  [(n)-[:ORBITS*1..8]->(p:Project) | coalesce(p.key, p.id)][0] AS project_key",
        ids=ids,
    ).data()
    return {str(row["id"]): dict(row) for row in rows}


def _load_name_map(sess, refs: list[str]) -> dict[str, str]:
    """把 host/project 的 key（或 id）换成显示名，分面标签才好读。"""
    if not refs:
        return {}
    rows = sess.run(
        "MATCH (n:Entity) WHERE n.key IN $refs OR n.id IN $refs "
        "RETURN n.key AS key, n.id AS id, coalesce(n.name, n.key, n.id) AS name",
        refs=refs,
    ).data()
    mapping: dict[str, str] = {}
    for row in rows:
        name = str(row["name"])
        if row.get("key"):
            mapping[str(row["key"])] = name
        if row.get("id"):
            mapping[str(row["id"])] = name
    return mapping


def _facet_key(attrs: dict, dim: str) -> list[str]:
    """某实体在某维度上的取值（可能多个，例如类型只取一个、归属取一个）。"""
    if dim == "type":
        label = attrs.get("label")
        return [str(label)] if label else []
    if dim == "status":
        status = attrs.get("status")
        return [str(status)] if status else []
    if dim == "host":
        host = attrs.get("host_key")
        return [str(host)] if host else []
    if dim == "project":
        project = attrs.get("project_key")
        return [str(project)] if project else []
    return []


def _matches(attrs: dict, filters: dict, *, exclude: str | None = None) -> bool:
    """单个实体是否满足全部筛选；exclude 指定维度不参与（用于算该维度的分面）。"""
    if exclude != "type":
        types = filters.get("types") or []
        if types and attrs.get("label") not in types:
            return False
    if exclude != "status":
        statuses = filters.get("statuses") or []
        if statuses:
            if attrs.get("status") not in statuses:
                return False
        elif filters.get("exclude_archived") and attrs.get("status") == "archived":
            return False
    if exclude != "host":
        hosts = filters.get("hosts") or []
        if hosts and attrs.get("host_key") not in hosts:
            return False
    if exclude != "project":
        projects = filters.get("projects") or []
        if projects and attrs.get("project_key") not in projects:
            return False
    return True


def _build_facets(attrs_by_id: dict[str, dict], filters: dict,
                  name_map: dict[str, str]) -> dict:
    """每个维度的候选值 + 计数 + 是否被选中。

    计数口径：应用「除本维度外」的全部筛选后再统计，所以选了「服务」后，
    状态分面仍然显示各状态的数量，用户能直接切换而不会看到一片 0。
    """
    facets: dict[str, list[dict]] = {}
    for dim in FACET_DIMENSIONS:
        counts: dict[str, int] = {}
        for attrs in attrs_by_id.values():
            if not _matches(attrs, filters, exclude=dim):
                continue
            for value in _facet_key(attrs, dim):
                counts[value] = counts.get(value, 0) + 1
        selected = set()
        if dim == "type":
            selected = set(filters.get("types") or [])
        elif dim == "status":
            selected = set(filters.get("statuses") or [])
        elif dim == "host":
            selected = set(filters.get("hosts") or [])
        elif dim == "project":
            selected = set(filters.get("projects") or [])

        items = []
        for value, count in counts.items():
            if dim in ("host", "project"):
                label = name_map.get(value, value)
            else:
                label = value
            items.append({
                "value": value,
                "label": label,
                "count": count,
                "selected": value in selected,
            })
        items.sort(key=lambda item: (not item["selected"], -item["count"], item["label"]))
        facets[dim] = items[:FACET_TOP_N]
    return facets


def _all_entity_ids(sess, types: list[str]) -> list[str]:
    """关键词为空时的分面基数：全部活跃实体。"""
    rows = sess.run(
        "MATCH (n:Entity) WHERE n.deleted_at IS NULL AND " + _type_predicate() +
        " RETURN n.id AS id",
        types=types,
    ).data()
    return [str(row["id"]) for row in rows]


def _section_type_where(types: list[str]) -> str:
    """A 方案：原文节不再按引用实体类型过滤（保留函数签名为兼容调用）。"""
    return ""


def search_global(q: str = "", limit: int = 20, offset: int = 0,
                  types: str | None = None,
                  statuses: str | None = None, hosts: str | None = None,
                  projects: str | None = None,
                  entity_offset: int | None = None,
                  section_offset: int | None = None,
                  include_archived: bool = False) -> dict:
    """全局搜索 + 分面筛选。

    新增参数：
      statuses / hosts / projects 逗号分隔多选；
      entity_offset / section_offset 让实体与原文各自翻页（缺省沿用 offset）。
    """
    keyword = (q or "").strip()
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    ent_offset = offset if entity_offset is None else max(0, int(entity_offset))
    sec_offset = offset if section_offset is None else max(0, int(section_offset))
    selected = _parse_types(types)

    parsed_statuses = _parse_csv(statuses, allowed=_all_status_values(), field="statuses")
    filters = {
        "types": selected,
        "statuses": parsed_statuses,
        "hosts": _parse_csv(hosts, field="hosts"),
        "projects": _parse_csv(projects, field="projects"),
        "exclude_archived": (not include_archived) and ("archived" not in parsed_statuses),
    }

    with read._session() as sess:
        # ---- 候选实体：有关键词走索引，无关键词取全量（供分面） ----
        if keyword:
            # 不再把候选截断到 500；nodes_total 与分页基于完整候选集合。
            rrf = _entity_candidates(sess, keyword, selected, fetch=None)
            if rrf:
                candidate_ids = sorted(rrf, key=lambda nid: (-rrf[nid], nid))
                scored = True
            else:
                lowered = keyword.lower()
                candidate_ids = _entities_contains_ids(sess, lowered, selected)
                rrf = {}
                scored = False
        else:
            candidate_ids = _all_entity_ids(sess, selected)
            rrf = {}
            scored = False

        attrs_by_id = _load_entity_attrs(sess, candidate_ids)

        # ---- 分面：用候选集算，每个维度排除自身筛选 ----
        name_ids = set()
        for attrs in attrs_by_id.values():
            for key in ("host_key", "project_key"):
                value = attrs.get(key)
                if value:
                    name_ids.add(str(value))
        name_map = _load_name_map(sess, sorted(name_ids))
        facets = _build_facets(attrs_by_id, filters, name_map)

        # ---- 应用筛选 ----
        kept_ids = [nid for nid in candidate_ids
                    if nid in attrs_by_id and _matches(attrs_by_id[nid], filters)]

        # 空查询且没有任何筛选：只回分面菜单，不回实体（避免一进来就甩 275 条）
        has_active_filter = bool(
            selected or filters["statuses"] or filters["hosts"]
            or filters["projects"]
        )
        if not keyword and not has_active_filter:
            kept_ids = []

        nodes_total = len(kept_ids)
        page_ids = kept_ids[ent_offset:ent_offset + limit]

        if scored and rrf:
            nodes = _entity_nodes(sess, page_ids, rrf, keyword.lower())
        else:
            nodes = []
            if page_ids:
                items, _ = _entities_contains_by_ids(sess, page_ids, keyword.lower() if keyword else "")
                nodes = items

        # ---- 原文：类型筛选下推到 Cypher ----
        if keyword:
            section_rows, sections_total = _section_fulltext_filtered(
                sess, keyword, selected, limit, sec_offset, include_archived=include_archived)
        else:
            section_rows, sections_total = [], 0

    sections = _section_items(section_rows, keyword)
    return {
        "nodes": nodes,
        "sections": sections,
        "limit": limit,
        "offset": offset,
        "entity_offset": ent_offset,
        "section_offset": sec_offset,
        "types": selected,
        "filters": {
            "types": selected,
            "statuses": filters["statuses"],
            "hosts": filters["hosts"],
            "projects": filters["projects"],
        },
        "facets": facets,
        "has_more": ent_offset + len(nodes) < nodes_total or sec_offset + len(sections) < sections_total,
        "totals": {"nodes": nodes_total, "sections": sections_total},
    }


def _entities_contains_by_ids(sess, ids: list[str], keyword: str) -> tuple[list[dict], int]:
    """按给定 id 顺序返回实体精简投影（分面筛选后的分页用）。"""
    if not ids:
        return [], 0
    rows = sess.run(
        "MATCH (n:Entity) WHERE n.id IN $ids AND n.deleted_at IS NULL "
        "RETURN " + read._node_map() + " AS node, n.aliases AS aliases, n.summary AS summary",
        ids=ids,
    ).data()
    by_id = {str(row["node"].get("id")): row for row in rows}
    items: list[dict] = []
    for node_id in ids:
        row = by_id.get(node_id)
        if row is None:
            continue
        node = read._node_payload(row["node"])
        node["summary"] = row.get("summary") or ""
        node["match"] = read._search_match(
            row["node"], row["aliases"], row["summary"], keyword, 0.0) if keyword else "filter"
        node["rrf"] = 0.0
        items.append(node)
    return items, len(items)


def _section_fulltext_filtered(sess, keyword: str, types: list[str],
                               limit: int, offset: int, include_archived: bool = False):
    """section_fulltext + 类型下推；索引不可用时退回 CONTAINS。"""
    lucene = read._escape_lucene(keyword)
    if not lucene:
        return [], 0
    arch_where = "" if include_archived else "WHERE s.archived_at IS NULL AND d.archived_at IS NULL "
    try:
        rows = sess.run(
            "CALL db.index.fulltext.queryNodes('" + SECTION_INDEX + "', $q) YIELD node AS s, score "
            "MATCH (d:Document)-[:HAS_SECTION]->(s) "
            + arch_where +
            "WITH s, d, score AS weighted "
            + _SECTION_ENTITIES + _SECTION_SELECT +
            " ORDER BY weighted DESC, s.path, s.order SKIP $offset LIMIT $limit",
            q=lucene, offset=offset, limit=limit,
        ).data()
        total_row = sess.run(
            "CALL db.index.fulltext.queryNodes('" + SECTION_INDEX + "', $q) YIELD node AS s, score "
            "MATCH (d:Document)-[:HAS_SECTION]->(s) "
            + arch_where +
            "RETURN count(s) AS total",
            q=lucene,
        ).single()
        return rows, int(total_row["total"])
    except Exception:  # noqa: BLE001
        return _section_contains(sess, keyword.lower(), limit, offset, include_archived=include_archived)
