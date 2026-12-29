"""字段声明（FieldSpec）—— registry 的最底层，无内部依赖。

Stage 1 字段精简（5+3）后的内容字段：

- 通用：name / status / summary / notes / aliases；
- 类型专用：Server.ip / Service.port / Project.project_kind；
- 其余历史字段经 AI 复审：通过的内容由迁移 0011 以 notes_append 追加进 notes，
  其余不保留；旧属性由 0012 删除。

FieldSpec 元数据：

- group: business（档案页关键属性）/ meta（治理/别名，档案页折叠）/ system（派生只读）
- long: 长文本字段（summary / notes），限长 LIMITS["long"]
- enum: 硬枚举（status、project_kind）
- suggest: 建议值（不强制校验，前端下拉/提示用；当前无字段使用）
- readonly: 只读派生字段（Service.server_name 沿 ORBITS 祖先链/DEPENDS_ON 派生，
  不落库，service 写路径显式拒绝）
- searchable: 进入全文索引（entity_fulltext / entity_text_fulltext）
- fmt: 前端渲染格式（text/markdown/mono/status/bool/int/derived/aliases）
- required: 新建必填（各类型 name）
"""
from __future__ import annotations

from dataclasses import dataclass

PROP_KINDS = ("str", "int", "bool", "str_list")
FIELD_GROUPS = ("business", "meta", "system")
FIELD_FORMATS = ("text", "markdown", "mono", "status", "bool", "int", "derived", "aliases", "page")

LONG_FIELDS = frozenset({"summary", "notes"})
PROJECT_KINDS = ("deployment", "standalone", "orchestration", "topic", "asset")

# v4.0 天体星级：0=奇点(唯一根) / 1=恒星 / 2=行星 / 3=卫星 / 4=陨石
ORBIT_RANKS: tuple[int, ...] = (0, 1, 2, 3, 4)
DEFAULT_RANKS: dict[str, int] = {
    "Core": 0,
    "Server": 1,
    "Project": 2,
    "Service": 3,
    "Issue": 4,
}

# status 值（顺序 = 展示顺序）
STATUS_ENUMS: dict[str, tuple[str, ...]] = {
    "Core": ("active",),
    "Server": ("online", "offline", "archived", "limited", "unknown"),
    "Service": ("running", "stopped", "archived", "unknown"),
    "Project": ("active", "archived", "paused", "planned", "external"),
    "Issue": ("open", "fixed", "workaround", "wontfix", "invalid", "by_design", "unfixed", "archived"),
}

# status 分组：active（在用）/ resolved（已了结/停用）/ archived（业务归档）。
# 语义与 :Archived（回收站）严格独立；每组互斥、并集 = values。
STATUS_GROUPS: dict[str, dict[str, tuple[str, ...]]] = {
    "Core": {
        "active": ("active",),
        "resolved": (),
        "archived": (),
    },
    "Server": {
        "active": ("online", "limited"),
        "resolved": ("offline", "unknown"),
        "archived": ("archived",),
    },
    "Service": {
        "active": ("running",),
        "resolved": ("stopped", "unknown"),
        "archived": ("archived",),
    },
    "Project": {
        "active": ("active", "planned", "paused", "external"),
        "resolved": (),
        "archived": ("archived",),
    },
    "Issue": {
        "active": ("open", "unfixed"),
        "resolved": ("fixed", "workaround", "wontfix", "invalid", "by_design"),
        "archived": ("archived",),
    },
}

@dataclass(frozen=True)
class FieldSpec:
    """单个实体字段的声明（不可变）。"""

    name: str
    type: str
    label_zh: str = ""
    group: str = "business"
    long: bool = False
    enum: tuple[str, ...] | None = None
    suggest: tuple[str, ...] | None = None
    readonly: bool = False
    searchable: bool = False
    fmt: str = ""
    required: bool = False

    def __post_init__(self):
        if self.type not in PROP_KINDS:
            raise ValueError("非法字段类型：" + str(self.type))
        if self.group not in FIELD_GROUPS:
            raise ValueError("非法字段分组：" + str(self.group))
        if self.fmt and self.fmt not in FIELD_FORMATS:
            raise ValueError("非法字段格式：" + str(self.fmt))
        if self.long and self.type not in ("str", "str_list"):
            raise ValueError("long 只适用于字符串字段：" + self.name)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "type": self.type,
            "label_zh": self.label_zh,
            "group": self.group,
            "long": self.long,
            "enum": list(self.enum) if self.enum else None,
            "suggest": list(self.suggest) if self.suggest else None,
            "readonly": self.readonly,
            "searchable": self.searchable,
            "fmt": self.fmt,
            "required": self.required,
        }


def _f(name: str, type_: str, label_zh: str, group: str = "business", **kwargs) -> FieldSpec:
    long = kwargs.pop("long", name in LONG_FIELDS)
    return FieldSpec(name=name, type=type_, label_zh=label_zh, group=group, long=long, **kwargs)


# 字段顺序 = v2 前端表单顺序（与 PROP_TYPES 逐键一致）

