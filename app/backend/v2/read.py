"""v2 读接口层（Phase 2 M2/M2.5）：从 v1 读路由平迁查询逻辑。

M2.5（0.3.2）起：**不再返回历史兼容标识**，统一用不可变 id（+ 自然键 key）寻址与返回；
寻址支持 id / key / aliases（历史旧标识已/将进入 aliases 兜底）。

原则：
- 不 import v1 routers.*；
- 节点返回 {id,key,label,name,sub?,status?}，边 source/target 用 id；
- 活跃判定：:Entity 标签 + deleted_at IS NULL（:Archived 已去业务标签，自然退出活跃查询）；
- 两种归档并存：status='archived' 是业务状态（仍活跃可检索），:Archived 是回收站。
"""
from __future__ import annotations

import os
import re

from .. import config, revisions
from . import registry as schema, service
from .audit import audit
from .service import GatewayError

ENTITY_LABELS = schema.ENTITY_LABELS
# Cypher 里内联的白名单字面量（label 无法参数化，来源是固定白名单，无注入面）
_ENTITY_LITERAL = "[" + ", ".join("'" + label + "'" for label in ENTITY_LABELS) + "]"

# 读接口关系白名单（Schema 4.0：1条主干 ORBITS + 2条横向 DEPENDS_ON/AFFECTS）
REL_TYPES = ("ORBITS", "DEPENDS_ON", "AFFECTS")

SECTION_LIMIT = 50
ALL_DEPTH_MAX = 8

COUNT_KEYS = {
    "Core": "cores",
    "Server": "servers",
    "Service": "services",
    "Project": "projects",
    "Issue": "issues",
    "Solution": "solutions",
}

# 详情属性里需要隐藏的内部/归档字段（与 v1 clean_props 对齐）
_INTERNAL_PROPS = {
    "source_batches", "source_sections", "evidence",
    "archived_labels", "archived_at", "archived_by", "archive_reason",
    "merged_into", "legacy_source_sections",
    "u" + "id",  # 历史兼容标识属性：0.3.2 起停返（字符串拼接避免误用）
}


def _session():
    return service._session()


def _jsonable(value):
    """Neo4j 时间类型 → ISO 字符串（列表/字典递归）。"""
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


def _alive(alias: str = "n") -> str:
    """活跃实体判定（v2 口径）：仍挂 :Entity 且未被旧软删。"""
    return f"{alias}:Entity AND {alias}.deleted_at IS NULL"


def _node_map(alias: str = "n") -> str:
    """实体精简投影：id/key + 展示字段 + v4 天体星级 rank 与固定坐标 pin_x/pin_y。"""
    return (
        "{id: %(a)s.id, key: %(a)s.key, "
        "label: head([x IN labels(%(a)s) WHERE x IN " + _ENTITY_LITERAL + "]), "
        "name: coalesce(%(a)s.name, %(a)s.id), "
        "rank: %(a)s.rank, pin_x: %(a)s.pin_x, pin_y: %(a)s.pin_y, "
        "ip: %(a)s.ip, port: %(a)s.port, "
        # v4：server_name 只读派生（沿 ORBITS 祖先链查找最近 Server，兜底 DEPENDS_ON）
        "server_name: coalesce(%(a)s.server_name, "
        "head([(%(a)s)-[:ORBITS*1..8]->(h:Server) | coalesce(h.name, h.key)]), "
        "head([(%(a)s)-[:DEPENDS_ON]->(h:Server) | coalesce(h.name, h.key)])), status: %(a)s.status, "
        "project_kind: %(a)s.project_kind}"
    ) % {"a": alias}


def _sub(label: str, node: dict) -> str:
    if label == "Core":
        return "宇宙中心"
    if label == "Server":
        parts = [node.get("ip")]
    elif label == "Service":
        parts = [node.get("port"), node.get("server_name")]
    elif label == "Project":
        parts = [node.get("status")]
    elif label == "Issue":
        parts = [node.get("status")]
    else:
        parts = []
    return " · ".join(str(part) for part in parts if part not in (None, ""))


# 列表列值（v3/v4 additive）：有值才返回，前端按注册表 list_columns 直接渲染
_COLUMN_FIELDS = ("ip", "port", "server_name", "project_kind", "pin_x", "pin_y")


def _node_payload(node: dict) -> dict:
    """精简投影 → 前端 GNode：{id,key,label,name,rank,sub?,status?} + 列表列值与角标。"""
    label = str(node.get("label") or "")
    raw_rank = node.get("rank")
    rank = int(raw_rank) if isinstance(raw_rank, int) and not isinstance(raw_rank, bool) else schema.DEFAULT_RANKS.get(label, 2)
    payload = {
        "id": node.get("id"),
        "key": node.get("key"),
        "label": label,
        "name": node.get("name") or node.get("id") or "",
        "rank": rank,
        "sub": _sub(label, node),
        "status": node.get("status"),
    }
    for field in _COLUMN_FIELDS:
        value = node.get(field)
        if value is not None and value != "":
            payload[field] = value
    return payload


def _validate_label(label: str) -> str:
    try:
        return schema.validate_label(label)
    except schema.SchemaError as exc:
        raise GatewayError(str(exc), status=400) from exc


def _split_labels(raw: str | None) -> list[str]:
    if not raw:
        return list(ENTITY_LABELS)
    selected: list[str] = []
    for part in raw.split(","):
        label = part.strip()
        if not label:
            continue
        _validate_label(label)
        if label not in selected:
            selected.append(label)
    return selected or list(ENTITY_LABELS)


# ---------------------------------------------------------------------------
# 1) GET /api/v2/overview —— v4 天体总览（真数据直出，零假推导边）
# ---------------------------------------------------------------------------

def _overview_badges(sess, ids: list[str], include_archived: bool) -> dict[str, dict]:
    """统计每个展示节点直属 ORBITS 下的子项数与故障角标（未终结 / 总计）。"""
    if not ids:
        return {}
    arch_clause = "" if include_archived else " AND coalesce(c.status,'') <> 'archived'"
    issue_active = list(schema.ENTITY_TYPES["Issue"].status.groups.get("active", ())) or ["open", "unfixed"]
    rows = sess.run(
        "MATCH (p:Entity) WHERE p.id IN $ids "
        "OPTIONAL MATCH (c:Entity)-[:ORBITS]->(p) "
        "WHERE c.deleted_at IS NULL" + arch_clause + " "
        "RETURN p.id AS id, "
        "  sum(CASE WHEN c IS NOT NULL AND NOT c:Issue THEN 1 ELSE 0 END) AS child_count, "
        "  sum(CASE WHEN c:Issue THEN 1 ELSE 0 END) AS issue_total, "
        "  sum(CASE WHEN c:Issue AND coalesce(c.status,'') IN $issue_active THEN 1 ELSE 0 END) AS issue_open",
        ids=ids, issue_active=issue_active,
    ).data()
    return {
        str(row["id"]): {
            "child_count": int(row["child_count"] or 0),
            "issue_total": int(row["issue_total"] or 0),
            "issue_open": int(row["issue_open"] or 0),
        }
        for row in rows
    }


