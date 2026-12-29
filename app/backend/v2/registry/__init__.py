"""v3 声明式注册表（唯一真源）。

    from . import registry
    registry.ENTITY_LABELS / registry.ENTITY_TYPES / registry.RELATIONS / registry.FIELDS
    registry.schema_payload()   # v2 兼容快照
    registry.rich_payload()     # 富声明（schema_gen / 前端）

与旧 v2 schema.py 的模块级同名导出保持一致，便于上层只改 import 路径；
schema.py 已删除，任何 import 都必须指向本包。
"""
from __future__ import annotations

from .fields import (
    DEFAULT_RANKS,
    FIELD_FORMATS,
    FIELD_GROUPS,
    FIELD_INDEX,
    FIELDS,
    LONG_FIELDS,
    ORBIT_RANKS,
    PROJECT_KINDS,
    PROP_KINDS,
    STATUS_GROUPS,
    FieldSpec,
    field_spec,
    fields_json,
)
from .relations import (
    ASSET_LABEL,
    GENERIC_REL_TYPES,
    REL_RULES,
    RELATIONS,
    RelType,
    relation_spec,
    relations_json,
)
from .types import (
    ENTITY_KINDS,
    ENTITY_LABELS,
    ENTITY_TYPES,
    LIMITS,
    NAME_FIELD,
    PROP_TYPES,
    RECORD_LABELS,
    SCHEMA_VERSION,
    STATUS_ENUMS,
    STATUS_SPECS,
    EntityType,
    SchemaError,
    StatusSpec,
    group_schema_status,
    is_ip_like,
    rich_payload,
    schema_payload,
    validate_alias_values,
    validate_entity,
    validate_label,
    validate_properties,
    validate_relation,
)

__all__ = [
    "ASSET_LABEL",
    "DEFAULT_RANKS",
    "ENTITY_KINDS",
    "ENTITY_LABELS",
    "ENTITY_TYPES",
    "FIELDS",
    "FIELD_FORMATS",
    "FIELD_GROUPS",
    "FIELD_INDEX",
    "GENERIC_REL_TYPES",
    "LIMITS",
    "LONG_FIELDS",
    "NAME_FIELD",
    "ORBIT_RANKS",
    "PROJECT_KINDS",
    "PROP_KINDS",
    "PROP_TYPES",
    "RECORD_LABELS",
    "RELATIONS",
    "REL_RULES",
    "SCHEMA_VERSION",
    "STATUS_ENUMS",
    "STATUS_GROUPS",
    "STATUS_SPECS",
    "EntityType",
    "FieldSpec",
    "RelType",
    "SchemaError",
    "StatusSpec",
    "field_spec",
    "fields_json",
    "group_schema_status",
    "is_ip_like",
    "relation_spec",
    "relations_json",
    "rich_payload",
    "schema_payload",
    "validate_alias_values",
    "validate_entity",
    "validate_label",
    "validate_properties",
    "validate_relation",
]
