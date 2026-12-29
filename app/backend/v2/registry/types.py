"""v3 实体类型声明（EntityType）与校验函数。

设计目标：
- 与旧 v2 schema.py 保持**模块级同名导出**（便于上层只改 import 路径）：
  SCHEMA_VERSION / ENTITY_LABELS / NAME_FIELD / PROP_TYPES / STATUS_ENUMS /
  REL_RULES / ASSET_LABEL / LIMITS / SchemaError / validate_label /
  validate_properties / validate_entity / validate_relation / schema_payload；
- 另提供富声明 ENTITY_TYPES / STATUS_SPECS / rich_payload() 供 schema_gen 与前端消费。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..identity import TYPE_PREFIX
from .fields import (
    DEFAULT_RANKS,
    FIELD_GROUPS,
    FIELDS,
    LONG_FIELDS,
    ORBIT_RANKS,
    PROJECT_KINDS,
    STATUS_GROUPS,
    FieldSpec,
)
from .fields import STATUS_ENUMS as FIELD_STATUS_ENUMS
from .relations import ASSET_LABEL, REL_RULES, relations_json

SCHEMA_VERSION = "4.0"

LIMITS = {"short": 300, "long": 20000, "alias_count": 50, "alias_len": 200}


class SchemaError(ValueError):
    def __init__(self, message: str, label: str = ""):
        super().__init__(message)
        self.label = label


# ---------------------------------------------------------------------------
# 富声明
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StatusSpec:
    values: tuple[str, ...]
    groups: dict[str, tuple[str, ...]]

    def group_of(self, value: str) -> str | None:
        for group in ("active", "resolved", "archived"):
            if value in self.groups.get(group, ()):
                return group
        return None

    def as_dict(self) -> dict:
        return {
            "values": list(self.values),
            "groups": {group: list(self.groups.get(group, ())) for group in ("active", "resolved", "archived")},
        }


@dataclass(frozen=True)
class EntityType:
    label: str
    prefix: str
    kind: str  # named | record
    name_field: str
    key_parts: tuple[str, ...]
    label_zh: str
    color_token: str
    icon: str
    subtitle: str
    list_columns: tuple[str, ...]
    in_nav: bool
    fields: tuple[FieldSpec, ...]
    status: StatusSpec

    def field(self, name: str) -> FieldSpec | None:
        for spec in self.fields:
            if spec.name == name:
                return spec
        return None

    def as_dict(self) -> dict:
        return {
            "label": self.label,
            "prefix": self.prefix,
            "kind": self.kind,
            "name_field": self.name_field,
            "key_parts": list(self.key_parts),
            "label_zh": self.label_zh,
            "color_token": self.color_token,
            "icon": self.icon,
            "subtitle": self.subtitle,
            "list_columns": list(self.list_columns),
            "in_nav": self.in_nav,
            "fields": [spec.as_dict() for spec in self.fields],
            "status": self.status.as_dict(),
        }


def _status_spec(label: str) -> StatusSpec:
    values = tuple(FIELD_STATUS_ENUMS.get(label, ()))
    groups = STATUS_GROUPS.get(label) or {"active": (), "resolved": (), "archived": ()}
    # 校验：分组互斥且并集等于 values
    seen: set[str] = set()
    for group in ("active", "resolved", "archived"):
        for value in groups.get(group, ()):
            if value in seen:
                raise ValueError(f"{label} status 分组重复：{value}")
            if value not in values:
                raise ValueError(f"{label} status 分组含未声明值：{value}")
            seen.add(value)
    if seen != set(values):
        raise ValueError(f"{label} status 分组未覆盖全部值：{sorted(set(values) - seen)}")
    return StatusSpec(values=values, groups={g: tuple(groups.get(g, ())) for g in ("active", "resolved", "archived")})


STATUS_SPECS: dict[str, StatusSpec] = {label: _status_spec(label) for label in FIELDS}

ENTITY_TYPES: dict[str, EntityType] = {
    "Core": EntityType(
        label="Core", prefix=TYPE_PREFIX["Core"], kind="named", name_field="name",
        key_parts=("name",), label_zh="奇点", color_token="type-core", icon="core",
        subtitle="宇宙中心", list_columns=("name", "status"), in_nav=False,
        fields=FIELDS["Core"], status=STATUS_SPECS["Core"],
    ),
    "Server": EntityType(
        label="Server", prefix=TYPE_PREFIX["Server"], kind="named", name_field="name",
        key_parts=("name",), label_zh="服务器", color_token="type-server", icon="server",
        subtitle="{ip}", list_columns=("name", "ip", "status"), in_nav=True,
        fields=FIELDS["Server"], status=STATUS_SPECS["Server"],
    ),
    "Service": EntityType(
        label="Service", prefix=TYPE_PREFIX["Service"], kind="named", name_field="name",
        key_parts=("server", "name", "port"), label_zh="服务", color_token="type-service",
        icon="service", subtitle="{server_name}:{port}",
        list_columns=("name", "server_name", "port", "status"), in_nav=True,
        fields=FIELDS["Service"], status=STATUS_SPECS["Service"],
    ),
    "Project": EntityType(
        label="Project", prefix=TYPE_PREFIX["Project"], kind="named", name_field="name",
        key_parts=("name",), label_zh="项目", color_token="type-project", icon="project",
        subtitle="{project_kind}", list_columns=("name", "project_kind", "status"), in_nav=True,
        fields=FIELDS["Project"], status=STATUS_SPECS["Project"],
    ),
    "Issue": EntityType(
        label="Issue", prefix=TYPE_PREFIX["Issue"], kind="record", name_field="name",
        key_parts=("name",), label_zh="故障", color_token="type-issue", icon="issue",
        subtitle="{status}", list_columns=("name", "status"), in_nav=True,
        fields=FIELDS["Issue"], status=STATUS_SPECS["Issue"],
    ),
}

ENTITY_LABELS: tuple[str, ...] = tuple(ENTITY_TYPES)  # 顺序：Server/Service/Project/Issue
NAME_FIELD: dict[str, str] = {label: spec.name_field for label, spec in ENTITY_TYPES.items()}
PROP_TYPES: dict[str, dict[str, str]] = {
    label: {spec.name: spec.type for spec in spec.fields} for label, spec in ENTITY_TYPES.items()
}
STATUS_ENUMS = {label: spec.status.values for label, spec in ENTITY_TYPES.items()}

ENTITY_KINDS = {label: spec.kind for label, spec in ENTITY_TYPES.items()}
RECORD_LABELS: tuple[str, ...] = tuple(label for label, kind in ENTITY_KINDS.items() if kind == "record")


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
_IPV6_CHARS_RE = re.compile(r"^[0-9a-fA-F:]+$")


def _is_ipv4(value: str) -> bool:
    if not _IPV4_RE.match(value):
        return False
    return all(0 <= int(part) <= 255 for part in value.split("."))


def _is_ipv6(value: str) -> bool:
    return ":" in value and bool(_IPV6_CHARS_RE.match(value)) and value.count(":") >= 2


def _is_user_ip(value: str) -> bool:
    if "@" not in value:
        return False
    _, _, host = value.partition("@")
    return _is_ipv4(host) or _is_ipv6(host)


def is_ip_like(value: str) -> bool:
    """纯 IPv4 / IPv6 / user@IP 形态（禁止作为别名）。"""
    text = str(value or "").strip()
    return _is_ipv4(text) or _is_ipv6(text) or _is_user_ip(text)


def validate_label(label: str) -> str:
    if label not in ENTITY_TYPES:
        raise SchemaError("非法 label：" + str(label)[:32])
    return label


def validate_alias_values(aliases) -> list[str]:
    """别名列表的基础校验（类型/长度/数量/IP 形态）；冲突校验在 service 层做。"""
    if not isinstance(aliases, list) or any(not isinstance(item, str) for item in aliases):
        raise SchemaError("aliases 必须是字符串数组")
    if len(aliases) > LIMITS["alias_count"]:
        raise SchemaError(f"aliases 最多 {LIMITS['alias_count']} 条")
    for item in aliases:
        if not item.strip():
            raise SchemaError("alias 不能为空")
        if len(item) > LIMITS["alias_len"]:
            raise SchemaError(f"aliases 每条最多 {LIMITS['alias_len']} 字符")
        if item != item.strip():
            raise SchemaError("alias 不能有首尾空白")
        if is_ip_like(item):
            raise SchemaError("别名不能是 IP 或 user@IP 形态：" + item[:64])
    return list(aliases)


def _check_value(label: str, key: str, kind: str, value, spec: FieldSpec | None):
    if value is None:
        return None
    if kind == "str":
        if not isinstance(value, str):
            raise SchemaError(f"属性 {key} 必须是字符串")
        limit = LIMITS["long"] if (spec and spec.long) else LIMITS["short"]
        if len(value) > limit:
            raise SchemaError(f"属性 {key} 超长（最多 {limit}）")
        enum = spec.enum if spec else None
        if enum is not None and value not in enum:
            raise SchemaError(f"非法 {key}：{value}（{label} 可选：{'、'.join(enum)}）", label=label)
        return value
    if kind == "str_list":
        return validate_alias_values(value)
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise SchemaError(f"属性 {key} 必须是整数", label=label)
        if key == "port" and not 0 <= value <= 65535:
            raise SchemaError("端口必须在 0-65535", label=label)
        if key == "rank":
            if label == "Core":
                if value != 0:
                    raise SchemaError("Core 奇点的星级必须固定为 0", label=label)
            elif value not in (1, 2, 3, 4):
                raise SchemaError("星级 rank 必须在 1-4 之间（1=恒星, 2=行星, 3=卫星, 4=陨石）", label=label)
        return value
    if kind == "bool":
        if not isinstance(value, bool):
            raise SchemaError(f"属性 {key} 必须是布尔值", label=label)
        return value
    raise SchemaError(f"属性 {key} 类型未知", label=label)


def validate_properties(label: str, properties: dict, *, require_name: bool = True) -> dict:
    """白名单 + 类型 + status/project_kind 硬枚举 + 别名基础校验（多错并报）。

    require_name=False 用于 PATCH（调用方合并旧值后再校验）。
    Service.server_name 为只读派生字段：允许出现在存量数据校验中（类型检查照做），
    但 service 写路径不落库；显式 PATCH/新建传 server_name 由 service 层返回 400。
    """
    validate_label(label)
    if not isinstance(properties, dict):
        raise SchemaError("properties 必须是对象", label=label)
    allowed = PROP_TYPES[label]
    cleaned = {}
    errors: list[str] = []
    name_key = NAME_FIELD[label]
    name_failed = False
    for key, value in properties.items():
        if key not in allowed:
            errors.append("不允许写入属性：" + str(key)[:32])
            continue
        try:
            cleaned[key] = _check_value(label, key, allowed[key], value, ENTITY_TYPES[label].field(key))
        except SchemaError as exc:
            errors.append(str(exc))
            if key == name_key:
                name_failed = True
    if require_name and not name_failed:
        if not isinstance(cleaned.get(name_key), str) or not cleaned[name_key].strip():
            errors.append(f"{label} 必须提供 {name_key}")
    if errors:
        raise SchemaError("；".join(errors), label=label)
    return cleaned


def validate_entity(label: str, properties: dict) -> dict:
    """新建/更新统一入口：必填 name。"""
    return validate_properties(label, properties, require_name=True)


def validate_relation(rel_type: str, from_label: str, to_label: str) -> str:
    rule = REL_RULES.get(rel_type)
    if rule is None:
        raise SchemaError("非法关系类型：" + str(rel_type)[:32])
    if from_label not in rule[0] or to_label not in rule[1]:
        raise SchemaError(f"关系方向不允许：{from_label} -[{rel_type}]-> {to_label}")
    return rel_type


def group_schema_status(label: str, value: str) -> str | None:
    spec = ENTITY_TYPES.get(label)
    return spec.status.group_of(value) if spec else None


# ---------------------------------------------------------------------------
# 导出快照
# ---------------------------------------------------------------------------


def schema_payload() -> dict:
    """旧兼容快照（保持 v2 schema_payload 形状；前端生成物与 /api/v2/schema 默认返回）。"""
    return {
        "version": SCHEMA_VERSION,
        "entities": list(ENTITY_LABELS),
        "name_field": dict(NAME_FIELD),
        "prop_types": {label: dict(fields) for label, fields in PROP_TYPES.items()},
        "status_enums": {label: list(values) for label, values in STATUS_ENUMS.items()},
        "relation_rules": {rel: {"from": sorted(rule[0]), "to": sorted(rule[1])} for rel, rule in REL_RULES.items()},
        "asset_label": ASSET_LABEL,
        "limits": dict(LIMITS),
    }


def rich_payload() -> dict:
    """富声明快照：schema_gen / 前端 registry.generated.ts / /api/v2/schema?rich=1 用。"""
    return {
        "version": SCHEMA_VERSION,
        "asset_label": ASSET_LABEL,
        "limits": dict(LIMITS),
        "project_kinds": list(PROJECT_KINDS),
        "orbit_ranks": list(ORBIT_RANKS),
        "default_ranks": dict(DEFAULT_RANKS),
        "entities": [ENTITY_TYPES[label].as_dict() for label in ENTITY_LABELS],
        "relations": relations_json(),
        "field_groups": list(FIELD_GROUPS),
        "long_fields": sorted(LONG_FIELDS),
    }