def _skeleton_nodes(sess, max_rank: int = 2, include_archived: bool = False) -> list[dict]:
    """v4 天体骨架：按 rank <= max_rank 返回真实节点（含 0级奇点与各星级节点）。"""
    max_rank = max(0, min(int(max_rank), 4))
    arch_clause = "" if include_archived else " AND coalesce(n.status,'') <> 'archived'"
    rows = sess.run(
        "MATCH (n) WHERE " + _alive() + arch_clause + " "
        "AND coalesce(n.rank, CASE WHEN n:Core THEN 0 WHEN n:Server THEN 1 WHEN n:Project THEN 2 WHEN n:Service THEN 3 ELSE 4 END) <= $max_rank "
        "RETURN " + _node_map() + " AS node "
        "ORDER BY coalesce(n.rank, 2), coalesce(n.name, n.id)",
        max_rank=max_rank,
    )
    nodes = [_node_payload(row["node"]) for row in rows]
    badges = _overview_badges(sess, [str(n["id"]) for n in nodes if n.get("id")], include_archived)
    for n in nodes:
        b = badges.get(str(n.get("id")))
        if b:
            n.update(b)
    return nodes


def _overview_edges(sess, alive_ids: list[str]) -> list[dict]:
    """v4 总览边：100% 库内真实 ORBITS / DEPENDS_ON / AFFECTS 边，不再编造 derived 假边。"""
    edges = _internal_edges(sess, alive_ids)
    for edge in edges:
        edge["derived"] = False
    return edges


def overview(max_rank: int = 2, include_archived: bool = False) -> dict:
    with _session() as sess:
        nodes = _skeleton_nodes(sess, max_rank=max_rank, include_archived=include_archived)
        alive_ids = [str(node["id"]) for node in nodes if node.get("id")]
        edges = _overview_edges(sess, alive_ids)
        counts = {key: 0 for key in COUNT_KEYS.values()}
        counts_active = {key: 0 for key in COUNT_KEYS.values()}
        rows = sess.run(
            "MATCH (n) WHERE " + _alive() + " "
            "RETURN head([x IN labels(n) WHERE x IN " + _ENTITY_LITERAL + "]) AS label, "
            "count(*) AS c, sum(CASE WHEN coalesce(n.status,'') = 'archived' THEN 0 ELSE 1 END) AS active"
        )
        for row in rows:
            key = COUNT_KEYS.get(row["label"], row["label"])
            counts[key] = row["c"]
            counts_active[key] = row["active"]
    return {
        "nodes": nodes,
        "edges": edges,
        "counts": counts,
        "countsActive": counts_active,
        "max_rank": max(0, min(int(max_rank), 4)),
        "include_archived": bool(include_archived),
    }


# ---------------------------------------------------------------------------
# 2) GET /api/v2/graph —— 聚焦子图
# ---------------------------------------------------------------------------