CORE_FIELDS: tuple[FieldSpec, ...] = (
    _f("name", "str", "名称", required=True, searchable=True),
    _f("status", "str", "状态", fmt="status", enum=STATUS_ENUMS["Core"]),
    _f("rank", "int", "星级", group="system", readonly=True, fmt="int"),
    _f("summary", "str", "摘要", searchable=True, fmt="markdown"),
    _f("notes", "str", "备注", searchable=True, fmt="markdown"),
    _f("pin_x", "int", "固定 X 坐标", group="meta", fmt="int"),
    _f("pin_y", "int", "固定 Y 坐标", group="meta", fmt="int"),
    _f("aliases", "str_list", "别名", group="meta", fmt="aliases", searchable=True),
)

SERVER_FIELDS: tuple[FieldSpec, ...] = (
    _f("name", "str", "名称", required=True, searchable=True),
    _f("ip", "str", "IP 地址", fmt="mono"),
    _f("status", "str", "状态", fmt="status", enum=STATUS_ENUMS["Server"]),
    _f("rank", "int", "星级", fmt="int"),
    _f("summary", "str", "摘要", searchable=True, fmt="markdown"),
    _f("notes", "str", "备注", searchable=True, fmt="markdown"),
    _f("pin_x", "int", "固定 X 坐标", group="meta", fmt="int"),
    _f("pin_y", "int", "固定 Y 坐标", group="meta", fmt="int"),
    _f("aliases", "str_list", "别名", group="meta", fmt="aliases", searchable=True),
)

SERVICE_FIELDS: tuple[FieldSpec, ...] = (
    _f("name", "str", "服务名", required=True, searchable=True),
    # v4：只读派生（沿 ORBITS 祖先链或 DEPENDS_ON 解析 Server），不落库
    _f("server_name", "str", "所属服务器", group="system", readonly=True, required=False, fmt="derived"),
    _f("port", "int", "端口", fmt="int"),
    _f("status", "str", "状态", fmt="status", enum=STATUS_ENUMS["Service"]),
    _f("rank", "int", "星级", fmt="int"),
    _f("summary", "str", "摘要", searchable=True, fmt="markdown"),
    _f("notes", "str", "备注", searchable=True, fmt="markdown"),
    _f("pin_x", "int", "固定 X 坐标", group="meta", fmt="int"),
    _f("pin_y", "int", "固定 Y 坐标", group="meta", fmt="int"),
    _f("aliases", "str_list", "别名", group="meta", fmt="aliases", searchable=True),
)

PROJECT_FIELDS: tuple[FieldSpec, ...] = (
    _f("name", "str", "项目名", required=True, searchable=True),
    _f("status", "str", "状态", fmt="status", enum=STATUS_ENUMS["Project"]),
    _f("project_kind", "str", "项目类型", enum=PROJECT_KINDS),
    _f("rank", "int", "星级", fmt="int"),
    _f("summary", "str", "摘要", searchable=True, fmt="markdown"),
    _f("notes", "str", "备注", searchable=True, fmt="markdown"),
    _f("pin_x", "int", "固定 X 坐标", group="meta", fmt="int"),
    _f("pin_y", "int", "固定 Y 坐标", group="meta", fmt="int"),
    _f("aliases", "str_list", "别名", group="meta", fmt="aliases", searchable=True),
)

ISSUE_FIELDS: tuple[FieldSpec, ...] = (
    _f("name", "str", "名称", required=True, searchable=True),
    _f("status", "str", "状态", fmt="status", enum=STATUS_ENUMS["Issue"]),
    _f("rank", "int", "星级", fmt="int"),
    _f("summary", "str", "摘要", searchable=True, fmt="markdown"),
    _f("notes", "str", "备注", searchable=True, fmt="markdown"),
    _f("pin_x", "int", "固定 X 坐标", group="meta", fmt="int"),
    _f("pin_y", "int", "固定 Y 坐标", group="meta", fmt="int"),
    _f("aliases", "str_list", "别名", group="meta", fmt="aliases", searchable=True),
)

# Solution 已于 2026-12-10 下线（内容已并入 Issue notes，实体进 :Archived）；
# 其字段定义整体移除，但 id 前缀 solution 仍保留在 identity.TYPE_PREFIX（归档节点定位用）。

FIELDS: dict[str, tuple[FieldSpec, ...]] = {
    "Core": CORE_FIELDS,
    "Server": SERVER_FIELDS,
    "Service": SERVICE_FIELDS,
    "Project": PROJECT_FIELDS,
    "Issue": ISSUE_FIELDS,
}

FIELD_INDEX: dict[str, dict[str, FieldSpec]] = {
    label: {spec.name: spec for spec in specs} for label, specs in FIELDS.items()
}


def field_spec(label: str, name: str) -> FieldSpec | None:
    """按 (label, 字段名) 取 FieldSpec；未知返回 None。"""
    return FIELD_INDEX.get(label, {}).get(name)


def fields_json(label: str) -> list[dict]:
    """JSON 友好的字段列表（schema_gen / /api/v2/schema?rich=1 用）。"""
    return [spec.as_dict() for spec in FIELDS.get(label, ())]
