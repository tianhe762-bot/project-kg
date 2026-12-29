"""v3 关系声明（RelType）—— 关系规则唯一真源。

关系规则由 service.create_relation / service.merge_entities / graph_health_v2 消费；
generic_write=False 的关系（HAS_ASSET）不走通用关系接口，仅由专用函数/附件接口写入。
DEFINED_IN 是唯一证据边（:Entity -> :Evidence 内容副本），只在 add_evidence 中写入，不在 RELATIONS 内。
"""
from __future__ import annotations

from dataclasses import dataclass

ASSET_LABEL = "Asset"


@dataclass(frozen=True)
class RelType:
    """关系类型的完整声明（不可变）。"""

    name: str
    from_labels: tuple[str, ...]
    to_labels: tuple[str, ...]
    label_zh: str = ""
    label_zh_rev: str = ""
    max_out: int | None = None
    max_in: int | None = None
    min_out: int | None = None
    min_in: int | None = None
    exempt_field: str = ""
    acyclic: bool = False
    cycle_override: str = ""
    style_token: str = ""
    generic_write: bool = True

    def allows(self, from_label: str, to_label: str) -> bool:
        return from_label in self.from_labels and to_label in self.to_labels

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "from_labels": list(self.from_labels),
            "to_labels": list(self.to_labels),
            "label_zh": self.label_zh,
            "label_zh_rev": self.label_zh_rev,
            "max_out": self.max_out,
            "max_in": self.max_in,
            "min_out": self.min_out,
            "min_in": self.min_in,
            "exempt_field": self.exempt_field,
            "acyclic": self.acyclic,
            "cycle_override": self.cycle_override,
            "style_token": self.style_token,
            "generic_write": self.generic_write,
        }


RELATIONS: dict[str, RelType] = {
    "ORBITS": RelType(
        name="ORBITS",
        from_labels=("Server", "Project", "Service", "Issue"),
        to_labels=("Core", "Server", "Project", "Service", "Issue"),
        label_zh="围绕",
        label_zh_rev="下辖",
        max_out=1,
        min_out=1,
        acyclic=True,
        style_token="rel-orbits",
    ),
    "DEPENDS_ON": RelType(
        name="DEPENDS_ON",
        from_labels=("Server", "Project", "Service"),
        to_labels=("Server", "Project", "Service"),
        label_zh="依赖",
        label_zh_rev="被依赖",
        acyclic=True,
        cycle_override="cycle_ok",
        style_token="rel-depends-on",
    ),
    "AFFECTS": RelType(
        name="AFFECTS",
        from_labels=("Issue",),
        to_labels=("Core", "Server", "Project", "Service"),
        label_zh="影响",
        label_zh_rev="受影响",
        style_token="rel-affects",
    ),
    "HAS_ASSET": RelType(
        name="HAS_ASSET",
        from_labels=("Core", "Server", "Service", "Project", "Issue"),
        to_labels=(ASSET_LABEL,),
        label_zh="附件",
        label_zh_rev="附件",
        style_token="rel-has-asset",
        generic_write=False,
    ),
}

# 兼容 v2 schema.REL_RULES 形态：{关系: (from集合, to集合)}；不含 DEFINED_IN。
REL_RULES: dict[str, tuple[set[str], set[str]]] = {
    name: (set(rule.from_labels), set(rule.to_labels)) for name, rule in RELATIONS.items()
}

# 通用写接口允许的关系（HAS_ASSET 走附件专用接口）
GENERIC_REL_TYPES: tuple[str, ...] = tuple(
    name for name, rule in RELATIONS.items() if rule.generic_write
)


def relation_spec(name: str) -> RelType | None:
    return RELATIONS.get(name)


def relations_json() -> list[dict]:
    return [rule.as_dict() for rule in RELATIONS.values()]