def _fetch_nodes_by_id(sess, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    rows = sess.run(
        "MATCH (n) WHERE n.id IN $ids AND " + _alive() + " "
        "RETURN " + _node_map() + " AS node",
        ids=ids,
    )
    result: dict[str, dict] = {}
    for row in rows:
        node = dict(row["node"])
        node_id = str(node.get("id") or "")
        if node_id:
            result[node_id] = node
    return result


def _neighbor_rows(sess, frontier: list[str], allowed: list[str],
                   focus_id: str) -> list[tuple[str, str]]:
    """返回 [(邻居 id, 业务 label)]；只取活跃实体（供 omitted_by_type 分类统计）。"""
    if not frontier:
        return []
    rows = sess.run(
        "MATCH (x) WHERE x.id IN $frontier AND " + _alive("x") + " "
        "MATCH (x)-[r]-(y) "
        "WHERE type(r) IN $types AND " + _alive("y") + " AND y.id <> $focus "
        "AND head([l IN labels(y) WHERE l IN " + _ENTITY_LITERAL + "]) IN $allowed "
        "RETURN DISTINCT y.id AS id, "
        "head([l IN labels(y) WHERE l IN " + _ENTITY_LITERAL + "]) AS label",
        frontier=frontier,
        focus=focus_id,
        allowed=allowed,
        types=list(REL_TYPES),
    )
    return [(str(row["id"]), str(row["label"] or "?")) for row in rows if row["id"] is not None]


def _count_omitted(omitted_by_type: dict[str, int], node_id: str, label: str) -> None:
    omitted_by_type[label] = int(omitted_by_type.get(label) or 0) + 1


def _expand_subgraph(sess, focus_id: str, max_hops: int, limit: int, allowed: list[str],
                     probe_depth_cap: bool = False
                     ) -> tuple[dict[str, dict], dict[str, int], bool, dict[str, int]]:
    """BFS 扩展：返回 (节点投影, id→hop, truncated, omitted_by_type)。

    omitted_by_type 统计**因 limit 或深度探针被剪掉**的邻居（按业务 label 计数），
    供 GET /graph 的 v3 additive 字段使用；不改变旧字段语义。
    """
    hops: dict[str, int] = {focus_id: 0}
    frontier = [focus_id]
    truncated = False
    omitted_by_type: dict[str, int] = {}
    depth = 0
    while frontier and depth < max_hops:
        depth += 1
        neighbors = _neighbor_rows(sess, frontier, allowed, focus_id)
        new_rows = [(node_id, label) for node_id, label in neighbors if node_id not in hops]
        if not new_rows:
            break
        for node_id, label in new_rows:
            if len(hops) >= limit:
                truncated = True
                _count_omitted(omitted_by_type, node_id, label)
                continue
            hops[node_id] = depth
        if len(hops) >= limit:
            truncated = True
            break
        frontier = [node_id for node_id, _label in new_rows if node_id in hops]
    else:
        if probe_depth_cap and frontier and depth >= max_hops:
            peek = [(node_id, label) for node_id, label in
                    _neighbor_rows(sess, frontier, allowed, focus_id) if node_id not in hops]
            if peek:
                truncated = True
                for node_id, label in peek:
                    _count_omitted(omitted_by_type, node_id, label)
    return _fetch_nodes_by_id(sess, list(hops.keys())), hops, truncated, omitted_by_type


def _internal_edges(sess, ids: list[str]) -> list[dict]:
    if len(ids) < 2:
        return []
    rows = sess.run(
        "MATCH (a)-[r]-(b) "
        "WHERE type(r) IN $types AND a.id IN $ids AND b.id IN $ids "
        "AND " + _alive("a") + " AND " + _alive("b") + " "
        "RETURN DISTINCT type(r) AS rel, startNode(r).id AS source, endNode(r).id AS target",
        ids=ids, types=list(REL_TYPES),
    )
    seen: set[str] = set()
    edges: list[dict] = []
    for row in rows:
        source, rel, target = str(row["source"]), str(row["rel"]), str(row["target"])
        edge_id = f"{source}|{rel}|{target}"
        if edge_id in seen:
            continue
        seen.add(edge_id)
        edges.append({"id": edge_id, "type": rel, "source": source, "target": target})
    edges.sort(key=lambda item: item["id"])
    return edges


def graph(focus: str | None = None, depth: str = "1", limit: int = 300,
          labels: str | None = None, include_issues: bool = True) -> dict:
    if depth not in ("1", "2", "3", "all"):
        raise GatewayError("depth 只能是 1、2、3 或 all", status=400)
    allowed = _split_labels(labels)
    if not include_issues and "Issue" in allowed:
        allowed = [l for l in allowed if l != "Issue"]
    limit = max(1, min(int(limit), 1000))
    max_hops = ALL_DEPTH_MAX if depth == "all" else int(depth)
    with _session() as sess:
        if not focus:
            return {"focus": None, "nodes": _skeleton_nodes(sess), "edges": [], "truncated": False,
                    "omitted_by_type": {}, "omitted": 0}
        found = service._node(sess, focus)
        if found is None:
            raise GatewayError("focus 不存在", status=404)
        node, label = found
        focus_id = str(node.get("id") or "")
        if not focus_id:
            raise GatewayError("focus 缺少 id", status=400)
        raw_nodes, hops, truncated, omitted_by_type = _expand_subgraph(
            sess, focus_id, max_hops, limit, allowed, probe_depth_cap=(depth == "all")
        )
        all_ids = list(raw_nodes.keys())
        edges = _internal_edges(sess, all_ids)
        focus_node = _node_map_dict(node, label)
        if label == "Service" and not focus_node.get("server_name"):
            host = service._resolve_service_host(sess, focus_id)
            focus_node["server_name"] = host["name"] if host else None
        badges = _overview_badges(sess, list(raw_nodes.keys()) + [focus_id], include_archived=True)
    focus_payload = _node_payload(focus_node)
    if focus_id in badges:
        focus_payload.update(badges[focus_id])
    others = [n for node_id, n in raw_nodes.items() if node_id != focus_id]
    others.sort(key=lambda n: (
        hops.get(str(n.get("id")), ALL_DEPTH_MAX + 1),
        int(n.get("rank") if n.get("rank") is not None else 9),
        str(n.get("label") or ""),
        str(n.get("name") or ""),
    ))
    if len(others) + 1 > limit:
        truncated = True
        for node in others[max(0, limit - 1):]:
            _count_omitted(omitted_by_type, str(node.get("id") or ""), str(node.get("label") or "?"))
        others = others[: max(0, limit - 1)]
    other_payloads = []
    for n in others:
        item = _node_payload(n)
        if str(item.get("id")) in badges:
            item.update(badges[str(item["id"])])
        other_payloads.append(item)
    nodes = [focus_payload] + other_payloads
    kept = {str(n["id"]) for n in nodes}
    filtered = [edge for edge in edges if edge["source"] in kept and edge["target"] in kept]
    return {
        "focus": focus_id,
        "nodes": nodes,
        "edges": filtered,
        "truncated": truncated,
        "omitted_by_type": omitted_by_type,
        "omitted": sum(omitted_by_type.values()),
    }


def _node_map_dict(node, label: str) -> dict:
    """把 service._node 返回的 Node 转成与 _node_map() 相同的投影形状。"""
    return {
        "id": node.get("id"),
        "key": node.get("key"),
        "label": label,
        "name": node.get("name"),
        "rank": node.get("rank"),
        "pin_x": node.get("pin_x"),
        "pin_y": node.get("pin_y"),
        "ip": node.get("ip"),
        "port": node.get("port"),
        "server_name": node.get("server_name"),
        "status": node.get("status"),
        "project_kind": node.get("project_kind"),
    }


# ---------------------------------------------------------------------------
# 3) GET /api/v2/entities —— 左轨列表
# ---------------------------------------------------------------------------

# M4：实体全文索引（entity_fulltext，cjk）。索引缺失/语法错误时由 CONTAINS 兜底。
_ENTITY_FULLTEXT_WHERE = "n:Entity AND n.deleted_at IS NULL AND n:"
_ENTITY_CONTAINS = (
    "(toLower(coalesce(n.name,n.key,n.id)) CONTAINS $q "
    "OR ANY(a IN coalesce(n.aliases,[]) WHERE toLower(toString(a)) CONTAINS $q) "
    "OR toLower(coalesce(n.summary,'')) CONTAINS $q "
    "OR toLower(coalesce(n.notes,'')) CONTAINS $q)"
)

# v3 排序白名单（表达式写死在代码里，不接受用户拼接）
_SORT_EXPRESSIONS = {
    "name": "toLower(coalesce(n.name, n.id))",
    "created_at": "n.created_at",
    "updated_at": "n.updated_at",
    "status": "coalesce(n.status, '')",
}
_SORT_FIELDS = tuple(_SORT_EXPRESSIONS)

# status_group 分组真源是注册表；backend-core 交付前用与 docs/11 3.1 一致的兜底表。
_STATUS_GROUP_FALLBACK = {
    "Server": {"active": ["online", "limited", "unknown"], "resolved": [], "archived": ["archived"]},
    "Service": {"active": ["running", "unknown"], "resolved": [], "archived": []},
    "Project": {"active": ["active", "paused", "planned", "external"], "resolved": [], "archived": ["archived"]},
    "Issue": {"active": ["open", "unfixed", "workaround"],
              "resolved": ["fixed", "wontfix", "invalid", "by_design"], "archived": []},
    "Solution": {"active": [], "resolved": [], "archived": []},
}


def _status_group_values(label: str, group: str) -> list[str]:
    """status_group → 状态值列表；优先注册表（ENTITY_TYPES[label].status.groups）。"""
    try:
        from . import registry  # v3 注册表（backend-core）；未交付时走兜底表
        spec = registry.ENTITY_TYPES[label]
        status = getattr(spec, "status", None)
        groups = getattr(status, "groups", None) or {}
        values = groups.get(group)
        if values:
            return list(values)
    except Exception:  # noqa: BLE001 - 注册表未就绪时保持只读接口可用
        pass
    return list((_STATUS_GROUP_FALLBACK.get(label) or {}).get(group) or [])


def list_entities(label: str, q: str = "", limit: int = 200, offset: int = 0,
                  status: str | None = None, status_group: str | None = None,
                  related_to: str | None = None, sort: str | None = None,
                  order: str = "asc") -> dict:
    """实体列表（v3 扩展）。

    - status：精确状态过滤；status_group：注册表分组（active/resolved/archived）；
    - related_to：只保留与指定实体（id/key/alias）存在任一业务关系的实体；
    - sort/order：name（默认）/created_at/updated_at/status，order=asc|desc；
    - 有 q 且未显式 sort 时保持旧行为（按全文 score 排序），失败/为空回退 CONTAINS。
    """
    label = _validate_label(label)
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    direction = (order or "asc").strip().lower()
    if direction not in ("asc", "desc"):
        raise GatewayError("order 只能是 asc 或 desc", status=400)
    sort = sort.strip() if sort else None
    if sort is not None and sort not in _SORT_EXPRESSIONS:
        raise GatewayError("sort 只能是 " + "、".join(_SORT_FIELDS), status=400)
    if status:
        allowed = schema.STATUS_ENUMS.get(label) or ()
        if status not in allowed:
            raise GatewayError(
                f"非法 status：{status}（{label} 可选：{', '.join(allowed) or '无'}）", status=400)
    clauses: list[str] = []
    params: dict = {"limit": limit, "offset": offset}
    if status:
        clauses.append("n.status = $status")
        params["status"] = status
    if status_group:
        values = _status_group_values(label, status_group)
        if not values:
            raise GatewayError(f"{label} 无 status_group={status_group} 分组或分组为空", status=400)
        clauses.append("n.status IN $status_values")
        params["status_values"] = values
    keyword = (q or "").strip().lower()
    order_expr = _SORT_EXPRESSIONS.get(sort) if sort else None
    order_by = (order_expr + " " + direction.upper() + ", ") if order_expr else ""
    with _session() as sess:
        if related_to:
            related = service._node(sess, related_to)
            if related is None:
                raise GatewayError("related_to 实体不存在", status=404)
            clauses.append(
                "EXISTS { MATCH (n)-[rr]-(m:Entity {id:$related_id}) WHERE type(rr) IN $rel_types }")
            params["related_id"] = related[0]["id"]
            params["rel_types"] = list(REL_TYPES)
        extra = (" AND " + " AND ".join(clauses)) if clauses else ""
        if not keyword:
            rows = sess.run(
                "MATCH (n:" + label + ") WHERE " + _alive() + extra + " RETURN " + _node_map() + " AS node "
                "ORDER BY " + order_by + "coalesce(n.name, n.id) "
                "SKIP $offset LIMIT $limit", **params,
            )
            items = [_node_payload(row["node"]) for row in rows]
            total_params = {k: v for k, v in params.items() if k not in ("limit", "offset")}
            total = sess.run(
                "MATCH (n:" + label + ") WHERE " + _alive() + extra + " RETURN count(*) AS total",
                **total_params,
            ).single()["total"]
        else:
            lucene = _escape_lucene(keyword)
            items = []
            total = 0
            used_fulltext = False
            if lucene:
                total_params = {k: v for k, v in params.items() if k not in ("limit", "offset")}
                # 同时查名称类索引与长文本索引（notes）；entity_text_fulltext 缺失时退回单索引。
                for indexes in (("entity_fulltext", "entity_text_fulltext"), ("entity_fulltext",)):
                    try:
                        if len(indexes) == 2:
                            count_query = (
                                "CALL { "
                                "  CALL db.index.fulltext.queryNodes('entity_fulltext', $q) YIELD node AS n "
                                "  WHERE " + _ENTITY_FULLTEXT_WHERE + label + extra + " RETURN n.id AS id "
                                "  UNION "
                                "  CALL db.index.fulltext.queryNodes('entity_text_fulltext', $q) YIELD node AS n "
                                "  WHERE " + _ENTITY_FULLTEXT_WHERE + label + extra + " RETURN n.id AS id "
                                "} RETURN count(id) AS total"
                            )
                            rows_query = (
                                "CALL { "
                                "  CALL db.index.fulltext.queryNodes('entity_fulltext', $q) YIELD node AS n, score "
                                "  WHERE " + _ENTITY_FULLTEXT_WHERE + label + extra + " RETURN n, score "
                                "  UNION ALL "
                                "  CALL db.index.fulltext.queryNodes('entity_text_fulltext', $q) YIELD node AS n, score "
                                "  WHERE " + _ENTITY_FULLTEXT_WHERE + label + extra + " RETURN n, score "
                                "} WITH n, sum(score) AS score "
                                "RETURN " + _node_map() + " AS node ORDER BY "
                                + (order_by + "coalesce(n.name, n.id)" if order_expr
                                   else "score DESC, coalesce(n.name, n.id)") +
                                " SKIP $offset LIMIT $limit"
                            )
                        else:
                            count_query = (
                                "CALL db.index.fulltext.queryNodes('entity_fulltext', $q) YIELD node AS n, score "
                                "WHERE " + _ENTITY_FULLTEXT_WHERE + label + extra + " RETURN count(n) AS total"
                            )
                            rows_query = (
                                "CALL db.index.fulltext.queryNodes('entity_fulltext', $q) YIELD node AS n, score "
                                "WHERE " + _ENTITY_FULLTEXT_WHERE + label + extra + " "
                                "WITH n, score ORDER BY "
                                + (order_by + "coalesce(n.name, n.id)" if order_expr
                                   else "score DESC, coalesce(n.name, n.id)") +
                                " SKIP $offset LIMIT $limit RETURN " + _node_map() + " AS node"
                            )
                        total = sess.run(count_query, q=lucene, **total_params).single()["total"]
                        if total:
                            rows = sess.run(rows_query, q=lucene, **params)
                            items = [_node_payload(row["node"]) for row in rows]
                            used_fulltext = True
                        break
                    except Exception:  # noqa: BLE001 - 索引缺失/语法错误 → 尝试单索引/ CONTAINS 兜底
                        used_fulltext = False
                        continue
            if not used_fulltext:
                contains_where = _alive() + " AND " + _ENTITY_CONTAINS + extra
                c_params = {k: v for k, v in params.items() if k not in ("limit", "offset")}
                c_params["q"] = keyword
                total = sess.run(
                    "MATCH (n:" + label + ") WHERE " + contains_where + " RETURN count(*) AS total",
                    **c_params,
                ).single()["total"]
                rows = sess.run(
                    "MATCH (n:" + label + ") WHERE " + contains_where + " RETURN " + _node_map() + " AS node "
                    "ORDER BY " + order_by + "coalesce(n.name, n.id) "
                    "SKIP $offset LIMIT $limit", **c_params, **params,
                )
                items = [_node_payload(row["node"]) for row in rows]
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


# ---------------------------------------------------------------------------
# 4) GET /api/v2/entities/{ref}/detail —— 节点详情
# ---------------------------------------------------------------------------

def entity_detail(ref: str, include_archived: bool = False) -> dict:
    with _session() as sess:
        found = service._node(sess, ref)
        if found is None:
            raise GatewayError("节点不存在", status=404)
        node, label = found
        node_id = node.get("id")
        props = _clean_props(dict(node))
        if label != "Core":
            parent = sess.run(
                "MATCH (n:Entity {id:$id})-[:ORBITS]->(p:Entity) "
                "RETURN p.id AS id, coalesce(p.name, p.key) AS name LIMIT 1",
                id=node_id,
            ).single()
            if parent is not None:
                props["parent_id"] = parent["id"]
                props["parent_name"] = parent["name"]
        if label == "Service":
            # v4：server_name 沿 ORBITS 祖先链（或 DEPENDS_ON）派生
            host = service._resolve_service_host(sess, node_id)
            props["server_name"] = host["name"] if host else None
            props["host"] = host["id"] if host else None
        relations = sess.run(
            "MATCH (n:Entity {id:$id})-[r]-(m) "
            "WHERE type(r) IN $types AND " + _alive("m") + " "
            "RETURN DISTINCT type(r) AS type, "
            "CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, "
            "m.id AS id, m.key AS key, "
            "head([x IN labels(m) WHERE x IN " + _ENTITY_LITERAL + "]) AS label, "
            "coalesce(m.name, m.id) AS name",
            id=node_id, types=list(REL_TYPES),
        ).data()
        # 证据只保存内容副本，不再关联原 Section；详情不再返回关联正文节。
        assets = sess.run(
            "MATCH (n:Entity {id:$id})-[:HAS_ASSET]->(a:Asset) WHERE a.deleted_at IS NULL "
            "RETURN a.id AS id, a.path AS path, a.original_name AS original_name, a.title AS title, "
            "a.mime AS mime, a.size AS size, a.sha256 AS sha256, toString(a.created_at) AS created_at "
            "ORDER BY a.created_at DESC",
            id=node_id,
        ).data()
    relations = [dict(item) for item in relations]
    relations.sort(key=lambda item: (item.get("type") or "", item.get("direction") or "", item.get("name") or ""))
    asset_items = []
    for item in assets:
        data = dict(item)
        data["name"] = data.get("original_name") or data.get("title") or data.get("path")
        data["display_path"] = _host_base().rstrip("/") + "/" + str(data.get("path") or "")
        asset_items.append(data)
    return {
        "node": {
            "id": props.get("id") or node_id,
            "key": props.get("key") or node.get("key"),
            "label": label,
            "name": props.get("name") or props.get("id") or node_id,
            "props": props,
        },
        "relations": relations,
        "sections": [],
        "sections_total": 0,
        "sections_limit": SECTION_LIMIT,
        "sections_has_more": False,
        "assets": asset_items,
    }


def _host_base() -> str:
    return os.environ.get("KG_HOST_BASE", "/app")


# ---------------------------------------------------------------------------
# 4b) GET /api/v2/entities/{ref:path}/relations —— 实体关系分组（v3）
# ---------------------------------------------------------------------------

def _rel_spec(rel_type: str):
    """关系富声明（注册表）；极少数未登记关系（如 DEFINED_IN）返回 None。"""
    return getattr(schema, "RELATIONS", {}).get(rel_type)


def entity_relations(ref: str) -> dict:
    """实体关系（按注册表正/反向中文名分组，含 agent 与 evidence 摘要）。

    - 只统计对端仍活跃的 :Entity（排除 :Archived / 已软删）；
    - 分组键 = (关系类型, 方向)；out 用 label_zh，in 用 label_zh_rev；
    - 每条关系带 agent（r.actor）与 evidence 摘要（quote/source_type/start_line/confidence/verified）。
    """
    with _session() as sess:
        found = service._node(sess, ref)
        if found is None:
            raise GatewayError("节点不存在", status=404)
        node, label = found
        rows = sess.run(
            "MATCH (n:Entity {id:$id})-[r]-(m:Entity) "
            "WHERE type(r) IN $types AND m.deleted_at IS NULL "
            "RETURN type(r) AS type, "
            "CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, "
            "m.id AS id, m.key AS key, "
            "head([x IN labels(m) WHERE x IN " + _ENTITY_LITERAL + "]) AS label, "
            "coalesce(m.name, m.id) AS name, m.status AS status, "
            "properties(r) AS props",
            id=node["id"], types=list(REL_TYPES),
        ).data()
    groups: dict[tuple[str, str], dict] = {}
    for row in rows:
        rel_type = str(row["type"])
        direction = str(row["direction"])
        spec = _rel_spec(rel_type)
        if spec is None:
            continue
        label_zh = getattr(spec, "label_zh", "") if direction == "out" else getattr(spec, "label_zh_rev", "")
        group = groups.get((rel_type, direction))
        if group is None:
            group = {
                "type": rel_type,
                "direction": direction,
                "label_zh": label_zh or rel_type,
                "label_zh_rev": getattr(spec, "label_zh_rev", ""),
                "style_token": getattr(spec, "style_token", ""),
                "items": [],
            }
            groups[(rel_type, direction)] = group
        props = _jsonable(dict(row["props"] or {}))
        group["items"].append({
            "id": row["id"],
            "key": row["key"],
            "label": row["label"],
            "name": row["name"],
            "status": row["status"],
            "agent": props.get("actor") or "",
            "evidence": {
                "source_type": props.get("source_type"),
                "quote": props.get("quote"),
                "quote_hash": props.get("quote_hash"),
                "start_line": props.get("start_line"),
                "heading_path": props.get("heading_path"),
                "confidence": props.get("confidence"),
                "verified": props.get("verified"),
            },
            "created_at": props.get("created_at"),
            "updated_at": props.get("updated_at"),
        })
    rel_order = {name: index for index, name in enumerate(getattr(schema, "RELATIONS", {}))}
    group_list = sorted(groups.values(),
                        key=lambda item: (rel_order.get(item["type"], 99), item["direction"]))
    total = 0
    for group in group_list:
        group["items"].sort(key=lambda item: (str(item.get("name") or ""), str(item.get("id") or "")))
        group["total"] = len(group["items"])
        total += group["total"]
    return {
        "entity": {
            "id": node.get("id"),
            "key": node.get("key"),
            "label": label,
            "name": node.get("name") or node.get("id"),
        },
        "groups": group_list,
        "total": total,
    }


# ---------------------------------------------------------------------------
# 4c) GET /api/v2/entities/{ref:path}/evidence —— 证据内容（A 方案）
# ---------------------------------------------------------------------------

def entity_evidence(ref: str, limit: int = 200) -> dict:
    """实体 DEFINED_IN 证据：只返回 Evidence 的 content 与边元数据。

    Evidence 节点不再保存来源字段，也不指向任何 Section/Document；total 为真实总数
    （不受 limit 截断）。
    """
    limit = max(1, min(int(limit), 500))
    with _session() as sess:
        found = service._node(sess, ref)
        if found is None:
            raise GatewayError("节点不存在", status=404)
        node, label = found
        rows = sess.run(
            "MATCH (n:Entity {id:$id})-[r:DEFINED_IN]->(ev:Evidence) "
            "RETURN ev.id AS evidence_id, ev.content AS content, "
            "r.quote AS quote, r.source_type AS source_type, "
            "r.confidence AS confidence, r.verified AS verified, r.actor AS agent, "
            "toString(r.created_at) AS created_at, toString(r.updated_at) AS updated_at "
            "ORDER BY coalesce(toString(r.created_at), ''), ev.id LIMIT $limit",
            id=node["id"], limit=limit,
        ).data()
        total = sess.run(
            "MATCH (n:Entity {id:$id})-[:DEFINED_IN]->(:Evidence) RETURN count(*) AS total",
            id=node["id"],
        ).single()["total"]
    items = []
    for row in rows:
        data = _jsonable(dict(row))
        items.append({
            "id": data.get("evidence_id"),
            "content": data.get("content") or "",
            "quote": data.get("quote"),
            "source_type": data.get("source_type"),
            "confidence": data.get("confidence"),
            "verified": data.get("verified"),
            "agent": data.get("agent") or "",
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
        })
    return {
        "entity": {
            "id": node.get("id"),
            "key": node.get("key"),
            "label": label,
            "name": node.get("name") or node.get("id"),
        },
        "items": items,
        "total": int(total or 0),
        "limit": limit,
        "has_more": int(total or 0) > len(items),
    }


# ---------------------------------------------------------------------------
# 5) GET /api/v2/search —— 全局搜索（v3 实现迁至 search.py，此处保留兼容入口）
# ---------------------------------------------------------------------------

_LUCENE_SPECIAL = set('+-&|!(){}[]^"~*?:\\/')
SEARCH_ENTITY_LIMIT = 3


def _escape_lucene(text: str) -> str:
    return "".join("\\" + char if char in _LUCENE_SPECIAL else char for char in text).strip()


def _snippet(text: str | None, keyword: str, radius: int = 40) -> str:
    flat = " ".join((text or "").split())
    index = flat.lower().find(keyword.lower())
    if index < 0:
        head = flat[: radius * 2]
        return head + ("…" if len(flat) > len(head) else "")
    start = max(0, index - radius)
    end = min(len(flat), index + len(keyword) + radius)
    return ("…" if start > 0 else "") + flat[start:end] + ("…" if end < len(flat) else "")


_SEARCH_NODES_QUERY = (
    "MATCH (n) WHERE " + _alive() + " AND " + _ENTITY_CONTAINS + " "
    "RETURN " + _node_map() + " AS node, n.aliases AS aliases, n.summary AS summary, 0.0 AS score "
    "ORDER BY CASE WHEN toLower(coalesce(n.name,n.key,n.id)) CONTAINS $q THEN 0 ELSE 1 END, "
    "coalesce(n.name,n.id) LIMIT $limit"
)

_SEARCH_NODES_COUNT_QUERY = (
    "MATCH (n) WHERE " + _alive() + " AND " + _ENTITY_CONTAINS + " RETURN count(n) AS total"
)

_ENTITY_SEARCH_QUERY = (
    "CALL db.index.fulltext.queryNodes('entity_fulltext', $q) YIELD node AS n, score "
    "WHERE n:Entity AND n.deleted_at IS NULL "
    "RETURN " + _node_map() + " AS node, n.aliases AS aliases, n.summary AS summary, score "
    "ORDER BY score DESC, coalesce(n.name, n.id) LIMIT $limit"
)

_ENTITY_SEARCH_COUNT_QUERY = (
    "CALL db.index.fulltext.queryNodes('entity_fulltext', $q) YIELD node AS n, score "
    "WHERE n:Entity AND n.deleted_at IS NULL RETURN count(n) AS total"
)

_SEARCH_SECTIONS_QUERY = (
    "CALL db.index.fulltext.queryNodes('section_fulltext', $q) YIELD node AS s, score "
    "WITH s, score WHERE s.archived_at IS NULL ORDER BY score DESC LIMIT $limit "
    "RETURN s.id AS id, s.key AS key, s.path AS path, s.heading AS heading, "
    "s.text AS text, score, [] AS entities ORDER BY score DESC"
)

_SEARCH_SECTIONS_COUNT_QUERY = (
    "CALL db.index.fulltext.queryNodes('section_fulltext', $q) YIELD node AS s, score "
    "WITH s WHERE s.archived_at IS NULL RETURN count(s) AS total"
)


def _search_match(node: dict, aliases, summary, lowered: str, score: float) -> str:
    if lowered in str(node.get("name") or "").lower():
        return "name"
    if any(lowered in str(alias).lower() for alias in (aliases or [])):
        return "alias"
    if lowered in str(summary or "").lower():
        return "summary"
    return "fulltext"


def search(q: str = "", limit: int = 20, offset: int = 0, types: str | None = None) -> dict:
    """全局搜索兼容入口：v3 实现在 search.py（实体双索引 RRF + Section cjk）。"""
    from . import search as search_module
    return search_module.search_global(q=q, limit=limit, offset=offset, types=types)


# ---------------------------------------------------------------------------
# 6-8) Sections 正文 / 历史版本
# ---------------------------------------------------------------------------

def _section_row(sess, ref: str, include_archived: bool = False) -> dict | None:
    where = "(s.id = $ref OR s.key = $ref OR $ref IN coalesce(s.aliases, []))"
    if not include_archived:
        where += " AND s.archived_at IS NULL"
    rec = sess.run(
        "MATCH (s:Section) WHERE " + where + " "
        "RETURN s ORDER BY CASE WHEN s.id = $ref THEN 0 WHEN s.key = $ref THEN 1 ELSE 2 END LIMIT 1",
        ref=ref,
    ).single()
    return rec["s"] if rec else None


def get_section(ref: str) -> dict:
    with _session() as sess:
        section = _section_row(sess, ref, include_archived=True)
        if section is None:
            raise GatewayError("Section 不存在", status=404)
        document = sess.run(
            "MATCH (d:Document)-[:HAS_SECTION]->(s:Section {id:$sid}) "
            "RETURN d.id AS id, d.key AS key, d.path AS path, d.title AS title, "
            "coalesce(d.managed_by, CASE WHEN d.path STARTS WITH 'web/' THEN 'web' ELSE 'file' END) AS managed_by "
            "LIMIT 1",
            sid=section.get("id"),
        ).single()
    data = _jsonable(dict(section))
    return {
        "id": data.get("id"),
        "key": data.get("key"),
        "path": data.get("path"),
        "heading": data.get("heading"),
        "heading_path": data.get("heading_path"),
        "level": data.get("level"),
        "order": data.get("order"),
        "anchor": data.get("anchor"),
        "aliases": data.get("aliases") or [],
        "text": data.get("text") or "",
        "source_hash": data.get("source_hash"),
        "rev": data.get("edit_version") or 1,
        "edit_version": data.get("edit_version") or 1,
        "updated_at": data.get("updated_at"),
        "archived_at": data.get("archived_at"),
        "archived_by": data.get("archived_by"),
        "archived_reason": data.get("archived_reason"),
        "document": dict(document) if document else None,
    }


def _document_row(sess, ref: str) -> dict | None:
    rec = sess.run(
        "MATCH (d:Document) WHERE d.id = $ref OR d.key = $ref OR d.path = $ref RETURN d LIMIT 1",
        ref=ref,
    ).single()
    return rec["d"] if rec else None


def _document_payload(doc: dict) -> dict:
    """Document 读侧统一投影：归属（managed_by）+ 基础元信息。"""
    path = str(doc.get("path") or "")
    managed_by = doc.get("managed_by") or ("web" if path.startswith("web/") else "file")
    return {
        "id": doc.get("id"),
        "key": doc.get("key"),
        "path": doc.get("path"),
        "title": doc.get("title") or doc.get("path"),
        "chapter": doc.get("chapter"),
        "managed_by": managed_by,
        "section_count": doc.get("section_count"),
    }


def document_sections(ref: str, include_text: bool = False, include_archived: bool = False,
                      limit: int | None = None, offset: int = 0) -> dict:
    """按 Document 列出 Section（M3 增量同步 + v3 分页）：ref 支持 id/key/path。

    - 默认排除 archived_at 非空的节；include_archived=True 时包含并返回 archived_at；
    - include_text=True 时 items 附带 text；按 order 升序（缺省 order 排最后）；
    - **不传 limit：保持旧结构 {document, items, total} 全量返回**（kgdoc_sync 依赖）；
    - 传 limit：返回分页信封 {document, items, total, limit, offset, has_more}；
    - v3 起 items 附带 source_hash（sync 协议 base_hash 用），document 附带 managed_by。
    """
    with _session() as sess:
        document = _document_row(sess, ref)
        if document is None:
            raise GatewayError("Document 不存在", status=404)
        where = "MATCH (d:Document {id:$did})-[:HAS_SECTION]->(s:Section) "
        if not include_archived:
            where += "WHERE s.archived_at IS NULL "
        # A 方案：Evidence 不再指向 Section，节点列表不再计算“引用实体”。
        fields = [
            "s.id AS id", "s.key AS key", "s.heading AS heading",
            "s.heading_path AS heading_path", "s.order AS order",
            "s.anchor AS anchor", "coalesce(s.edit_version, 1) AS rev",
            "s.source_hash AS source_hash",
            "[] AS entities",
            "0 AS entities_total",
        ]
        if include_text:
            fields.insert(0, "s.text AS text")
        if include_archived:
            fields.append("toString(s.archived_at) AS archived_at")
        query = (where + "RETURN " + ", ".join(fields) +
                 " ORDER BY coalesce(s.order, 1000000), s.id")
        paginated = limit is not None
        params: dict = {"did": document.get("id")}
        if paginated:
            limit = max(1, min(int(limit), 1000))
            offset = max(0, int(offset))
            query += " SKIP $offset LIMIT $limit"
            params.update({"offset": offset, "limit": limit})
        rows = sess.run(query, **params).data()
        total = len(rows)
        if paginated:
            total = sess.run(
                "MATCH (d:Document {id:$did})-[:HAS_SECTION]->(s:Section) "
                + ("" if include_archived else "WHERE s.archived_at IS NULL ")
                + "RETURN count(s) AS total", did=document.get("id"),
            ).single()["total"]
    items = []
    for row in rows:
        item = _jsonable(dict(row))
        if not include_text:
            item.pop("text", None)
        if not include_archived:
            item.pop("archived_at", None)
        items.append(item)
    doc = _jsonable(dict(document))
    result = {
        "document": _document_payload(doc),
        "items": items,
        "total": total,
    }
    if paginated:
        result.update({"limit": limit, "offset": offset, "has_more": offset + len(items) < total})
    return result


def get_document(ref: str) -> dict:
    """GET /api/v2/documents/{ref:path}：文档元信息 + 节数（含归档细分）。"""
    with _session() as sess:
        document = _document_row(sess, ref)
        if document is None:
            raise GatewayError("Document 不存在", status=404)
        counts = sess.run(
            "MATCH (d:Document {id:$did})-[:HAS_SECTION]->(s:Section) "
            "RETURN count(s) AS total, "
            "sum(CASE WHEN s.archived_at IS NULL THEN 1 ELSE 0 END) AS active, "
            "sum(CASE WHEN s.archived_at IS NOT NULL THEN 1 ELSE 0 END) AS archived",
            did=document.get("id"),
        ).single()
    doc = _jsonable(dict(document))
    payload = _document_payload(doc)
    payload.update({
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
        "created_by": doc.get("created_by"),
        "updated_by": doc.get("updated_by"),
        "archived_at": doc.get("archived_at"),
        "archived_by": doc.get("archived_by"),
        "archive_reason": doc.get("archive_reason"),
        "counts": {
            "sections": int(counts["total"] or 0),
            "active": int(counts["active"] or 0),
            "archived": int(counts["archived"] or 0),
        },
    })
    return payload


DOC_MANAGED_BY = ("all", "file", "web")
_LIST_DOCUMENTS_SELECT = (
    "RETURN d.id AS id, d.key AS key, d.path AS path, d.title AS title, "
    "coalesce(d.managed_by, CASE WHEN d.path STARTS WITH 'web/' THEN 'web' ELSE 'file' END) AS managed_by, "
    "sections AS section_count, "
    "toString(d.updated_at) AS updated_at, "
    "toString(d.archived_at) AS archived_at, d.archived_by AS archived_by, "
    "d.archive_reason AS archive_reason "
)


def list_documents(managed_by: str = "all", q: str = "", archived: str = "all",
                   limit: int = 100, offset: int = 0) -> dict:
    """GET /api/v2/documents —— 文档中心列表（v3）：managed_by/q 过滤 + 分页。

    不再有 tier 概念：归档文档（archived_at 有值）一并返回，由前端按归档状态分组。
    不按路径白名单过滤，也不要求必须有 Section：库里有的 Document 全部返回，
    避免“数据库有文档、文档中心却不显示”的不一致。
    """
    managed_by = (managed_by or "all").strip().lower()
    if managed_by not in DOC_MANAGED_BY:
        raise GatewayError("managed_by 只能是 all、file 或 web", status=400)
    archived = (archived or "all").strip().lower()
    if archived not in ("all", "active", "archived"):
        raise GatewayError("archived 只能是 all、active 或 archived", status=400)
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    keyword = (q or "").strip().lower()
    where = (
        "MATCH (d:Document) "
        "WHERE ($managed_by = 'all' OR coalesce(d.managed_by, "
        "CASE WHEN d.path STARTS WITH 'web/' THEN 'web' ELSE 'file' END) = $managed_by) "
        "AND ($archived = 'all' OR ($archived = 'archived' AND d.archived_at IS NOT NULL) "
        "OR ($archived = 'active' AND d.archived_at IS NULL)) "
        "AND ($q = '' OR toLower(coalesce(d.path,'')) CONTAINS $q "
        "OR toLower(coalesce(d.title,'')) CONTAINS $q) "
    )
    base = (
        where + "OPTIONAL MATCH (d)-[:HAS_SECTION]->(s:Section) "
        "WITH d, count(s) AS sections "
    )
    params = {"managed_by": managed_by, "q": keyword, "archived": archived,
              "limit": limit, "offset": offset}
    with _session() as sess:
        rows = sess.run(
            base + _LIST_DOCUMENTS_SELECT +
            "ORDER BY archived_at IS NOT NULL, coalesce(path, '') SKIP $offset LIMIT $limit",
            **params,
        ).data()
        total = sess.run(
            base + "RETURN count(d) AS total",
            **{k: v for k, v in params.items() if k not in ("limit", "offset")}
        ).single()["total"]
    return {
        "items": [_jsonable(dict(row)) for row in rows],
        "total": int(total or 0),
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(rows) < int(total or 0),
    }


def list_migrations() -> dict:
    """GET /api/v2/migrations —— 迁移版本列表（/admin 用，只读 :Migration）。"""
    with _session() as sess:
        rows = sess.run(
            "MATCH (m:Migration) RETURN m.id AS id, coalesce(m.name,'') AS name, "
            "coalesce(m.checksum,'') AS checksum, toString(m.applied_at) AS applied_at, "
            "m.duration_ms AS duration_ms, coalesce(m.snapshot,'') AS snapshot "
            "ORDER BY m.id"
        ).data()
        schema = sess.run(
            "MATCH (m:SchemaMeta {id:'schema'}) RETURN m.version AS version LIMIT 1"
        ).single()
    items = [_jsonable(dict(row)) for row in rows]
    return {
        "items": items,
        "total": len(items),
        "schema_version": (str(schema["version"]) if schema and schema["version"] is not None else None),
    }


def _section_history_id(sess, ref: str) -> str:
    section = _section_row(sess, ref)
    if section is None:
        raise GatewayError("Section 不存在", status=404)
    section_id = section.get("id")
    if not section_id:
        raise GatewayError("Section 缺少 id", status=400)
    return str(section_id)


def list_revisions(ref: str, limit: int = 50) -> list[dict]:
    with _session() as sess:
        history_id = _section_history_id(sess, ref)
    try:
        return revisions.list_revisions(history_id, max(1, min(int(limit), revisions.KEEP)))
    except ValueError as exc:
        raise GatewayError(str(exc), status=400) from exc
    except OSError as exc:
        raise GatewayError("读取修订失败", status=500) from exc


def get_revision(ref: str, name: str) -> dict:
    with _session() as sess:
        history_id = _section_history_id(sess, ref)
    try:
        info = revisions.revision_info(history_id, name)
        text = revisions.read_revision(history_id, name)
    except ValueError as exc:
        raise GatewayError(str(exc), status=400) from exc
    except FileNotFoundError as exc:
        raise GatewayError("修订不存在", status=404) from exc
    except OSError as exc:
        raise GatewayError("读取修订失败", status=500) from exc
    return {"name": info["name"], "size": info["size"], "created_at": info["created_at"], "text": text}


# ---------------------------------------------------------------------------
# 9) 回收站列表 —— service.list_archived（label 下推 + merged_into 排除 + 真 total）
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 10) GET /api/v2/assets/health —— 附件巡检
# ---------------------------------------------------------------------------

