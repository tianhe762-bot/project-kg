"""v3 统一寻址（resolve）：四个 Scope，按唯一索引优先解析引用。

顺序（docs/11 3.2）：
  1. 不可变 id：^([a-z]+):([0-9a-hjkmnp-tv-z]{26})$ 且前缀在 scope.prefixes 内
     → MATCH (n:<scope.label> {id:$ref})（唯一索引）；
  2. key → MATCH (n:<scope.label> {key:$ref})（唯一索引）；
  3. path（仅 DOCUMENT）→ MATCH (n:Document {path:$ref})；
  4. aliases 扫描（ENTITY / SECTION）→ 命中 1 条返回，>1 条抛 AmbiguousRef（409）。

Scope：
  ENTITY   :Entity（活跃业务实体，by_alias=True）
  ARCHIVED :Archived（回收站/恢复，by_alias=False）
  SECTION  :Section（include_archived 参数控制是否含软归档节）
  DOCUMENT :Document（by_path=True）

调用方把 tx（neo4j Transaction）或 session 传入即可（两者都有 .run）。
"""
from __future__ import annotations

from dataclasses import dataclass

from . import identity
from .errors import AmbiguousRef, GatewayError

ENTITY_LABELS: tuple[str, ...] = identity.NAMED_LABELS + identity.RECORD_LABELS
_ENTITY_PREFIXES = frozenset(identity.TYPE_PREFIX[label] for label in ENTITY_LABELS)


@dataclass(frozen=True)
class Scope:
    name: str
    label: str
    prefixes: frozenset[str]
    by_alias: bool = False
    by_path: bool = False


ENTITY = Scope("entity", "Entity", _ENTITY_PREFIXES, by_alias=True)
ARCHIVED = Scope("archived", "Archived", _ENTITY_PREFIXES, by_alias=False)
SECTION = Scope("section", "Section", frozenset({"section"}), by_alias=True)
DOCUMENT = Scope("document", "Document", frozenset({"document"}), by_alias=False, by_path=True)

_SCOPES = {scope.name: scope for scope in (ENTITY, ARCHIVED, SECTION, DOCUMENT)}


def _business_labels(labels) -> list[str]:
    return [label for label in (labels or []) if label in ENTITY_LABELS]


def archived_business_labels(node) -> list[str]:
    """回收站节点：labels 只剩 :Archived，业务标签记录在 archived_labels 属性。"""
    labels = [label for label in (node.get("archived_labels") or []) if label in ENTITY_LABELS]
    if not labels:
        labels = _business_labels(node.labels if hasattr(node, "labels") else [])
    return labels


def _entity_result(rec, scope: Scope):
    if rec is None:
        return None
    node = rec["n"]
    if scope.name == "archived":
        labels = archived_business_labels(node)
    else:
        labels = _business_labels(rec.get("labels"))
    if not labels:
        return None
    return node, labels[0]


def _section_result(rec):
    return rec["s"] if rec is not None else None


def _candidate(node, label: str) -> dict:
    return {
        "id": node.get("id"),
        "key": node.get("key"),
        "label": label,
        "name": node.get("name") or node.get("id"),
    }


def _alias_hits(runner, ref: str, scope: Scope, *, include_archived: bool = True) -> list[dict]:
    where = "$ref IN coalesce(n.aliases, [])"
    if scope.name == "section" and not include_archived:
        where += " AND n.archived_at IS NULL"
    rows = runner.run(
        "MATCH (n:" + scope.label + ") WHERE " + where + " "
        "RETURN n, labels(n) AS labels LIMIT 25",
        ref=ref,
    ).data()
    return rows


def _pick_alias(runner, ref: str, scope: Scope, *, include_archived: bool = True):
    rows = _alias_hits(runner, ref, scope, include_archived=include_archived)
    if not rows:
        return None
    if len(rows) > 1:
        candidates = []
        for row in rows:
            node = row["n"]
            if scope.name == "archived":
                labels = archived_business_labels(node)
                label = labels[0] if labels else ""
            else:
                labels = _business_labels(row.get("labels"))
                label = labels[0] if labels else ""
            candidates.append(_candidate(node, label))
        raise AmbiguousRef(ref, candidates)
    return rows[0]


