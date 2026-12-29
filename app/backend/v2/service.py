"""v2/v3 写入网关核心：身份解析、校验、基数、归档、合并、审计。

调用方：app/backend/v2/router.py（HTTP）、批量导入接口。

v3 变化（docs/11 3.2–3.5）：
- 寻址统一走 resolve.py（id -> key -> path -> aliases），不再手写 OR 扫描；
- 记录型实体（Issue/Solution）新建未传 key 时 key = <prefix>:<ULID>，取消显示名兜底；
- Service 新建必须 host（解析为 Server，404），同事务建 RUNS_ON；server_name 只读派生；
- PATCH 别名改为 aliases_add / aliases_remove，properties 含 aliases -> 400；
- 关系预检完全由 registry.RelType 驱动（max_out/max_in/exempt_field/acyclic）；
- Section 写通道支持 sync 哈希协议（file_managed / sync_conflict）。
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timezone

from neo4j.exceptions import ClientError, ConstraintError

from .. import db, revisions
from . import identity, registry, texthash
from .audit import audit
from .errors import AmbiguousRef, Conflict, GatewayError, SchemaGateError  # noqa: F401  (re-export)
from .resolve import ARCHIVED, ENTITY, resolve_document, resolve_entity, resolve_section

ENTITY_LABELS = registry.ENTITY_LABELS
REL_TYPES = tuple(registry.REL_RULES) + ("DEFINED_IN",)
RECORD_LABELS = registry.RECORD_LABELS
GENERIC_REL_TYPES = registry.GENERIC_REL_TYPES
MAX_RETRY = 3
MAX_SECTION_CHARS = 200_000
# 0.3.2 起停返的历史兼容属性（字符串拼接避免误用；属性仍留在库里供追溯）
_LEGACY_HIDDEN_PROPS = ("u" + "id",)
ATTACHMENTS_DIR = os.environ.get("ATTACHMENTS_DIR", "/app/attachments")
HOST_BASE = os.environ.get("KG_HOST_BASE", "/app")
_MD_ABS_RE = re.compile(r"\]\((/[^)\s]+)")
_SRC_ABS_RE = re.compile(r'src="(/[^"]+)"')


def _check_text(text: str) -> None:
    if not isinstance(text, str):
        raise GatewayError("text 必须是字符串")
    if len(text) > MAX_SECTION_CHARS:
        raise GatewayError("正文超过 200k 字符上限")
    for match in list(_MD_ABS_RE.finditer(text)) + list(_SRC_ABS_RE.finditer(text)):
        path = match.group(1)
        if not path.startswith("/uploads/"):
            raise GatewayError("禁止引用 /uploads 以外的绝对路径：" + path[:120])


def _now():
    return datetime.now(timezone.utc)  # noqa: UP017 - 宿主机 Python 3.10 兼容写法


def _iso(value):
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v) for v in value]
    return _iso(value)


def _truthy(value) -> bool:
    if value is True:
        return True
    if value is None:
        return False
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _session():
    return db.driver().session(database=db.settings().neo4j_database)


# ---------------------------------------------------------------------------
# 寻址（统一走 resolve.py）
# ---------------------------------------------------------------------------


def _business_label(labels) -> str | None:
    for label in labels or ():
        if label in ENTITY_LABELS:
            return label
    return None


def _entity_from_rec(rec):
    if rec is None:
        return None
    label = _business_label(rec.get("labels"))
    if not label:
        return None
    return rec["n"], label


def _node(tx, ref: str):
    """按不可变身份寻址：id -> key -> aliases（统一 resolve.Scope.ENTITY）。"""
    return resolve_entity(tx, ref, scope=ENTITY)


def _node_by_id(tx, entity_id: str):
    rec = tx.run(
        "MATCH (n:Entity {id:$id}) RETURN n, labels(n) AS labels LIMIT 1", id=entity_id
    ).single()
    return _entity_from_rec(rec)


def _by_key(tx, key: str):
    rec = tx.run(
        "MATCH (n:Entity {key:$key}) RETURN n, labels(n) AS labels LIMIT 1", key=key
    ).single()
    return _entity_from_rec(rec)


def _section(tx, ref: str, include_archived: bool = True):
    """按 id -> key -> aliases 解析 Section；默认允许命中已软归档节（写/恢复需要）。"""
    return resolve_section(tx, ref, include_archived=include_archived)


def _document_by_path(tx, path: str):
    return resolve_document(tx, path)


# ---------------------------------------------------------------------------
# 别名
# ---------------------------------------------------------------------------


def _normalize_aliases(aliases) -> list[str]:
    """新写入别名：类型/长度/数量/IP 形态校验 + 去重（保持顺序）。"""
    if aliases is None:
        return []
    values = registry.validate_alias_values(list(aliases))
    out: list[str] = []
    for value in values:
        if value not in out:
            out.append(value)
    return out


def _normalize_removed_aliases(aliases) -> list[str]:
    """删除别名：只做基础类型校验（存量别名可能是兼容旧标识/IP，允许删除）。"""
    if aliases is None:
        return []
    if not isinstance(aliases, list) or any(not isinstance(item, str) for item in aliases):
        raise GatewayError("aliases_remove 必须是字符串数组")
    return [item for item in aliases if item]


def _alias_holder(tx, alias: str, exclude_id: str = ""):
    return tx.run(
        "MATCH (n:Entity) WHERE (n.key = $alias OR $alias IN coalesce(n.aliases, [])) "
        "AND ($exclude_id = '' OR n.id <> $exclude_id) "
        "RETURN n.id AS id, n.key AS key, labels(n) AS labels LIMIT 1",
        alias=alias, exclude_id=exclude_id or "",
    ).single()


def _check_alias_available(tx, alias: str, exclude_id: str = "") -> None:
    holder = _alias_holder(tx, alias, exclude_id)
    if holder is not None:
        raise Conflict(f"别名已被占用：{alias}（{holder['id']}）", code="alias_conflict")


def _check_aliases(tx, aliases, exclude_id: str = "") -> None:
    for alias in aliases:
        _check_alias_available(tx, alias, exclude_id)


def _apply_alias_changes(tx, current, aliases_add, aliases_remove, exclude_id: str) -> list[str]:
    """PATCH 别名：aliases_add / aliases_remove；保留未提及的存量别名。"""
    aliases = [item for item in (current or []) if isinstance(item, str)]
    removed = set(_normalize_removed_aliases(aliases_remove))
    added = [item for item in _normalize_aliases(aliases_add) if item not in aliases]
    if added:
        _check_aliases(tx, added, exclude_id)
    aliases = [item for item in aliases if item not in removed]
    for item in added:
        if item not in aliases:
            aliases.append(item)
    if len(aliases) > registry.LIMITS["alias_count"]:
        raise GatewayError(f"aliases 最多 {registry.LIMITS['alias_count']} 条")
    return aliases


# ---------------------------------------------------------------------------
# 载荷
# ---------------------------------------------------------------------------


def _node_rank(node, label: str) -> int:
    val = node.get("rank")
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    return registry.DEFAULT_RANKS.get(label, 2)


def _resolve_service_host(tx, service_id: str):
    """v4：沿 ORBITS 祖先链查找最近 Server；若跨机直挂无祖先 Server 则兜底查 DEPENDS_ON。"""
    rec = tx.run(
        "MATCH (s:Entity {id:$id})-[:ORBITS*1..8]->(h:Entity:Server) "
        "RETURN h.id AS id, coalesce(h.name, h.key) AS name LIMIT 1",
        id=service_id,
    ).single()
    if rec is not None:
        return rec
    return tx.run(
        "MATCH (s:Entity {id:$id})-[:DEPENDS_ON]->(h:Entity:Server) "
        "RETURN h.id AS id, coalesce(h.name, h.key) AS name LIMIT 1",
        id=service_id,
    ).single()


def _payload(tx, node, label):
    props = dict(node)
    props["id"] = props.pop("id", None)
    props["key"] = props.pop("key", None)
    props["label"] = label
    props["rank"] = _node_rank(node, label)
    for legacy_key in _LEGACY_HIDDEN_PROPS:
        props.pop(legacy_key, None)
    if label != "Core":
        parent = tx.run(
            "MATCH (n:Entity {id:$id})-[:ORBITS]->(p:Entity) "
            "RETURN p.id AS id, coalesce(p.name, p.key) AS name LIMIT 1",
            id=node.get("id"),
        ).single()
        if parent is not None:
            props["parent_id"] = parent["id"]
            props["parent_name"] = parent["name"]
    if label == "Service":
        # v4：server_name 只读派生（沿 ORBITS 祖先链或 DEPENDS_ON 解析 Server）
        props.pop("server_name", None)
        host = _resolve_service_host(tx, node.get("id"))
        if host is not None:
            props["server_name"] = host["name"]
            props["host"] = host["id"]
    return _clean(props)


# ---------------------------------------------------------------------------
# Document / Section 基础
# ---------------------------------------------------------------------------

SECTION_ANCHOR_MAX = 120
SECTION_HEADING_PATH_MAX = 500
SECTION_ALIAS_COUNT_MAX = 50
SECTION_ALIAS_LEN_MAX = 200
DOC_PATH_MAX = 500
# M3 增量同步白名单前缀（相对路径；禁止绝对路径与上跳）
DOC_PATH_PREFIXES = ("docs/", "sync/", "web/", "notes/")


def _validate_doc_path(path: str, *, strict_whitelist: bool = True) -> str:
    """校验 Document 相对路径：禁止绝对路径/上跳/反斜杠，默认必须命中白名单前缀。"""
    value = str(path or "").strip()
    if not value:
        raise GatewayError("path 不能为空", status=400)
    if len(value) > DOC_PATH_MAX:
        raise GatewayError(f"path 超长（最多 {DOC_PATH_MAX}）", status=400)
    if value.startswith("/") or "\\" in value:
        raise GatewayError("path 必须是相对路径（禁止绝对路径/反斜杠）", status=400)
    parts = value.split("/")
    if any(part in ("..", ".") or part == "" for part in parts):
        raise GatewayError("path 非法（禁止上跳、空段）", status=400)
    if strict_whitelist and not value.startswith(DOC_PATH_PREFIXES):
        raise GatewayError("path 不在允许的白名单前缀：" + "、".join(DOC_PATH_PREFIXES), status=400)
    return value


def _default_managed_by(path: str) -> str:
    """路径推断文档管理方（与 read 侧一致）：web/ -> web，其余 -> file。"""
    return "web" if str(path or "").startswith("web/") else "file"


def _document_payload(doc) -> dict:
    path = doc.get("path") or ""
    return {
        "id": doc.get("id"),
        "key": doc.get("key"),
        "path": path,
        "title": doc.get("title") or path,
        "managed_by": doc.get("managed_by") or _default_managed_by(path),
    }


def _create_document(tx, path: str, title: str, actor: str) -> dict:
    doc_id = identity.new_id("Document")
    doc_key = "document:" + path
    doc_title = (title or "").strip() or path
    managed_by = _default_managed_by(path)
    tx.run(
        "CREATE (d:Document) SET d.id=$id, d.key=$key, d.path=$path, d.title=$title, "
        "d.chapter='同步', d.managed_by=$managed_by, "
        "d.created_at=datetime(), d.updated_at=datetime(), "
        "d.section_count=0, d.created_by=$actor, d.updated_by=$actor",
        id=doc_id, key=doc_key, path=path, title=doc_title, managed_by=managed_by,
        actor=actor,
    ).consume()
    return {"id": doc_id, "key": doc_key, "path": path, "title": doc_title,
            "managed_by": managed_by}


def purge_section(ref: str, actor: str = "web") -> dict:
    """永久删除单个 Section（DETACH DELETE）；已生成的 :Evidence 副本保留。"""
    with _session() as sess:
        def work(tx):
            sec = resolve_section(tx, ref, include_archived=True)
            if sec is None:
                raise GatewayError("Section 不存在", status=404)
            heading = sec.get("heading") or ""
            tx.run("MATCH (s:Section {id:$id}) DETACH DELETE s", id=sec["id"]).consume()
            return {"deleted": 1, "id": sec["id"], "heading": heading}
        result = sess.execute_write(work)
    audit().record("section.purge", actor=actor, label="Section",
                   entity_id=result["id"], after=result)
    return result


def purge_document(ref: str, actor: str = "web") -> dict:
    """永久删除 Document 及其 Section；:Evidence 仅保存内容，不受原文删除影响。"""
    with _session() as sess:
        def work(tx):
            doc = resolve_document(tx, ref)
            if doc is None:
                raise GatewayError("Document 不存在", status=404)
            counts = tx.run(
                "MATCH (d:Document {id:$id}) "
                "OPTIONAL MATCH (d)-[:HAS_SECTION]->(s:Section) "
                "WITH collect(DISTINCT s) AS secs, collect(s.text) AS texts "
                "OPTIONAL MATCH (ev:Evidence) WHERE ev.content IN texts "
                "RETURN size(secs) AS sections, count(DISTINCT ev) AS evidence_kept",
                id=doc["id"],
            ).single()
            tx.run(
                "MATCH (d:Document {id:$id})-[:HAS_SECTION]->(s:Section) DETACH DELETE s",
                id=doc["id"],
            ).consume()
            tx.run("MATCH (d:Document {id:$id}) DETACH DELETE d", id=doc["id"]).consume()
            return {
                "deleted": 1,
                "id": doc["id"],
                "key": doc.get("key") or "",
                "path": doc.get("path") or "",
                "sections_deleted": int(counts["sections"] or 0),
                # 兼容旧响应字段：新模型删文档不再删证据边
                "evidence_links_deleted": 0,
                "evidence_snapshots_kept": int(counts["evidence_kept"] or 0),
            }
        result = sess.execute_write(work)
    audit().record("document.purge", actor=actor, label="Document",
                   entity_id=result["id"], key=result["key"], after=result)
    return result

def archive_document(ref: str, actor: str = "web", reason: str = "") -> dict:
    """软归档 Document（不删节/证据边）：列表默认隐藏，可按 id 继续读取。"""
    with _session() as sess:
        def work(tx):
            doc = resolve_document(tx, ref)
            if doc is None:
                raise GatewayError("Document 不存在", status=404)
            before = _document_payload(doc)
            tx.run(
                "MATCH (d:Document {id:$id}) SET d.archived_at=datetime(), "
                "d.archived_by=$actor, d.archive_reason=$reason, d.updated_at=datetime()",
                id=doc["id"], actor=actor, reason=reason,
            ).consume()
            fresh = resolve_document(tx, doc["id"])
            return {"before": before, "after": _document_payload(fresh)}
        result = sess.execute_write(work)
    audit().record("document.archive", actor=actor, label="Document",
                   entity_id=result["after"]["id"], key=result["after"].get("key") or "",
                   after={"reason": reason})
    return result

def restore_document(ref: str, actor: str = "web") -> dict:
    """取消文档归档（清 archived_at/by/reason）：POST /documents/{ref}/restore。"""
    with _session() as sess:
        def work(tx):
            doc = resolve_document(tx, ref)
            if doc is None:
                raise GatewayError("Document 不存在", status=404)
            if doc.get("archived_at") is None:
                raise Conflict("Document 未归档", code="not_archived")
            before = {"id": doc.get("id"), "key": doc.get("key"),
                      "archived_at": _iso(doc.get("archived_at")),
                      "archived_by": doc.get("archived_by")}
            tx.run(
                "MATCH (d:Document {id:$id}) SET d.archived_at=null, d.archived_by=null, "
                "d.archive_reason=null, d.updated_at=datetime(), d.updated_by=$actor",
                id=doc["id"], actor=actor,
            ).consume()
            fresh = resolve_document(tx, doc["id"])
            return (_document_payload(fresh), before)
        result, before = sess.execute_write(work)
    audit().record("document.restore", actor=actor, label="Document", entity_id=result["id"],
                   key=result.get("key") or "", before=before, after=result)
    return result


def create_document(path: str, title: str = "", actor: str = "web", create_only: bool = True) -> dict:
    """新建/获取 Document（M3 增量同步）：path 相对白名单；create_only 已存在返回 409。"""
    value = _validate_doc_path(path, strict_whitelist=True)
    created = None
    with _session() as sess:
        def work(tx):
            nonlocal created
            existing = _document_by_path(tx, value)
            if existing is not None:
                if create_only:
                    raise Conflict("Document 已存在：" + str(existing.get("id")), code="already_exists")
                return _document_payload(existing)
            created = _create_document(tx, value, title, actor)
            return created
        result = sess.execute_write(work)
    if created is not None:
        audit().record("document.create", actor=actor, label="Document", entity_id=result["id"],
                       key=result["key"], after=result)
    return result


def convert_document(ref: str, managed_by: str, actor: str = "web") -> dict:
    """切换文档管理方（POST /documents/{ref}/convert）：file <-> web。"""
    target = str(managed_by or "").strip()
    if target not in ("file", "web"):
        raise GatewayError("managed_by 只能是 file 或 web", status=400)
    with _session() as sess:
        def work(tx):
            doc = resolve_document(tx, ref)
            if doc is None:
                raise GatewayError("Document 不存在", status=404)
            before = _document_payload(doc)
            tx.run(
                "MATCH (d:Document {id:$id}) SET d.managed_by=$managed_by, d.updated_at=datetime(), "
                "d.updated_by=$actor",
                id=doc["id"], managed_by=target, actor=actor,
            ).consume()
            fresh = resolve_document(tx, doc["id"])
            return {"before": before, "after": _document_payload(fresh)}
        result = sess.execute_write(work)
    audit().record("document.convert", actor=actor, label="Document", entity_id=result["after"]["id"],
                   key=result["after"]["key"], before=result["before"], after=result["after"])
    return result["after"]


def _validate_section_aliases(aliases) -> list[str]:
    if not isinstance(aliases, list) or any(not isinstance(item, str) for item in aliases):
        raise GatewayError("aliases 必须是字符串数组")
    if len(aliases) > SECTION_ALIAS_COUNT_MAX:
        raise GatewayError(f"aliases 最多 {SECTION_ALIAS_COUNT_MAX} 条")
    if any(len(item) > SECTION_ALIAS_LEN_MAX for item in aliases):
        raise GatewayError(f"aliases 每条最多 {SECTION_ALIAS_LEN_MAX} 字符")
    return list(aliases)


# ---------------------------------------------------------------------------
# 实体写入
# ---------------------------------------------------------------------------


def _resolve_core(tx):
    rec = tx.run("MATCH (c:Entity:Core) RETURN c AS n, labels(c) AS labels LIMIT 1").single()
    return _entity_from_rec(rec)


def _resolve_parent(tx, parent_ref: str | None):
    """解析 ORBITS 上级节点；省略时默认指向唯一 0级奇点 Core。"""
    if not parent_ref or not str(parent_ref).strip():
        core = _resolve_core(tx)
        if core is None:
            raise GatewayError("缺少 0级奇点（Core）根节点，请先执行 0010 迁移", status=400)
        return core
    ref = str(parent_ref).strip()
    found = resolve_entity(tx, ref, scope=ENTITY)
    if found is None:
        rows = tx.run(
            "MATCH (n:Entity) WHERE (n:Core OR n:Server OR n:Project) "
            "AND toLower(coalesce(n.name,'')) = toLower($name) "
            "RETURN n, labels(n) AS labels LIMIT 2",
            name=ref,
        ).data()
        if len(rows) > 1:
            raise Conflict("parent 匹配到多个节点，请改用 id/key：" + ref[:120], code="ambiguous_parent")
        if rows:
            found = _entity_from_rec(rows[0])
    if found is None:
        raise GatewayError("parent 不存在：" + ref[:120], status=404)
    return found


def _resolve_ancestor_server_name(tx, node_id: str, node_label: str, node_name: str | None = None) -> str | None:
    if node_label == "Server":
        return node_name
    rec = tx.run(
        "MATCH (n:Entity {id:$id})-[:ORBITS*1..8]->(h:Entity:Server) "
        "RETURN coalesce(h.name, h.key) AS name LIMIT 1",
        id=node_id,
    ).single()
    return rec["name"] if rec else None


def _ensure_orbits(tx, child_id: str, child_rank: int, parent_node, parent_label: str,
                   actor: str, *, replace: bool = False) -> None:
    parent_id = parent_node["id"]
    if child_id == parent_id:
        raise GatewayError("禁止自环（不能围绕自身）", status=400)
    parent_rank = _node_rank(parent_node, parent_label)
    if parent_rank > child_rank:
        raise Conflict(
            f"星级倒挂：上级 {parent_id}（rank={parent_rank}）不能低于下级（rank={child_rank}），请先调整星级",
            code="rank_conflict",
        )
    cycle = tx.run(
        "MATCH p = shortestPath((parent:Entity {id:$pid})-[:ORBITS*1..50]->(child:Entity {id:$cid})) "
        "RETURN count(p) > 0 AS cycle",
        pid=parent_id, cid=child_id,
    ).single()
    if cycle is not None and cycle["cycle"]:
        raise Conflict("ORBITS 会形成环", code="cycle_conflict")
    existing = tx.run(
        "MATCH (c:Entity {id:$cid})-[r:ORBITS]->(p:Entity) RETURN p.id AS id",
        cid=child_id,
    ).data()
    if existing:
        if existing[0]["id"] == parent_id:
            return
        if not replace:
            raise Conflict(
                f"节点已有 ORBITS 上级：{existing[0]['id']}（更换上级请通过 PATCH parent 或先删旧关系）",
                code="cardinality_conflict",
            )
        tx.run("MATCH (c:Entity {id:$cid})-[r:ORBITS]->() DELETE r", cid=child_id).consume()
    tx.run(
        "MATCH (c:Entity {id:$cid}), (p:Entity {id:$pid}) "
        "MERGE (c)-[r:ORBITS]->(p) "
        "ON CREATE SET r.created_at = datetime(), r.created_by = $actor "
        "SET r.updated_at = datetime(), r.actor = $actor",
        cid=child_id, pid=parent_id, actor=actor,
    ).consume()


def upsert_entity(label: str, props: dict, actor: str = "web", batch: str = "", request_id: str = "",
                  key_hint: str | None = None, create_only: bool = False,
                  host: str | None = None, parent: str | None = None) -> dict:
    """按 key 幂等 upsert（Schema 4.0 天体单根树）。

    - Core（0级奇点）：全库唯一 1 个，rank 恒为 0；
    - Server/Project/Service/Issue：未传 rank 时自动注入默认星级（1/2/3/4）；
    - 新建非 Core 实体自动建立 ORBITS 指向 parent（Service 兼容旧 --host 参数，其余默认指向 Core）。
    """
    registry.validate_label(label)
    if not isinstance(props, dict):
        raise GatewayError("properties 必须是对象")
    if label == "Service" and "server_name" in props:
        raise GatewayError("server_name 为只读派生字段（由 ORBITS 祖先链派生），请用 parent/host 指定上级", status=400)
    if label == "Core" and "rank" in props and props["rank"] != 0:
        raise GatewayError("Core 奇点的星级必须固定为 0", status=400)
    cleaned = registry.validate_entity(label, props)
    is_record = label in RECORD_LABELS
    effective_parent_ref = parent or host

    key = key_hint or ""
    action = "created"
    audit_before = None
    for attempt in range(MAX_RETRY):
        try:
            with _session() as sess:
                def work(tx):
                    nonlocal key, action, audit_before
                    parent_pair = None
                    host_name_for_key = None
                    if label != "Core":
                        if effective_parent_ref:
                            parent_pair = _resolve_parent(tx, effective_parent_ref)
                        elif not (key_hint and _by_key(tx, key_hint)):
                            if label == "Service":
                                raise GatewayError(
                                    "新建 Service 必须提供 parent（所属 Project 或 Server）或 host", status=400
                                )
                            parent_pair = _resolve_parent(tx, None)
                        if label == "Service" and parent_pair is not None:
                            p_node, p_label = parent_pair
                            host_name_for_key = _resolve_ancestor_server_name(
                                tx, p_node["id"], p_label, p_node.get("name")
                            )
                            if not host_name_for_key and host:
                                h_node, _ = _resolve_parent(tx, host)
                                host_name_for_key = h_node.get("name")
                            if not host_name_for_key:
                                host_name_for_key = p_node.get("name")
                    if is_record:
                        key = key_hint or identity.new_key(label)
                        found = _by_key(tx, key) if key_hint else None
                    else:
                        key = key_hint or identity.key_for(
                            label, cleaned, host_name=host_name_for_key
                        )
                        if not key.startswith(identity.KEY_PREFIX[label] + ":"):
                            raise GatewayError("key 前缀与 label 不匹配")
                        found = _by_key(tx, key)
                    aliases = _normalize_aliases(cleaned.get("aliases"))
                    if found is not None:
                        node, current_label = found
                        if create_only:
                            raise Conflict("节点已存在：" + str(node.get("id") or key), code="already_exists")
                        if current_label != label:
                            raise Conflict(f"key 已被 {current_label} 占用：{key}", code="key_conflict")
                        audit_before = _payload(tx, node, current_label)
                        current_aliases = [item for item in (node.get("aliases") or []) if isinstance(item, str)]
                        new_aliases = [item for item in aliases if item not in current_aliases]
                        if new_aliases:
                            _check_aliases(tx, new_aliases, node["id"])
                        merged_aliases = current_aliases + new_aliases
                        write_props = {k: v for k, v in cleaned.items() if k != "aliases"}
                        if label == "Core":
                            write_props["rank"] = 0
                        target_rank = write_props.get("rank") if "rank" in write_props else _node_rank(node, label)
                        if label != "Core" and parent_pair is not None:
                            _ensure_orbits(tx, node["id"], target_rank, parent_pair[0], parent_pair[1],
                                           actor, replace=bool(parent))
                        tx.run(
                            "MATCH (n:Entity {id:$id}) SET n += $props, n.updated_at = datetime(), "
                            "n.updated_by = $actor, n.aliases = $aliases",
                            id=node["id"], props=write_props, actor=actor, aliases=merged_aliases,
                        ).consume()
                        fresh = _node_by_id(tx, node["id"])
                        action = "updated"
                        return _payload(tx, fresh[0], current_label)
                    # 新建
                    if label == "Core" and _resolve_core(tx) is not None:
                        raise Conflict("全库只允许存在 1 个 0级奇点（Core）", code="singleton_core")
                    if aliases:
                        _check_aliases(tx, aliases)
                    new_id = identity.new_id(label)
                    write_props = {k: v for k, v in cleaned.items() if k != "aliases"}
                    if "rank" not in write_props or write_props["rank"] is None:
                        write_props["rank"] = registry.DEFAULT_RANKS[label]
                    if label == "Core":
                        write_props["rank"] = 0
                        write_props.setdefault("status", "active")
                    tx.run(
                        "CREATE (n:Entity:" + label + ") SET n = $props, n.id = $id, n.key = $key, "
                        "n.aliases = $aliases, n.created_at = datetime(), "
                        "n.updated_at = datetime(), n.created_by = $actor, n.updated_by = $actor",
                        props=write_props, id=new_id, key=key, aliases=aliases, actor=actor,
                    ).consume()
                    if label != "Core" and parent_pair is not None:
                        _ensure_orbits(tx, new_id, int(write_props["rank"]), parent_pair[0], parent_pair[1], actor)
                    fresh = _node_by_id(tx, new_id)
                    action = "created"
                    return _payload(tx, fresh[0], label)
                result = sess.execute_write(work)
            audit().record(action, actor=actor, label=label, entity_id=result["id"], key=key,
                           before=audit_before, after=result, batch=batch, request_id=request_id or None)
            return result
        except ConstraintError:
            if attempt == MAX_RETRY - 1:
                raise Conflict("并发写入冲突，请重试", code="conflict")
        except ClientError as exc:
            if "ConstraintValidationFailed" in str(exc) and attempt < MAX_RETRY - 1:
                continue
            raise
    raise Conflict("写入冲突，请重试", code="conflict")


def update_entity(ref: str, props: dict, actor: str = "web", request_id: str = "",
                  aliases_add=None, aliases_remove=None, parent: str | None = None) -> dict:
    """按 id/key/alias 更新；支持修改 rank 与 parent（同事务校验星级顺位）。"""
    if not isinstance(props, dict):
        raise GatewayError("properties 必须是对象")
    if "aliases" in props:
        raise GatewayError("别名请使用 aliases_add / aliases_remove（properties 中不允许 aliases）", status=400)
    if "server_name" in props:
        raise GatewayError("server_name 为只读派生字段，请通过 ORBITS 修改上级", status=400)
    if "host" in props:
        raise GatewayError("host 不是可写属性，请通过 parent/ORBITS 修改上级", status=400)
    with _session() as sess:
        def work(tx):
            found = _node(tx, ref)
            if found is None:
                raise GatewayError("节点不存在", status=404)
            node, label = found
            if label == "Core":
                if parent:
                    raise GatewayError("0级奇点（Core）是宇宙根节点，不能设置上级 parent", status=400)
                if "rank" in props and props["rank"] != 0:
                    raise GatewayError("0级奇点（Core）的星级固定为 0，不可修改", status=400)
            old = dict(node)
            merged = {
                item: old.get(item) for item in registry.PROP_TYPES[label]
                if old.get(item) is not None and item not in ("server_name",)
            }
            merged.update(props)
            merged.pop("aliases", None)
            cleaned = registry.validate_entity(label, merged)
            cleaned.pop("server_name", None)
            new_rank = int(cleaned["rank"]) if cleaned.get("rank") is not None else _node_rank(node, label)
            if label == "Core":
                cleaned["rank"] = 0
                new_rank = 0
            else:
                cleaned["rank"] = new_rank

            # 校验星级顺位：先改挂 parent（若传了），再检查当前上级与全部直属下级是否倒挂
            if label != "Core" and parent:
                p_node, p_label = _resolve_parent(tx, parent)
                _ensure_orbits(tx, node["id"], new_rank, p_node, p_label, actor, replace=True)
            elif label != "Core" and "rank" in props:
                cur_p = tx.run(
                    "MATCH (n:Entity {id:$id})-[:ORBITS]->(p:Entity) "
                    "RETURN p AS n, labels(p) AS labels LIMIT 1",
                    id=node["id"],
                ).single()
                if cur_p is not None:
                    p_node, p_label = _entity_from_rec(cur_p)
                    p_rank = _node_rank(p_node, p_label)
                    if p_rank > new_rank:
                        raise Conflict(
                            f"星级倒挂：当前上级 {p_node['id']}（rank={p_rank}）低于新星级（rank={new_rank}），"
                            "请同时传 parent 改挂到更高级节点（如 0 级奇点 Core）",
                            code="rank_conflict",
                        )
            if "rank" in props:
                bad_children = tx.run(
                    "MATCH (c:Entity)-[:ORBITS]->(n:Entity {id:$id}) "
                    "WHERE coalesce(c.rank, 4) < $new_rank "
                    "RETURN c.id AS id, c.rank AS rank LIMIT 5",
                    id=node["id"], new_rank=new_rank,
                ).data()
                if bad_children:
                    raise Conflict(
                        f"星级倒挂：存在比新星级（rank={new_rank}）更高的直属下级：{bad_children}",
                        code="rank_conflict",
                    )

            aliases = _apply_alias_changes(
                tx, old.get("aliases"), aliases_add, aliases_remove, exclude_id=node["id"]
            )
            registry.validate_alias_values(aliases)
            old_name = old.get("name")
            new_name = cleaned.get("name")
            if old_name and old_name != new_name and old_name not in aliases:
                _check_alias_available(tx, old_name, node["id"])
                aliases.append(old_name)
            tx.run(
                "MATCH (n:Entity {id:$id}) SET n += $props, n.aliases = $aliases, "
                "n.updated_at = datetime(), n.updated_by = $actor",
                id=node["id"], props=cleaned, aliases=aliases, actor=actor,
            ).consume()
            fresh = _node_by_id(tx, node["id"])
            return _payload(tx, fresh[0], label), _payload(tx, node, label)
        result, before = sess.execute_write(work)
    audit().record("update", actor=actor, label=result["label"], entity_id=result["id"], key=result["key"],
                   before=before, after=result, request_id=request_id or None)
    return result


def get_entity(ref: str) -> dict:
    with _session() as sess:
        def work(tx):
            found = _node(tx, ref)
            if found is None:
                raise GatewayError("节点不存在", status=404)
            node, label = found
            return _payload(tx, node, label)
        return sess.execute_read(work)


def similar_entities(label: str, text: str, limit: int = 10) -> dict:
    """相似条目检索（GET /api/v2/entities/similar）：用于记录型实体新建前的重复提示。

    基于 CONTAINS（name/summary/notes/aliases）；索引缺失时也可用，不返回 5xx。
    """
    registry.validate_label(label)
    keyword = str(text or "").strip().lower()
    limit = max(1, min(int(limit or 10), 50))
    if not keyword:
        return {"label": label, "items": [], "total": 0, "limit": limit}
    labels_literal = "[" + ", ".join("'" + item + "'" for item in ENTITY_LABELS) + "]"
    with _session() as sess:
        rows = sess.run(
            "MATCH (n:" + label + ") WHERE n:Entity AND n.deleted_at IS NULL AND ("
            "toLower(coalesce(n.name, '')) CONTAINS $q "
            "OR toLower(coalesce(n.summary, '')) CONTAINS $q "
            "OR toLower(coalesce(n.notes, '')) CONTAINS $q "
            "OR ANY(a IN coalesce(n.aliases, []) WHERE toLower(toString(a)) CONTAINS $q)) "
            "RETURN n.id AS id, n.key AS key, "
            "head([x IN labels(n) WHERE x IN " + labels_literal + "]) AS label, "
            "coalesce(n.name, n.id) AS name, n.status AS status, "
            "n.summary AS summary, n.aliases AS aliases "
            "ORDER BY coalesce(n.name, n.id) LIMIT $limit",
            q=keyword, limit=limit,
        ).data()
    items = [_clean(dict(row)) for row in rows]
    return {"label": label, "items": items, "total": len(items), "limit": limit}


# ---------------------------------------------------------------------------
# 关系写入（registry.RelType 驱动预检）
# ---------------------------------------------------------------------------


def _preflight_relation(tx, rule, src_node, src_label: str, dst_node, dst_label: str,
                        evidence: dict) -> None:
    rel = rule.name
    src_id, dst_id = src_node["id"], dst_node["id"]
    if rel == "ORBITS":
        src_rank = _node_rank(src_node, src_label)
        dst_rank = _node_rank(dst_node, dst_label)
        if dst_rank > src_rank:
            raise Conflict(
                f"ORBITS 星级倒挂：{src_label}（rank={src_rank}）不能围绕更低星级的 {dst_label}（rank={dst_rank}）",
                code="rank_conflict",
            )
    if rule.max_out is not None:
        rows = tx.run(
            "MATCH (a:Entity {id:$id})-[:`" + rel + "`]->(x:Entity) RETURN x.id AS id",
            id=src_id,
        ).data()
        targets = {row["id"] for row in rows} - {dst_id}
        if len(targets) >= rule.max_out:
            raise Conflict(
                f"{src_label} 已有 {rule.max_out} 条 {rel} 关系（目标：{sorted(targets)}），不能新增",
                code="cardinality_conflict",
            )
    if rule.max_in is not None:
        rows = tx.run(
            "MATCH (x:Entity)-[:`" + rel + "`]->(b:Entity {id:$id}) RETURN x.id AS id",
            id=dst_id,
        ).data()
        sources = {row["id"] for row in rows} - {src_id}
        exempt = bool(rule.exempt_field) and _truthy(dst_node.get(rule.exempt_field))
        if len(sources) >= rule.max_in and not exempt:
            raise Conflict(
                f"{dst_label} 已有 {rule.max_in} 条 {rel} 关系（来源：{sorted(sources)}），不能新增",
                code="cardinality_conflict",
            )
    if rule.acyclic:
        override = bool(rule.cycle_override) and _truthy(evidence.get(rule.cycle_override))
        if not override:
            row = tx.run(
                "MATCH p = shortestPath((b:Entity {id:$to})-[:`" + rel + "`*1..50]->(a:Entity {id:$from})) "
                "RETURN count(p) > 0 AS cycle",
                **{"from": src_id, "to": dst_id},
            ).single()
            if row is not None and row["cycle"]:
                hint = (f"（如允许成环请传 {rule.cycle_override}=true）" if rule.cycle_override else "")
                raise Conflict(f"{rel} 会形成环" + hint, code="cycle_conflict")


def create_relation(rel_type: str, from_ref: str, to_ref: str, evidence: dict | None = None,
                    actor: str = "web", batch: str = "") -> dict:
    rule = registry.RELATIONS.get(rel_type)
    if rule is None or not rule.generic_write:
        raise GatewayError("非法关系类型")
    evidence = evidence or {}
    if from_ref == to_ref:
        raise GatewayError("禁止自环")
    with _session() as sess:
        def work(tx):
            src = _node(tx, from_ref)
            dst = _node(tx, to_ref)
            if src is None or dst is None:
                raise GatewayError("节点不存在", status=404)
            src_node, src_label = src
            dst_node, dst_label = dst
            if src_node["id"] == dst_node["id"]:
                raise GatewayError("禁止自环")
            registry.validate_relation(rel_type, src_label, dst_label)
            _preflight_relation(tx, rule, src_node, src_label, dst_node, dst_label, evidence)
            props = {
                "source_type": evidence.get("source_type", "manual"),
                "quote": evidence.get("quote"),
                "start_line": evidence.get("start_line"),
                "heading_path": evidence.get("heading_path"),
                "quote_hash": evidence.get("quote_hash"),
                "confidence": evidence.get("confidence"),
                "verified": bool(evidence.get("verified", False)),
                "actor": actor,
                "updated_at": _now(),
            }
            tx.run(
                "MATCH (a:Entity {id:$from}), (b:Entity {id:$to}) "
                "MERGE (a)-[r:" + rel_type + "]->(b) "
                "ON CREATE SET r.created_at = datetime(), r.created_by = $actor "
                "SET r += $props",
                **{"from": src_node["id"], "to": dst_node["id"]}, props=props, actor=actor,
            ).consume()
            return {"type": rel_type, "from": src_node["id"], "to": dst_node["id"]}
        result = sess.execute_write(work)
    audit().record("relation.create", actor=actor, label=rel_type, entity_id=result["from"], key=result["to"],
                   after=result, batch=batch, rel_type=rel_type,
                   from_id=result["from"], to_id=result["to"])
    return result


def delete_relation(rel_type: str, from_ref: str, to_ref: str, actor: str = "web") -> dict:
    rule = registry.RELATIONS.get(rel_type)
    if rule is None or not rule.generic_write:
        raise GatewayError("非法关系类型")
    with _session() as sess:
        def work(tx):
            src = _node(tx, from_ref)
            dst = _node(tx, to_ref)
            if src is None or dst is None:
                raise GatewayError("节点不存在", status=404)
            edge = tx.run(
                "MATCH (a:Entity {id:$from})-[r:" + rel_type + "]->(b:Entity {id:$to}) "
                "RETURN properties(r) AS props, a.id AS from_id, b.id AS to_id LIMIT 1",
                **{"from": src[0]["id"], "to": dst[0]["id"]},
            ).single()
            if edge is None:
                raise GatewayError("关系不存在", status=404)
            tx.run(
                "MATCH (a:Entity {id:$from})-[r:" + rel_type + "]->(b:Entity {id:$to}) DELETE r",
                **{"from": src[0]["id"], "to": dst[0]["id"]},
            ).consume()
            snapshot = {
                "type": rel_type,
                "from_id": edge["from_id"],
                "to_id": edge["to_id"],
                "properties": dict(edge["props"] or {}),
            }
            return {"type": rel_type, "from": src[0]["id"], "to": dst[0]["id"], "deleted": 1,
                    "_snapshot": snapshot}
        result = sess.execute_write(work)
    snapshot = result.pop("_snapshot", {})
    audit().record("relation.delete", actor=actor, label=rel_type, entity_id=result["from"],
                   key=result["to"], before=snapshot, after=result, rel_type=rel_type,
                   from_id=result["from"], to_id=result["to"])
    return result


# ---------------------------------------------------------------------------
# 归档 / 恢复 / 合并
# ---------------------------------------------------------------------------


def archive_business(ref: str, cascade: bool = False, actor: str = "web",
                    reason: str = "") -> dict:
    """业务归档：把 status 置为 'archived'（仍是 :Entity，可检索）。

    与 archive_entity 严格区分：后者是「放入回收站」（退出 :Entity）。

    cascade=True 且目标是 Project 时，连带把它名下的 Issue（HAS_ISSUE）与
    Service（PART_OF）一并置为 archived——按用户口径「项目退役，问题与服务跟着退役」。
    取消归档不回滚子项：子项的原状态未留存，猜测恢复会写错，交给人工处理。
    """
    with _session() as sess:
        def work(tx):
            found = _node(tx, ref)
            if found is None:
                raise GatewayError("节点不存在", status=404)
            node, label = found
            if label == "Core":
                raise GatewayError("0级奇点（Core）不可归档", status=400)
            allowed = registry.STATUS_ENUMS.get(label) or ()
            if "archived" not in allowed:
                raise GatewayError(
                    f"{label} 的状态不支持归档（可选：{'、'.join(allowed) or '无'}）", status=400)

            tx.run(
                "MATCH (n:Entity {id:$id}) SET n.status = 'archived', "
                "n.updated_at = datetime(), n.updated_by = $actor",
                id=node["id"], actor=actor,
            ).consume()

            cascaded = {"issues": 0, "services": 0, "projects": 0, "servers": 0}
            if cascade:
                rows = tx.run(
                    "MATCH (root:Entity {id:$id})<-[:ORBITS*1..10]-(d:Entity) "
                    "WHERE coalesce(d.status,'') <> 'archived' AND NOT d:Core "
                    "SET d.status = 'archived', d.updated_at = datetime(), d.updated_by = $actor "
                    "RETURN labels(d) AS labels",
                    id=node["id"], actor=actor,
                ).data()
                for row in rows:
                    dl = _business_label(row.get("labels"))
                    if dl == "Issue":
                        cascaded["issues"] += 1
                    elif dl == "Service":
                        cascaded["services"] += 1
                    elif dl == "Project":
                        cascaded["projects"] += 1
                    elif dl == "Server":
                        cascaded["servers"] += 1
            return {"id": node["id"], "label": label, "status": "archived",
                    "cascade": bool(cascade), "cascaded": cascaded}

        result = sess.execute_write(work)

    audit().record("archive_business", actor=actor, label=result.get("label", ""),
                   entity_id=result["id"], after=result, key=reason)
    return result


def archive_entity(ref: str, actor: str = "web", reason: str = "", merged_into: str = "") -> dict:
    before_holder = {}
    with _session() as sess:
        def work(tx):
            found = _node(tx, ref)
            if found is None:
                raise GatewayError("节点不存在", status=404)
            node, label = found
            if label == "Core":
                raise GatewayError("0级奇点（Core）不可删除或放入回收站", status=400)
            before_holder["value"] = _payload(tx, node, label)
            before_holder["label"] = label
            before_holder["key"] = node.get("key")
            tx.run(
                "MATCH (n:Entity {id:$id}) SET n.archived_labels = $labels, n.archived_at = datetime(), "
                "n.archived_by = $actor, n.archive_reason = $reason, "
                "n.merged_into = CASE WHEN $merged = '' THEN null ELSE $merged END, "
                "n:Archived REMOVE n:Entity:" + label,
                id=node["id"], labels=[label], actor=actor, reason=reason, merged=merged_into,
            ).consume()
            return {"id": node["id"], "archived": True}
        result = sess.execute_write(work)
    audit().record("archive", actor=actor, label=before_holder.get("label", ""),
                   entity_id=result["id"], key=before_holder.get("key") or "",
                   before=before_holder.get("value"), after=result, batch="")
    return result


def restore_entity(entity_id: str, actor: str = "web") -> dict:
    meta = {}
    with _session() as sess:
        def work(tx):
            found = resolve_entity(tx, entity_id, scope=ARCHIVED)
            if found is None:
                raise GatewayError("归档节点不存在", status=404)
            node, label = found
            meta["label"] = label
            meta["key"] = node.get("key")
            conflict = tx.run(
                "MATCH (n:Entity {key:$key}) RETURN count(*) AS c", key=node.get("key")
            ).single()
            if conflict and conflict["c"]:
                raise Conflict("key 已被活跃节点占用，不能直接恢复", code="key_conflict")
            # 恢复时丢弃与活跃实体冲突的别名（合并牺牲者等场景），保证 H11b
            kept_aliases = []
            for alias in (node.get("aliases") or []):
                if not isinstance(alias, str) or not alias:
                    continue
                holder = _alias_holder(tx, alias)
                if holder is None:
                    kept_aliases.append(alias)
            tx.run(
                "MATCH (n:Archived {id:$id}) SET n:Entity:" + label +
                " REMOVE n:Archived SET n.archived_at = null, n.archived_by = null, "
                "n.archived_labels = null, n.updated_at = datetime(), n.aliases = $aliases",
                id=node["id"], aliases=kept_aliases,
            ).consume()
            return {"id": node["id"], "restored": True}
        result = sess.execute_write(work)
    audit().record("restore", actor=actor, label=meta.get("label", ""),
                   entity_id=result["id"], key=meta.get("key") or "", after=result)
    return result


def _merge_preflight(tx, label: str, sid: str, vid: str) -> None:
    """合并前按 registry.RelType 预检：合并后 out/in 基数不得超限。"""
    for rule in registry.RELATIONS.values():
        if rule.name == "HAS_ASSET" or (rule.max_out is None and rule.max_in is None):
            continue
        if rule.max_out is not None:
            targets: set[str] = set()
            for node_id in (sid, vid):
                rows = tx.run(
                    "MATCH (x:Entity {id:$id})-[:`" + rule.name + "`]->(y:Entity) "
                    "RETURN y.id AS id",
                    id=node_id,
                ).data()
                targets |= {row["id"] for row in rows}
            targets -= {sid, vid}
            if len(targets) > rule.max_out:
                raise Conflict(
                    f"{label} 合并后 {rule.name} 会有 {len(targets)} 条（上限 {rule.max_out}），请先处理",
                    code="cardinality_conflict",
                )
        if rule.max_in is not None:
            sources: set[str] = set()
            for node_id in (sid, vid):
                rows = tx.run(
                    "MATCH (y:Entity)-[:`" + rule.name + "`]->(x:Entity {id:$id}) "
                    "RETURN y.id AS id",
                    id=node_id,
                ).data()
                sources |= {row["id"] for row in rows}
            sources -= {sid, vid}
            exempt = False
            if rule.exempt_field:
                row = tx.run(
                    "MATCH (n:Entity {id:$id}) RETURN n[$field] AS value",
                    id=sid, field=rule.exempt_field,
                ).single()
                exempt = row is not None and _truthy(row["value"])
            if len(sources) > rule.max_in and not exempt:
                raise Conflict(
                    f"{label} 合并后 {rule.name} 会有 {len(sources)} 条（上限 {rule.max_in}），请先处理",
                    code="cardinality_conflict",
                )


def merge_entities(survivor_ref: str, victim_ref: str, actor: str = "migration",
                   canonical_key: str = "", canonical_name: str = "") -> dict:
    if survivor_ref == victim_ref:
        raise GatewayError("不能合并自身")
    moved = 0
    dropped = 0
    with _session() as sess:
        def work(tx):
            nonlocal moved, dropped
            s = _node(tx, survivor_ref)
            v = _node(tx, victim_ref)
            if s is None or v is None:
                raise GatewayError("节点不存在", status=404)
            sn, sl = s
            vn, vl = v
            if sl == "Core" or vl == "Core":
                raise GatewayError("0级奇点（Core）不可参与合并", status=400)
            if sl != vl:
                raise GatewayError(f"只能合并同类型实体：{sl} vs {vl}")
            sid, vid = sn["id"], vn["id"]
            if sid == vid:
                raise GatewayError("不能合并自身")
            if canonical_key:
                if not canonical_key.startswith(identity.KEY_PREFIX[vl] + ":"):
                    raise GatewayError("canonical_key 前缀与类型不匹配")
                conflict = tx.run(
                    "MATCH (n:Entity {key:$key}) WHERE n.id <> $sid RETURN n.id AS id LIMIT 1",
                    key=canonical_key, sid=sid,
                ).single()
                if conflict is not None:
                    raise Conflict("canonical_key 已被占用：" + str(conflict["id"]),
                                   code="canonical_key_conflict")
            _merge_preflight(tx, vl, sid, vid)
            # 证据：把 victim 的 DEFINED_IN->Evidence 迁给 survivor；按 content 去重。
            ev_rows = tx.run(
                "MATCH (v:Entity {id:$vid})-[r:DEFINED_IN]->(ev:Evidence) "
                "RETURN ev.id AS evid, ev.content AS content, properties(r) AS props",
                vid=vid,
            ).data()
            for row in ev_rows:
                existing = tx.run(
                    "MATCH (s:Entity {id:$sid})-[:DEFINED_IN]->(cur:Evidence {content:$content}) "
                    "RETURN cur.id AS evid LIMIT 1",
                    sid=sid, content=row.get("content"),
                ).single()
                if existing is not None:
                    tx.run(
                        "MATCH (s:Entity {id:$sid})-[r:DEFINED_IN]->(cur:Evidence {id:$curid}) "
                        "SET r.confidence = coalesce(r.confidence, $conf), r.updated_at = datetime()",
                        sid=sid, curid=existing["evid"], conf=(row.get("props") or {}).get("confidence"),
                    ).consume()
                    tx.run(
                        "MATCH (v:Entity {id:$vid})-[:DEFINED_IN]->(ev:Evidence {id:$evid}) "
                        "DETACH DELETE ev",
                        vid=vid, evid=row["evid"],
                    ).consume()
                    dropped += 1
                else:
                    tx.run(
                        "MATCH (v:Entity {id:$vid})-[r:DEFINED_IN]->(ev:Evidence {id:$evid}), "
                        "(s:Entity {id:$sid}) "
                        "CREATE (s)-[nr:DEFINED_IN]->(ev) SET nr = $props DELETE r",
                        vid=vid, evid=row["evid"], sid=sid, props=row.get("props") or {},
                    ).consume()
                    moved += 1
            for rel in REL_TYPES:
                if rel == "DEFINED_IN":
                    continue
                if rel == "HAS_ASSET":
                    out_query = (
                        "MATCH (v:Entity {id:$vid})-[r:HAS_ASSET]->(x:Asset) "
                        "WHERE x.id <> $sid RETURN x.id AS xid, properties(r) AS props"
                    )
                    out_match = "MATCH (s:Entity {id:$sid}), (x:Asset {id:$xid})"
                    in_query = None
                else:
                    out_query = (
                        "MATCH (v:Entity {id:$vid})-[r:" + rel + "]->(x:Entity) "
                        "WHERE x.id <> $sid RETURN x.id AS xid, properties(r) AS props"
                    )
                    out_match = "MATCH (s:Entity {id:$sid}), (x:Entity {id:$xid})"
                    in_query = (
                        "MATCH (x:Entity)-[r:" + rel + "]->(v:Entity {id:$vid}) "
                        "WHERE x.id <> $sid RETURN x.id AS xid, properties(r) AS props"
                    )
                out_rows = tx.run(out_query, vid=vid, sid=sid).data()
                for row in out_rows:
                    tx.run(
                        out_match + " MERGE (s)-[r:" + rel + "]->(x) "
                        "ON CREATE SET r = $props ON MATCH SET r.confidence = coalesce(r.confidence, $conf) "
                        "SET r.updated_at = datetime()",
                        sid=sid, xid=row["xid"], props=row["props"], conf=row["props"].get("confidence"),
                    ).consume()
                    moved += 1
                if in_query is None:
                    continue
                in_rows = tx.run(in_query, vid=vid, sid=sid).data()
                for row in in_rows:
                    tx.run(
                        "MATCH (x:Entity {id:$xid}), (s:Entity {id:$sid}) "
                        "MERGE (x)-[r:" + rel + "]->(s) "
                        "ON CREATE SET r = $props ON MATCH SET r.confidence = coalesce(r.confidence, $conf) "
                        "SET r.updated_at = datetime()",
                        sid=sid, xid=row["xid"], props=row["props"], conf=row["props"].get("confidence"),
                    ).consume()
                    moved += 1
            # 清理 victim 两端剩余边（含 inbound；移动后的副本在 survivor 上，不受影响）
            dropped += tx.run("MATCH (v:Entity {id:$vid})-[r]->() DELETE r RETURN count(*) AS c", vid=vid).single()["c"]
            dropped += tx.run("MATCH (v:Entity {id:$vid})<-[r]-() DELETE r RETURN count(*) AS c", vid=vid).single()["c"]
            # 归档 victim
            tx.run(
                "MATCH (v:Entity {id:$vid}) SET v.archived_labels = $labels, v.archived_at = datetime(), "
                "v.archived_by = $actor, v.merged_into = $sid, v:Archived REMOVE v:Entity:" + vl,
                vid=vid, labels=[vl], actor=actor, sid=sid,
            ).consume()
            # victim aliases 全部去重迁到 survivor（含 key/id/显示名）
            aliases = [item for item in (sn.get("aliases") or []) if isinstance(item, str)]
            for item in list(vn.get("aliases") or []) + [vn.get("key"), vn.get("id"), vn.get("name")]:
                if item and isinstance(item, str) and item not in aliases:
                    aliases.append(item)
            sets = {"aliases": aliases}
            if canonical_key:
                sets["key"] = canonical_key
            if canonical_name:
                sets["name"] = canonical_name
            tx.run("MATCH (s:Entity {id:$sid}) SET s += $sets, s.updated_at = datetime()", sid=sid, sets=sets).consume()
            return {"survivor": sid, "victim": vid, "moved": moved, "dropped": dropped}
        result = sess.execute_write(work)
    audit().record("merge", actor=actor, entity_id=result["survivor"], key=result["victim"], after=result)
    return result


def list_archived(label: str = "", limit: int = 200, offset: int = 0) -> dict:
    """回收站列表：:Archived 且排除合并牺牲者（merged_into）。

    注意：归档节点可能来自已下线的类型（如 2026-12-10 下线的 Solution），
    它们的 archived_labels 里仍是旧标签。这里**不再按当前 ENTITY_LABELS 过滤**，
    否则这些节点会显示成空类型、也无法按类型筛选。
    """
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    where = (
        "MATCH (n:Archived) WHERE coalesce(n.merged_into,'') = '' "
        "AND ($label = '' OR $label IN coalesce(n.archived_labels,[]))"
    )
    with _session() as sess:
        total = sess.run(where + " RETURN count(n) AS total", label=label).single()["total"]
        rows = sess.run(
            where +
            " RETURN n.id AS id, n.key AS key, "
            "n.archived_labels AS labels, coalesce(n.name,n.id,n.key) AS name, "
            "n.summary AS summary, n.status AS status, toString(n.archived_at) AS archived_at, "
            "n.archived_by AS archived_by, n.archive_reason AS archive_reason "
            "ORDER BY coalesce(n.archived_at, datetime()) DESC SKIP $offset LIMIT $limit",
            label=label, offset=offset, limit=limit,
        ).data()
    items = []
    for row in rows:
        # 原始标签优先；兼容历史上未写 archived_labels 的节点（从 key 前缀兜底）
        labels = [str(x) for x in (row["labels"] or []) if x]
        if not labels:
            key = str(row.get("key") or "")
            if ":" in key:
                labels = [key.split(":", 1)[0].capitalize()]
        items.append({
            "id": row["id"],
            "key": row["key"],
            "label": labels[0] if labels else "",
            "name": row["name"],
            "summary": row["summary"],
            "status": row["status"],
            "deleted_at": row["archived_at"],
            "deleted_by": row["archived_by"],
            "reason": row.get("archive_reason"),
        })
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


# 回收站按类型清空时允许的归档标签（含已下线类型的遗留标签）
ARCHIVED_LABELS = ("Server", "Service", "Project", "Issue", "Solution")


def purge_archived(ids: list[str] | None = None, label: str = "",
                   confirm: bool = False, actor: str = "web") -> dict:
    """永久删除回收站节点（DETACH DELETE，不可恢复）。

    三种取法互斥优先级：ids > label > 全部。
    - ids：只删指定节点（仍要求它们已在回收站，避免误删活跃实体）
    - label：按归档标签批量删（如清空所有 Solution）
    - 都不传：清空整个回收站
    写审计 trash.purge；返回删除数量与样例 id（便于事后核对快照）。
    """
    if not confirm:
        raise GatewayError("永久删除需要 confirm=true（不可恢复）", status=400)

    cleaned = [str(item).strip() for item in (ids or []) if str(item).strip()]
    # ids 与 label 互斥：给了 ids 就只按 ids 删，label 不参与（也不校验）
    if not cleaned and label:
        label = label.strip()
        if label not in ARCHIVED_LABELS:
            raise GatewayError(
                "非法归档类型：" + label + "（可选：" + "、".join(ARCHIVED_LABELS) + "）", status=400)

    # 批量删除只作用于「回收站列表里看得见」的节点：排除合并墓碑（merged_into 非空）。
    # 这些墓碑是 merge 的内部记账，不在列表里显示；误删会让历史引用的解析失效，
    # 且会让「清空回收站」的实际删除数大于用户看到的条数。
    # 只有显式给 ids 时才允许删墓碑（调用方明确指名）。
    if cleaned:
        matcher = "MATCH (n:Archived) WHERE n.id IN $refs"
        params: dict = {"refs": cleaned}
    elif label:
        matcher = (
            "MATCH (n:Archived) WHERE coalesce(n.merged_into,'') = '' "
            "AND $label IN coalesce(n.archived_labels,[])"
        )
        params = {"label": label}
    else:
        matcher = "MATCH (n:Archived) WHERE coalesce(n.merged_into,'') = ''"
        params = {}

    with _session() as sess:
        def work(tx):
            sample = [row["id"] for row in tx.run(
                matcher + " RETURN n.id AS id LIMIT 50", **params).data()]
            count = tx.run(matcher + " RETURN count(n) AS c", **params).single()["c"]
            evidence_deleted = 0
            if count:
                # 先清掉挂在待删实体上的 :Evidence，避免回收站清空后留下孤儿证据。
                ev_ids = tx.run(
                    matcher + " OPTIONAL MATCH (n)-[:DEFINED_IN]->(ev:Evidence) "
                    "RETURN [x IN collect(DISTINCT ev) WHERE x IS NOT NULL | x.id] AS ids",
                    **params,
                ).single()["ids"]
                if ev_ids:
                    tx.run("MATCH (ev:Evidence) WHERE ev.id IN $ids DETACH DELETE ev", ids=ev_ids).consume()
                    evidence_deleted = len(ev_ids)
                # DETACH DELETE 连带清掉其余关系，避免留下悬空关系。
                tx.run(matcher + " DETACH DELETE n", **params).consume()
            return {"deleted": int(count), "sample_ids": sample, "evidence_deleted": evidence_deleted}

        result = sess.execute_write(work)

    audit().record("trash.purge", actor=actor, label=label or "(all)",
                   after={"deleted": result["deleted"], "evidence_deleted": result["evidence_deleted"],
                          "ids": cleaned or label or "ALL"},
                   key=(cleaned[0] if len(cleaned) == 1 else ""))
    return {
        "deleted": result["deleted"],
        "label": label,
        "requested_ids": len(cleaned),
        "sample_ids": result["sample_ids"],
        "evidence_deleted": result["evidence_deleted"],
    }


# ---------------------------------------------------------------------------
# 证据 / Section
# ---------------------------------------------------------------------------


def create_entity_section(entity_ref: str, heading: str, text: str, actor: str = "web") -> dict:
    ent = get_entity(entity_ref)
    section = create_section("web/notes.md", heading, text, actor=actor)
    if (text or "").strip():
        add_evidence(ent["id"], section["id"],
                     {"source_type": "manual", "quote": text[:300]}, actor=actor)
    return {"section_id": section["id"], "key": section["key"]}


def add_evidence(entity_ref: str, section_ref: str, evidence: dict | None = None,
                 actor: str = "web") -> dict:
    """实体挂证据：从 Section 读取正文写入独立 :Evidence，再连 DEFINED_IN。

    - Evidence 只保存 id/content，不写任何来源字段；Section 仅作为内容来源；
    - 同实体同 content 只保留一个 Evidence（重复挂载会刷新边元数据）；
    - Section/Document 删除不影响该副本。
    """
    evidence = evidence or {}
    with _session() as sess:
        def work(tx):
            ent = _node(tx, entity_ref)
            if ent is None:
                raise GatewayError("实体不存在", status=404)
            node, _label = ent
            sec = resolve_section(tx, section_ref, include_archived=True)
            if sec is None:
                raise GatewayError("Section 不存在", status=404)
            if not (sec.get("text") or "").strip():
                raise GatewayError("DEFINED_IN 必须指向有正文的 Section")
            quote = evidence.get("quote")
            quote_hash = evidence.get("quote_hash")
            if quote and not quote_hash:
                quote_hash = hashlib.sha256(str(quote).encode("utf-8")).hexdigest()[:16]
            props = {
                "source_type": evidence.get("source_type", "manual"),
                "quote": quote,
                "quote_hash": quote_hash,
                "confidence": evidence.get("confidence"),
                "verified": bool(evidence.get("verified", False)),
                "actor": actor,
                "updated_at": _now(),
            }
            new_id = identity.new_id("Evidence")
            rec = tx.run(
                "MATCH (e:Entity {id:$eid}), (s:Section {id:$sid}) "
                "MERGE (e)-[r:DEFINED_IN]->(ev:Evidence {content:$content}) "
                "ON CREATE SET ev.id = $evid, r.created_at = datetime() "
                "SET r += $props "
                "RETURN ev.id AS evidence_id",
                eid=node["id"], sid=sec["id"], props=props, evid=new_id,
                content=sec.get("text") or "",
            ).single()
            return {"entity": node["id"], "section": sec["id"], "key": sec.get("key"),
                    "evidence": rec["evidence_id"] if rec else new_id}
        result = sess.execute_write(work)
    audit().record("evidence.add", actor=actor, label="DEFINED_IN", entity_id=result["entity"],
                   key=result["section"], after=result)
    return result


def create_section(doc_path: str, heading: str, text: str, title: str = "工作台手记",
                   actor: str = "web", anchor: str = "", order: int | None = None,
                   heading_path: str | None = None, sync: dict | None = None) -> dict:
    """在指定/白名单文档下新建 Section；key 与导入算法一致。

    v3：任何新建都写 source_hash=hash_text(text)；传 sync 时校验 sync.new_hash 与正文一致。
    """
    if not heading.strip():
        raise GatewayError("heading 不能为空")
    if len(heading) > 200:
        raise GatewayError("heading 超长（最多 200）")
    if anchor and len(anchor) > SECTION_ANCHOR_MAX:
        raise GatewayError(f"anchor 超长（最多 {SECTION_ANCHOR_MAX}）")
    if heading_path is not None:
        heading_path = heading_path.strip()
        if not heading_path:
            heading_path = None
        elif len(heading_path) > SECTION_HEADING_PATH_MAX:
            raise GatewayError(f"heading_path 超长（最多 {SECTION_HEADING_PATH_MAX}）")
    if order is not None:
        if isinstance(order, bool) or not isinstance(order, int):
            raise GatewayError("order 必须是整数")
        if order < 0:
            raise GatewayError("order 不能为负")
    if sync is not None and not isinstance(sync, dict):
        raise GatewayError("sync 必须是对象")
    doc_path = _validate_doc_path(doc_path, strict_whitelist=False)
    _check_text(text or "")
    source_hash = texthash.hash_text(text or "")
    if sync is not None:
        expected = sync.get("new_hash")
        if expected and expected != source_hash:
            raise GatewayError("sync.new_hash 与正文不一致", status=400, code="sync_hash_mismatch")
    with _session() as sess:
        def work(tx):
            existing = _document_by_path(tx, doc_path)
            if existing is not None:
                doc = {"id": existing["id"], "path": doc_path}
            else:
                # Document 不存在：仅允许白名单前缀，按 M3 规则自动创建
                _validate_doc_path(doc_path, strict_whitelist=True)
                doc = _create_document(tx, doc_path, title, actor)
            if order is None:
                order_row = tx.run(
                    "MATCH (d:Document {id:$did})-[:HAS_SECTION]->(s:Section) "
                    "RETURN coalesce(max(s.order), -1) AS last", did=doc["id"],
                ).single()
                section_order = int(order_row["last"]) + 1
            else:
                section_order = int(order)
            ordinal = 1
            section_id = identity.new_id("Section")
            section_key = ""
            for _ in range(10):
                section_key = f"section:{doc_path}#{heading}#{ordinal}"
                exists = tx.run("MATCH (s:Section {key:$key}) RETURN s.id AS id", key=section_key).single()
                if exists is None:
                    break
                ordinal += 1
            else:
                raise Conflict("同名 Section 过多，无法生成 key", code="key_conflict")
            tx.run(
                "MATCH (d:Document {id:$did}) CREATE (s:Section) "
                "SET s.id=$id, s.key=$key, s.path=$path, s.heading=$heading, s.heading_path=$heading_path, "
                "s.level=2, s.order=$order, s.text=$text, s.source_hash=$source_hash, s.anchor=$anchor, "
                "s.start_line=null, s.truncated=false, s.redacted=false, s.redacted_lines=0, "
                "s.edit_version=1, s.created_at=datetime(), s.updated_at=datetime(), s.created_by=$actor "
                "CREATE (d)-[:HAS_SECTION]->(s)",
                did=doc["id"], id=section_id, key=section_key, path=doc_path, heading=heading,
                heading_path=(heading_path or heading), order=section_order, text=text,
                source_hash=source_hash, anchor=(anchor or None), actor=actor,
            ).consume()
            last = tx.run(
                "MATCH (d:Document {id:$did})-[:HAS_SECTION]->(s:Section) WHERE s.id <> $sid "
                "WITH s ORDER BY s.order DESC LIMIT 1 RETURN s.id AS id", did=doc["id"], sid=section_id,
            ).single()
            if last is not None:
                tx.run("MATCH (a:Section {id:$a}), (b:Section {id:$b}) MERGE (a)-[:NEXT]->(b)",
                       a=last["id"], b=section_id).consume()
            tx.run("MATCH (d:Document {id:$did}) SET d.section_count = coalesce(d.section_count,0)+1, "
                   "d.updated_at=datetime()", did=doc["id"]).consume()
            return {"id": section_id, "key": section_key, "document": doc["id"], "order": section_order,
                    "source_hash": source_hash}
        result = sess.execute_write(work)
    audit().record("section.create", actor=actor, label="Section", entity_id=result["id"],
                   key=result["key"], after=result)
    return result


def update_section(section_ref: str, text: str, rev: int | None = None, actor: str = "web",
                   heading: str | None = None, heading_path: str | None = None,
                   order: int | None = None, anchor: str | None = None,
                   aliases: list[str] | None = None, sync: dict | None = None,
                   file_write: bool = False) -> dict:
    """编辑 Section 正文 + 元数据（v3：sync 哈希协议 + file_managed / sync_conflict）。

    - text + rev 乐观锁语义保持不变；
    - 文档 managed_by='file' 且 file_write=False -> 409 file_managed；
    - file_write=True 必须带 sync{base_hash,new_hash}：base_hash 与当前 source_hash
      （缺省时用当前正文 hash）不符且未传 override=true -> 409 sync_conflict；
    - 成功后写 s.source_hash=new_hash。
    """
    _check_text(text or "")
    if heading is not None:
        heading = heading.strip()
        if not heading:
            raise GatewayError("heading 不能为空")
        if len(heading) > 200:
            raise GatewayError("heading 超长（最多 200）")
    if heading_path is not None and len(heading_path) > SECTION_HEADING_PATH_MAX:
        raise GatewayError(f"heading_path 超长（最多 {SECTION_HEADING_PATH_MAX}）")
    if order is not None:
        if isinstance(order, bool) or not isinstance(order, int):
            raise GatewayError("order 必须是整数")
        if order < 0:
            raise GatewayError("order 不能为负")
    if anchor is not None and len(anchor) > SECTION_ANCHOR_MAX:
        raise GatewayError(f"anchor 超长（最多 {SECTION_ANCHOR_MAX}）")
    if aliases is not None:
        aliases = _validate_section_aliases(aliases)
    if sync is not None and not isinstance(sync, dict):
        raise GatewayError("sync 必须是对象")
    new_hash = texthash.hash_text(text or "")
    if sync is not None:
        expected = sync.get("new_hash")
        if expected and expected != new_hash:
            raise GatewayError("sync.new_hash 与正文不一致", status=400, code="sync_hash_mismatch")
    with _session() as sess:
        def work(tx):
            sec = resolve_section(tx, section_ref, include_archived=True)
            if sec is None:
                raise GatewayError("Section 不存在", status=404)
            doc_row = tx.run(
                "MATCH (d:Document)-[:HAS_SECTION]->(s:Section {id:$sid}) "
                "RETURN d.path AS path, d.managed_by AS managed_by LIMIT 1",
                sid=sec["id"],
            ).single()
            doc_path = (doc_row["path"] if doc_row is not None else "") or ""
            managed_by = ((doc_row["managed_by"] if doc_row is not None else "") or
                          _default_managed_by(doc_path))
            if managed_by == "file":
                if not file_write:
                    raise Conflict("文档由文件管理，网页端禁止编辑（可用同步通道）", code="file_managed")
                if not sync:
                    raise Conflict("文档由文件管理，写入必须携带 sync{base_hash,new_hash}", code="file_managed")
                stored_hash = sec.get("source_hash") or texthash.hash_text(sec.get("text") or "")
                base_hash = sync.get("base_hash")
                override = _truthy(sync.get("override"))
                if base_hash and base_hash != stored_hash and not override:
                    raise Conflict("文档内容已被修改（sync_conflict），请重新同步或传 override=true",
                                   code="sync_conflict")
            current = int(sec.get("edit_version") or 1)
            if rev is not None and int(rev) != current:
                raise Conflict(f"版本冲突：当前 rev={current}", code="rev_conflict")
            try:
                revisions.save_revision(sec["id"], sec.get("text") or "")
            except Exception as exc:  # noqa: BLE001
                raise GatewayError("修订备份失败：" + str(exc), status=500)
            set_parts = ["s.text=$text", "s.edit_version=$rev + 1", "s.source_hash=$source_hash",
                         "s.updated_at=datetime()", "s.edited_by=$actor"]
            params = {"id": sec["id"], "text": text, "actor": actor, "rev": current,
                      "source_hash": new_hash}
            if heading is not None:
                set_parts.append("s.heading=$heading")
                set_parts.append("s.heading_path=$heading_path")
                params["heading"] = heading
                params["heading_path"] = heading_path if heading_path is not None else heading
            elif heading_path is not None:
                set_parts.append("s.heading_path=$heading_path")
                params["heading_path"] = heading_path
            if order is not None:
                set_parts.append("s.order=$order")
                params["order"] = order
            if anchor is not None:
                set_parts.append("s.anchor=$anchor")
                params["anchor"] = anchor or None
            if aliases is not None:
                set_parts.append("s.aliases=$aliases")
                params["aliases"] = aliases
            written = tx.run(
                "MATCH (s:Section {id:$id}) WHERE coalesce(s.edit_version,1) = $rev "
                "SET " + ", ".join(set_parts) + " RETURN s.edit_version AS rev",
                **params,
            ).single()
            if written is None:
                raise Conflict("版本冲突：并发修改", code="rev_conflict")
            return {"id": sec["id"], "key": sec.get("key"), "rev": int(written["rev"]),
                    "source_hash": new_hash}
        result = sess.execute_write(work)
    audit().record("section.update", actor=actor, label="Section", entity_id=result["id"],
                   key=result["key"], after=result)
    return result


def archive_section(section_ref: str, actor: str = "web", reason: str = "") -> dict:
    """Section 软归档：只写 archived_at/by/reason，不打 :Archived 标签。"""
    with _session() as sess:
        def work(tx):
            section = _section(tx, section_ref, include_archived=True)
            if section is None:
                raise GatewayError("Section 不存在", status=404)
            if section.get("archived_at") is not None:
                raise Conflict("Section 已归档", code="already_archived")
            before = {
                "id": section.get("id"),
                "key": section.get("key"),
                "heading": section.get("heading"),
                "heading_path": section.get("heading_path"),
                "order": section.get("order"),
                "anchor": section.get("anchor"),
            }
            tx.run(
                "MATCH (s:Section {id:$id}) SET s.archived_at=datetime(), "
                "s.archived_by=$actor, s.archived_reason=$reason, s.updated_at=datetime()",
                id=section["id"], actor=actor, reason=reason or "",
            ).consume()
            return ({"id": section["id"], "key": section.get("key"), "archived": True}, before)
        (result, before) = sess.execute_write(work)
    audit().record("section.archive", actor=actor, label="Section", entity_id=result["id"],
                   key=result["key"], before=before, after=result)
    return result


def restore_section(section_ref: str, actor: str = "web") -> dict:
    """恢复软归档 Section：清 archived_at/by/reason（标签未变）。"""
    with _session() as sess:
        def work(tx):
            section = _section(tx, section_ref, include_archived=True)
            if section is None:
                raise GatewayError("Section 不存在", status=404)
            if section.get("archived_at") is None:
                raise Conflict("Section 未归档", code="not_archived")
            before = {
                "id": section.get("id"),
                "key": section.get("key"),
                "archived_at": _iso(section.get("archived_at")),
                "archived_by": section.get("archived_by"),
            }
            tx.run(
                "MATCH (s:Section {id:$id}) SET s.archived_at=null, s.archived_by=null, "
                "s.archived_reason=null, s.updated_at=datetime()",
                id=section["id"],
            ).consume()
            return ({"id": section["id"], "key": section.get("key"), "restored": True}, before)
        (result, before) = sess.execute_write(work)
    audit().record("section.restore", actor=actor, label="Section", entity_id=result["id"],
                   key=result["key"], before=before, after=result)
    return result


# ---------------------------------------------------------------------------
# 附件
# ---------------------------------------------------------------------------


def _clean_asset_path(path: str) -> str:
    value = str(path or "").strip().lstrip("/")
    if not value.startswith("attachments/"):
        raise GatewayError("附件路径必须以 attachments/ 开头")
    norm = os.path.normpath(value).replace(os.sep, "/")
    if norm.startswith(("..", "/")) or "/../" in norm:
        raise GatewayError("非法附件路径")
    return norm


def _asset_payload(asset) -> dict:
    data = dict(asset)
    data["display_path"] = HOST_BASE.rstrip("/") + "/" + data.get("path", "")
    data["name"] = data.get("original_name") or data.get("title") or data.get("path")
    return _clean(data)


def add_asset(entity_ref: str, path: str, sha256: str, size: int, mime: str = "",
              original_name: str = "", title: str = "", actor: str = "web") -> dict:
    rel_path = _clean_asset_path(path)
    abs_path = os.path.join(ATTACHMENTS_DIR, rel_path[len("attachments/"):])
    real_root = os.path.realpath(ATTACHMENTS_DIR)
    real_file = os.path.realpath(abs_path)
    if os.path.commonpath([real_root, real_file]) != real_root:
        raise GatewayError("非法附件路径")
    if not os.path.isfile(real_file):
        raise GatewayError("附件文件不存在：" + rel_path)
    actual_size = os.path.getsize(real_file)
    if size and int(size) != actual_size:
        raise GatewayError("附件大小不一致")
    with _session() as sess:
        def work(tx):
            ent = _node(tx, entity_ref)
            if ent is None:
                raise GatewayError("实体不存在", status=404)
            node, _label = ent
            found = tx.run("MATCH (a:Asset {path:$path}) RETURN a.id AS id", path=rel_path).single()
            asset_id = found["id"] if found else identity.new_id("Asset")
            tx.run(
                "MERGE (a:Asset {path:$path}) SET a.id = coalesce(a.id, $id), a.path = $path, "
                "a.sha256 = $sha, a.size = $size, a.mime = $mime, a.original_name = $original_name, "
                "a.title = $title, a.updated_at = datetime(), a.updated_by = $actor, "
                "a.created_at = coalesce(a.created_at, datetime()), a.created_by = coalesce(a.created_by, $actor)",
                path=rel_path, id=asset_id, sha=sha256, size=actual_size, mime=mime or "",
                original_name=original_name or title or os.path.basename(rel_path), title=title or original_name or "",
                actor=actor,
            ).consume()
            tx.run(
                "MATCH (e:Entity {id:$eid}), (a:Asset {path:$path}) MERGE (e)-[r:HAS_ASSET]->(a) "
                "ON CREATE SET r.created_at = datetime(), r.created_by = $actor "
                "SET r.updated_at = datetime()",
                eid=node["id"], path=rel_path, actor=actor,
            ).consume()
            asset = tx.run("MATCH (a:Asset {path:$path}) RETURN a", path=rel_path).single()["a"]
            return _asset_payload(asset)
        result = sess.execute_write(work)
    audit().record("asset.add", actor=actor, label="HAS_ASSET", entity_id=result.get("id", ""),
                   key=result.get("path", ""), after=result)
    return result


def list_assets(entity_ref: str) -> dict:
    with _session() as sess:
        def work(tx):
            ent = _node(tx, entity_ref)
            if ent is None:
                raise GatewayError("实体不存在", status=404)
            rows = tx.run(
                "MATCH (e:Entity {id:$eid})-[:HAS_ASSET]->(a:Asset) "
                "WHERE a.deleted_at IS NULL RETURN a ORDER BY a.created_at DESC",
                eid=ent[0]["id"],
            ).data()
            return {"items": [_asset_payload(row["a"]) for row in rows]}
        return sess.execute_read(work)


def remove_asset(entity_ref: str, asset_ref: str, actor: str = "web") -> dict:
    with _session() as sess:
        def work(tx):
            ent = _node(tx, entity_ref)
            if ent is None:
                raise GatewayError("实体不存在", status=404)
            asset = tx.run(
                "MATCH (a:Asset) WHERE a.id = $ref OR a.path = $ref RETURN a.id AS id, a.path AS path LIMIT 1",
                ref=asset_ref,
            ).single()
            if asset is None:
                raise GatewayError("附件不存在", status=404)
            rec = tx.run(
                "MATCH (e:Entity {id:$eid})-[r:HAS_ASSET]->(a:Asset {id:$aid}) DELETE r RETURN count(*) AS c",
                eid=ent[0]["id"], aid=asset["id"],
            ).single()
            if not rec or not rec["c"]:
                raise GatewayError("该实体未挂此附件", status=404)
            remaining = tx.run(
                "MATCH (a:Asset {id:$aid})<-[r:HAS_ASSET]-() RETURN count(r) AS c",
                aid=asset["id"],
            ).single()
            if remaining and not remaining["c"]:
                tx.run("MATCH (a:Asset {id:$aid}) DETACH DELETE a", aid=asset["id"]).consume()
            return {"entity": ent[0]["id"], "asset": asset["id"], "path": asset["path"]}
        result = sess.execute_write(work)
    audit().record("asset.remove", actor=actor, label="HAS_ASSET", entity_id=result["entity"],
                   key=result["path"], after=result)
    return result


def import_batch(items: list[dict], actor: str = "import", batch: str = "") -> dict:
    """批量：{label, properties, key?, host?, relations?}；逐条 upsert，失败记录后继续。"""
    created = updated = failed = 0
    errors = []
    for item in items:
        try:
            label = item["label"]
            props = item.get("properties") or {}
            key_hint = item.get("key")
            result = upsert_entity(label, props, actor=actor, batch=batch, key_hint=key_hint,
                                   host=item.get("host"))
            if result.get("created_at") == result.get("updated_at"):
                created += 1
            else:
                updated += 1
            for rel in item.get("relations") or []:
                create_relation(rel["type"], rel.get("from") or result["id"], rel["to"],
                                rel.get("evidence") or {}, actor=actor, batch=batch)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            errors.append({"item": item.get("label"), "key": item.get("key"), "error": str(exc)})
    return {"created": created, "updated": updated, "failed": failed, "errors": errors[:20]}