KINDS = ("images", "videos")
REF_RE = re.compile(r"/uploads/(?:images|videos)/[^\s)\]<>]+")
_TRAILING = ".,;:，。；、)）]】\"'"


def _uploads_root() -> str:
    return config.load().uploads_dir


def _disk_inventory() -> dict[str, dict]:
    from datetime import datetime, timezone

    root = _uploads_root()
    files: dict[str, dict] = {}
    for kind in KINDS:
        base = os.path.join(root, kind)
        if not os.path.isdir(base):
            continue
        for dirpath, _dirnames, filenames in os.walk(base):
            for name in filenames:
                if name.startswith("."):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                key = "uploads/" + rel
                files[key] = {
                    "path": key,
                    "size": stat.st_size,
                    "mtime": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                }
    return files


def _clean_url(url: str) -> str:
    return url.split("?")[0].split("#")[0].rstrip(_TRAILING)


_FENCE_BACKTICK = chr(96) * 3
_FENCE_TILDE = "~~~"


def _strip_fenced_blocks(text: str) -> str:
    """剥离 Markdown fenced code block（反引号或 ~~~ 围栏，跨行）；未闭合围栏按到文末处理。"""
    lines = (text or "").splitlines()
    kept: list[str] = []
    fence = ""
    for line in lines:
        stripped = line.lstrip()
        marker = stripped[:3]
        if marker in (_FENCE_BACKTICK, _FENCE_TILDE):
            char = marker[0]
            run = 0
            for ch in stripped:
                if ch == char:
                    run += 1
                else:
                    break
            if run >= 3:
                if not fence:
                    fence = char
                    continue
                if char == fence:
                    fence = ""
                    continue
        if not fence:
            kept.append(line)
    return chr(10).join(kept)