def resolve_entity(runner, ref: str, *, scope: Scope = ENTITY):
    """解析实体引用；返回 (node, business_label) 或 None。

    scope 仅接受 ENTITY / ARCHIVED。
    """
    if not isinstance(ref, str) or not ref.strip():
        return None
    if scope.name not in ("entity", "archived"):
        raise ValueError("resolve_entity 只接受 ENTITY / ARCHIVED scope")
    ref = ref.strip()

    parsed = identity.parse_id(ref)
    if parsed is not None and parsed[0] in scope.prefixes:
        rec = runner.run(
            "MATCH (n:" + scope.label + " {id:$ref}) RETURN n, labels(n) AS labels LIMIT 1",
            ref=ref,
        ).single()
        found = _entity_result(rec, scope)
        if found is not None:
            return found

    rec = runner.run(
        "MATCH (n:" + scope.label + " {key:$ref}) RETURN n, labels(n) AS labels LIMIT 1",
        ref=ref,
    ).single()
    found = _entity_result(rec, scope)
    if found is not None:
        return found

    if scope.by_alias:
        row = _pick_alias(runner, ref, scope)
        if row is not None:
            return _entity_result(row, scope)
    return None


def resolve_ref(runner, ref: str, *, include_archived: bool = False):
    """统一实体引用解析（id → key → aliases）；未命中抛 404 GatewayError。

    include_archived=True 时，活跃 :Entity 未命中后会继续查找回收站 :Archived。
    返回 (node, business_label)。
    """
    text = str(ref or "").strip()
    if not text:
        raise GatewayError("实体引用不能为空", status=400)
    found = resolve_entity(runner, text, scope=ENTITY)
    if found is None and include_archived:
        found = resolve_entity(runner, text, scope=ARCHIVED)
    if found is None:
        raise GatewayError(f"节点不存在：{text}", status=404)
    return found


def resolve_section(runner, ref: str, include_archived: bool = True):
    """解析 Section 引用（id → key → aliases）；返回 Node 或 None。"""
    if not isinstance(ref, str) or not ref.strip():
        return None
    ref = ref.strip()
    suffix = "" if include_archived else " AND n.archived_at IS NULL"

    parsed = identity.parse_id(ref)
    if parsed is not None and parsed[0] in SECTION.prefixes:
        rec = runner.run(
            "MATCH (n:Section {id:$ref}) WHERE true" + suffix + " RETURN n AS s LIMIT 1",
            ref=ref,
        ).single()
        if rec is not None:
            return _section_result(rec)

    rec = runner.run(
        "MATCH (n:Section {key:$ref}) WHERE true" + suffix + " RETURN n AS s LIMIT 1",
        ref=ref,
    ).single()
    if rec is not None:
        return _section_result(rec)

    row = _pick_alias(runner, ref, SECTION, include_archived=include_archived)
    if row is not None:
        return row["n"]
    return None


def resolve_document(runner, ref: str):
    """解析 Document 引用（id → key → path）；返回 Node 或 None。"""
    if not isinstance(ref, str) or not ref.strip():
        return None
    ref = ref.strip()

    parsed = identity.parse_id(ref)
    if parsed is not None and parsed[0] in DOCUMENT.prefixes:
        rec = runner.run("MATCH (n:Document {id:$ref}) RETURN n AS d LIMIT 1", ref=ref).single()
        if rec is not None:
            return rec["d"]

    rec = runner.run("MATCH (n:Document {key:$ref}) RETURN n AS d LIMIT 1", ref=ref).single()
    if rec is not None:
        return rec["d"]

    if DOCUMENT.by_path:
        rec = runner.run("MATCH (n:Document {path:$ref}) RETURN n AS d LIMIT 1", ref=ref).single()
        if rec is not None:
            return rec["d"]
    return None


def get_scope(name: str) -> Scope:
    try:
        return _SCOPES[name]
    except KeyError as exc:  # pragma: no cover - 防御性
        raise GatewayError("非法 scope：" + str(name)) from exc