def _referenced() -> dict[str, list[tuple[str, str]]]:
    refs: dict[str, list[tuple[str, str]]] = {}
    with _session() as sess:
        rows = sess.run(
            "MATCH (s:Section) WHERE s.text CONTAINS '/uploads/' "
            "RETURN s.id AS id, s.path AS path, s.text AS text"
        )
        for row in rows:
            clean_text = _strip_fenced_blocks(row["text"] or "")
            urls = set()
            for match in REF_RE.finditer(clean_text):
                urls.add(match.group(0).rstrip(_TRAILING))
            for url in urls:
                refs.setdefault(url, []).append((row["id"], row["path"]))
    return refs


def assets_health() -> dict:
    disk = _disk_inventory()
    refs = _referenced()
    referenced_existing: set[str] = set()
    dead_urls: set[str] = set()
    dead_links: list[dict] = []
    for url in sorted(refs):
        key = _clean_url(url).lstrip("/")
        if key in disk:
            referenced_existing.add(key)
            continue
        dead_urls.add(url)
        for section_id, section_path in refs[url]:
            dead_links.append({"section_id": section_id, "path": section_path, "url": url})
    orphans = [disk[key] for key in sorted(disk) if key not in referenced_existing]
    stats = {
        "images": sum(1 for key in disk if key.startswith("uploads/images/")),
        "videos": sum(1 for key in disk if key.startswith("uploads/videos/")),
        "referenced": len(referenced_existing),
        "dead": len(dead_urls),
        "orphan": len(orphans),
    }
    return {"dead_links": dead_links, "orphans": orphans, "stats": stats}


# ---------------------------------------------------------------------------
# 11) POST /api/v2/assets/orphans/delete —— 清理孤儿文件（v2 鉴权 + 审计）
# ---------------------------------------------------------------------------

def delete_orphans(paths: list[str], confirm: bool = False, actor: str = "web") -> dict:
    if confirm is not True:
        raise GatewayError("需要二次确认（confirm=true）", status=400)
    if not paths:
        raise GatewayError("paths 不能为空", status=400)
    root = os.path.realpath(_uploads_root())
    disk = _disk_inventory()
    referenced = {_clean_url(url).lstrip("/") for url in _referenced()}
    removed: list[str] = []
    for raw in paths:
        key = str(raw or "").strip().lstrip("/")
        if not key.startswith("uploads/"):
            raise GatewayError("只允许删除 uploads/ 下的文件：" + str(raw)[:120], status=400)
        if key not in disk:
            raise GatewayError("文件不存在：" + key, status=404)
        if key in referenced:
            raise GatewayError("文件仍被引用，不能删除：" + key, status=400)
        target = os.path.realpath(os.path.join(root, key[len("uploads/"):]))
        if os.path.commonpath([root, target]) != root:
            raise GatewayError("非法文件路径：" + key, status=400)
        try:
            os.remove(target)
        except OSError as exc:
            raise GatewayError("删除失败：" + key, status=500) from exc
        removed.append(key)
    audit().record("asset.orphans.delete", actor=actor, label="Asset",
                   after={"removed": removed, "requested": paths})
    return {"removed": removed}
