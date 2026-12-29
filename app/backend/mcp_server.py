"""内置「知识图谱」MCP Server（Streamable-HTTP JSON-RPC 2.0，零外部依赖）。

特性：
- 挂在 POST /mcp 与 POST /mcp/（DELETE 返回 200，GET 返回 405 JSON 提示）；
- 总开关与写开关持久化在 <APPDATA_DIR>/mcp_config.json（缺失时回退环境变量 MCP_ENABLED / MCP_ALLOW_WRITE）；
- 完整 18 个领域工具（8 读 + 10 写），100% 复用进程内读/写/搜索/统计/备份模块，
  共享 SchemaGate、字段白名单、多错并报、中文 fix_hint 与 SQLite 审计日志。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from . import config
from .v2 import backups, identity, read, registry, resolve, search as search_api, service, stats
from .v2.audit import audit
from .v2.errors import AmbiguousRef, Conflict, GatewayError, enrich_error_payload
from .v2.gate import GATE
from .v2.registry import SchemaError

SERVER_INFO = {
    "name": "knowledge-graph",
    "title": "知识图谱",
    "version": "4.1.0",
}
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
DEFAULT_ACTOR = "agent:mcp"

READ_TOOL_NAMES: tuple[str, ...] = (
    "overview",
    "search",
    "get_context",
    "list_entities",
    "list_documents",
    "get_document",
    "health",
    "describe_schema",
)

WRITE_TOOL_NAMES: tuple[str, ...] = (
    "upsert_entity",
    "update_entity",
    "relate",
    "unrelate",
    "archive_entity",
    "restore_entity",
    "merge_entities",
    "create_section",
    "update_section",
    "backup_now",
)

ALL_TOOL_NAMES: tuple[str, ...] = READ_TOOL_NAMES + WRITE_TOOL_NAMES
WRITE_TOOL_SET = frozenset(WRITE_TOOL_NAMES)

router = APIRouter()


# ---------------------------------------------------------------------------
# 开关配置（持久化到 <APPDATA_DIR>/mcp_config.json）
# ---------------------------------------------------------------------------


def _mcp_config_path() -> str:
    return os.path.join(config.load().appdata_dir, "mcp_config.json")


def _atomic_write_json(path: str, data: dict) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = os.path.join(parent, f".tmp-mcp-{os.getpid()}-{uuid.uuid4().hex}")
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _read_raw_mcp_config() -> dict[str, bool]:
    settings = config.load()
    enabled = bool(settings.mcp_enabled)
    allow_write = bool(settings.mcp_allow_write)
    try:
        with open(_mcp_config_path(), encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            if isinstance(raw.get("enabled"), bool):
                enabled = raw["enabled"]
            if isinstance(raw.get("allow_write"), bool):
                allow_write = raw["allow_write"]
    except (FileNotFoundError, OSError, ValueError):
        pass
    return {"enabled": enabled, "allow_write": allow_write}


def get_mcp_config() -> dict:
    """读取知识图谱 MCP 运行配置与当前暴露工具概况。"""
    raw = _read_raw_mcp_config()
    enabled = raw["enabled"]
    allow_write = raw["allow_write"]
    tool_count = len(READ_TOOL_NAMES) + (len(WRITE_TOOL_NAMES) if allow_write else 0)
    return {
        "enabled": enabled,
        "allow_write": allow_write,
        "endpoint": "/mcp/",
        "tool_count": tool_count,
        "read_tools": list(READ_TOOL_NAMES),
        "write_tools": list(WRITE_TOOL_NAMES),
    }


def update_mcp_config(
    enabled: bool | None = None,
    allow_write: bool | None = None,
    actor: str = "web",
) -> dict:
    """原子更新知识图谱 MCP 总开关与写开关。"""
    raw = _read_raw_mcp_config()
    errors: list[str] = []
    if enabled is not None:
        if not isinstance(enabled, bool):
            errors.append("enabled 必须是布尔值")
        else:
            raw["enabled"] = enabled
    if allow_write is not None:
        if not isinstance(allow_write, bool):
            errors.append("allow_write 必须是布尔值")
        else:
            raw["allow_write"] = allow_write
    if errors:
        raise GatewayError("；".join(errors), status=400)

    _atomic_write_json(_mcp_config_path(), raw)
    result = get_mcp_config()
    audit().record(
        "mcp.config",
        actor=actor,
        label="MCP",
        key="mcp_config.json",
        after=raw,
    )
    return result


# ---------------------------------------------------------------------------
# 工具 Schema 定义（18 个领域工具）
# ---------------------------------------------------------------------------


def _all_statuses_sorted() -> list[str]:
    seen: list[str] = []
    for values in registry.STATUS_ENUMS.values():
        for item in values:
            if item not in seen:
                seen.append(item)
    return seen


# 向后兼容参数别名映射（别名 -> 规范参数名，执行层优雅接受避免旧调用失败）
_COMPAT_ARG_ALIASES: dict[str, dict[str, str]] = {
    "search": {"keyword": "query"},
    "list_documents": {"q": "query"},
    "get_document": {"ref": "path"},
}


def _tool_schemas() -> list[dict]:
    entity_labels = list(registry.ENTITY_LABELS)
    all_statuses = _all_statuses_sorted()
    project_kinds = list(registry.PROJECT_KINDS)
    rel_types = list(registry.GENERIC_REL_TYPES)

    return [
        # ---- 读工具（8）----
        {
            "name": "overview",
            "description": "获取知识图谱总览：返回全部服务器（含 IP 与状态）、活跃项目列表及各类实体统计计数。参数：include_archived。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "include_archived": {
                        "type": "boolean",
                        "description": "是否在总览统计中包含业务归档节点（默认 false）。",
                    },
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "search",
            "description": "全局搜索知识图谱实体（含摘要 summary）与文档片段（含 doc_path、heading、snippet），默认排除业务归档实体与已归档文档，支持 offset/next_offset 翻页。参数：query(必填)、types、status、limit、offset、include_archived。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索关键词（支持中文分词与英文匹配）。",
                    },
                    "types": {
                        "type": "string",
                        "description": "可选实体类型过滤，逗号分隔（如 'Server,Project'，可选：Core/Server/Service/Project/Issue）。",
                    },
                    "status": {
                        "type": "string",
                        "description": "可选状态过滤，逗号分隔（如 'online,running'）。",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "每类结果返回上限（1-50，默认 10）。",
                    },
                    "offset": {
                        "type": "integer",
                        "description": "分页偏移量（默认 0，翻页时传入上次返回的 next_offset）。",
                    },
                    "include_archived": {
                        "type": "boolean",
                        "description": "是否包含业务归档实体与已归档文档（默认 false）。",
                    },
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
        {
            "name": "get_context",
            "description": "按 id、key、别名或精确名称一键获取实体完整上下文：属性、上级节点、按类型分组的下属节点（带状态/端口/IP，默认排除业务归档）、未解决故障、横向关系及关联文档片段预览。参数：ref(必填)、max_notes_chars、compact、include_archived。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref": {
                        "type": "string",
                        "description": "实体引用：支持 id、key、已登记别名或精确名称。",
                    },
                    "max_notes_chars": {
                        "type": "integer",
                        "description": "notes 截断字数上限（默认 2000，传 0 返回全文）。",
                    },
                    "compact": {
                        "type": "boolean",
                        "description": "设为 true 时省略长 summary 与关联文档片段，仅返回精简骨架以节省 Token（默认 false）。",
                    },
                    "include_archived": {
                        "type": "boolean",
                        "description": "下属节点列表是否包含业务归档实体（默认 false）。",
                    },
                },
                "required": ["ref"],
                "additionalProperties": False,
            },
        },
        {
            "name": "list_entities",
            "description": "按实体类型与状态列出知识图谱中的活跃实体。参数：label、status、limit。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "label": {
                        "type": "string",
                        "enum": entity_labels,
                        "description": "可选实体类型（省略时返回各类型汇总）。",
                    },
                    "status": {
                        "type": "string",
                        "enum": all_statuses,
                        "description": "可选状态过滤。",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "返回数量上限（1-200，默认 50）。",
                    },
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "list_documents",
            "description": "列出知识图谱文档中心的文档路径、标题、托管方式（file/web）与章节数，默认仅返回在用文档，支持 offset/next_offset 翻页。参数：query、limit、offset、include_archived。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "可选按路径或标题筛选的关键词。",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "返回数量上限（1-200，默认 50）。",
                    },
                    "offset": {
                        "type": "integer",
                        "description": "分页偏移量（默认 0，翻页时传入上次返回的 next_offset）。",
                    },
                    "include_archived": {
                        "type": "boolean",
                        "description": "是否包含已归档文档（默认 false，仅返回在用文档）。",
                    },
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "get_document",
            "description": "读取指定知识图谱文档的元信息与章节列表（默认包含完整章节正文）。参数：path(必填)、include_text、limit。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "文档路径（如 web/notes.md）、key 或 id。",
                    },
                    "include_text": {
                        "type": "boolean",
                        "description": "是否返回完整章节正文（默认 true）。",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回的章节数（1-200，默认 50）。",
                    },
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "health",
            "description": "获取知识图谱运行健康状态、数据版本门禁、实体统计计数及最近备份与体检摘要。参数：无。",
            "inputSchema": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
        {
            "name": "describe_schema",
            "description": "自省知识图谱数据模型：返回全部实体类型与星级、必填/专用字段、状态枚举及关系方向与基数规则。参数：无。",
            "inputSchema": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
        # ---- 写工具（10）----
        {
            "name": "upsert_entity",
            "description": "扁平填表式新增或幂等更新知识图谱实体。label 可选 Server/Project/Service/Issue（Core 奇点仅支持更新）。Service 必须传 parent（所属 Project 或 Server）；其他非 Core 节点未传 parent 时默认挂在奇点下；支持 dry_run=true 仅预检不写库。参数：label(必填，可选 Server/Project/Service/Issue)、name(必填)、parent、key、status、summary、notes、ip、port、project_kind、rank、aliases、dry_run、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "enum": entity_labels, "description": "实体类型。"},
                    "name": {"type": "string", "description": "实体名称（必填）。"},
                    "parent": {"type": "string", "description": "上级节点 id、key、别名或精确名称（Service 必填）。"},
                    "key": {"type": "string", "description": "可选冻结业务键（独立顶层参数，格式如 server:xxx）。"},
                    "status": {"type": "string", "enum": all_statuses, "description": "实体状态（需符合对应类型枚举）。"},
                    "summary": {"type": "string", "description": "1-3 句精炼纯文本摘要。"},
                    "notes": {"type": "string", "description": "详细备注（支持 Markdown）。"},
                    "ip": {"type": "string", "description": "服务器 IP 地址（仅 Server 可写）。"},
                    "port": {"type": "integer", "description": "服务端口（0-65535，仅 Service 可写）。"},
                    "project_kind": {"type": "string", "enum": project_kinds, "description": "项目类型（仅 Project 可写）。"},
                    "rank": {"type": "integer", "description": "星级（0-4：0=奇点，1=恒星，2=行星，3=卫星，4=陨石）。"},
                    "aliases": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "别名数组（不能包含 IP 或 user@IP）。",
                    },
                    "dry_run": {
                        "type": "boolean",
                        "description": "设为 true 时仅执行权限、门禁、寻址与字段校验，不实际写库。",
                    },
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["label", "name"],
                "additionalProperties": False,
            },
        },
        {
            "name": "update_entity",
            "description": "扁平填表式更新已有实体属性、改挂上级 parent 或增删别名（走统一校验与审计）；支持 dry_run=true 仅预检不写库。参数：ref(必填)、name、status、parent、summary、notes、ip、port、project_kind、rank、aliases_add、aliases_remove、dry_run、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "目标实体 id、key、别名或精确名称（必填）。"},
                    "name": {"type": "string", "description": "新名称。"},
                    "status": {"type": "string", "enum": all_statuses, "description": "新状态。"},
                    "parent": {"type": "string", "description": "改挂的新上级节点 id、key、别名或精确名称（同事务替换 ORBITS）。"},
                    "summary": {"type": "string", "description": "新摘要。"},
                    "notes": {"type": "string", "description": "新备注。"},
                    "ip": {"type": "string", "description": "服务器 IP 地址（仅 Server）。"},
                    "port": {"type": "integer", "description": "服务端口（0-65535，仅 Service）。"},
                    "project_kind": {"type": "string", "enum": project_kinds, "description": "项目类型（仅 Project）。"},
                    "rank": {"type": "integer", "description": "新星级（0-4）。"},
                    "aliases_add": {"type": "array", "items": {"type": "string"}, "description": "要追加的别名列表。"},
                    "aliases_remove": {"type": "array", "items": {"type": "string"}, "description": "要移除的别名列表。"},
                    "dry_run": {
                        "type": "boolean",
                        "description": "设为 true 时仅执行权限、门禁、寻址与字段校验，不实际写库。",
                    },
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["ref"],
                "additionalProperties": False,
            },
        },
        {
            "name": "relate",
            "description": "在两个知识图谱实体之间建立关系（ORBITS / DEPENDS_ON / AFFECTS）。参数：type(必填)、from_ref(必填)、to_ref(必填)、quote、cycle_ok、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": rel_types, "description": "关系类型。"},
                    "from_ref": {"type": "string", "description": "起点实体 id、key、别名或精确名称。"},
                    "to_ref": {"type": "string", "description": "终点实体 id、key、别名或精确名称。"},
                    "quote": {"type": "string", "description": "可选关系说明或依据摘要。"},
                    "cycle_ok": {"type": "boolean", "description": "仅对 DEPENDS_ON 生效：设为 true 允许循环依赖。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["type", "from_ref", "to_ref"],
                "additionalProperties": False,
            },
        },
        {
            "name": "unrelate",
            "description": "安全幂等删除两个知识图谱实体之间的指定关系（两端实体必须真实存在，关系原本不存在时返回 deleted=0、already_absent=true）。参数：type(必填)、from_ref(必填)、to_ref(必填)、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": rel_types, "description": "关系类型。"},
                    "from_ref": {"type": "string", "description": "起点实体 id、key、别名或精确名称。"},
                    "to_ref": {"type": "string", "description": "终点实体 id、key、别名或精确名称。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["type", "from_ref", "to_ref"],
                "additionalProperties": False,
            },
        },
        {
            "name": "archive_entity",
            "description": "归档实体：mode='business' 仅置状态为 archived（保留在知识图谱可检索）；mode='trash'（默认）移入回收站。参数：ref(必填)、mode、cascade、reason、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "实体 id、key、别名或精确名称。"},
                    "mode": {
                        "type": "string",
                        "enum": ["business", "trash"],
                        "description": "归档模式：business（业务归档）或 trash（移入回收站，默认 trash）。",
                    },
                    "cascade": {
                        "type": "boolean",
                        "description": "仅 mode='business' 生效：是否连带归档下属节点（默认 false）。",
                    },
                    "reason": {"type": "string", "description": "归档原因说明。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["ref"],
                "additionalProperties": False,
            },
        },
        {
            "name": "restore_entity",
            "description": "从回收站恢复实体到知识图谱活跃视图。参数：ref(必填)、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "回收站实体的 id、key、别名或精确名称。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["ref"],
                "additionalProperties": False,
            },
        },
        {
            "name": "merge_entities",
            "description": "合并同类型重复实体：将 victim 的关系与别名迁移到 survivor，并把 victim 归档为合并记录（不可逆，需 confirm=true）。参数：survivor(必填)、victim(必填)、confirm(必填)、canonical_key、canonical_name、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "survivor": {"type": "string", "description": "保留的主实体 id、key、别名或精确名称。"},
                    "victim": {"type": "string", "description": "被合并的重复实体 id、key、别名或精确名称。"},
                    "confirm": {"type": "boolean", "description": "必填二次确认，必须为 true。"},
                    "canonical_key": {"type": "string", "description": "可选合并后主实体的规范 key。"},
                    "canonical_name": {"type": "string", "description": "可选合并后主实体的规范名称。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["survivor", "victim", "confirm"],
                "additionalProperties": False,
            },
        },
        {
            "name": "create_section",
            "description": "在指定文档（默认 web/notes.md 工作台手记）下新增一个文档章节。参数：heading(必填)、text(必填)、doc_path、title、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string", "description": "章节标题（必填）。"},
                    "text": {"type": "string", "description": "章节 Markdown 正文（必填）。"},
                    "doc_path": {"type": "string", "description": "目标文档相对路径（默认 web/notes.md）。"},
                    "title": {"type": "string", "description": "文档不存在自动创建时的标题（默认 工作台手记）。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["heading", "text"],
                "additionalProperties": False,
            },
        },
        {
            "name": "update_section",
            "description": "更新指定文档章节的正文内容（支持 rev 乐观锁校验）。仅托管方式为 web 的文档章节可直接修改；file 托管文档为只读同步源，直接修改会返回 409。参数：ref(必填)、text(必填)、rev、heading、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "章节 id 或 key（必填）。"},
                    "text": {"type": "string", "description": "新的章节正文（必填）。"},
                    "rev": {"type": "integer", "description": "可选乐观锁版本号。"},
                    "heading": {"type": "string", "description": "可选新标题。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "required": ["ref", "text"],
                "additionalProperties": False,
            },
        },
        {
            "name": "backup_now",
            "description": "立即执行一次知识图谱在线全量手动备份并保存到 backups/manual/ 目录。参数：tag、actor。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tag": {"type": "string", "description": "可选备份标签（1-40 位字母/数字/._-，默认 manual）。"},
                    "actor": {"type": "string", "description": "操作者标识（默认 agent:mcp）。"},
                },
                "additionalProperties": False,
            },
        },
    ]


def list_tools_for_client() -> list[dict]:
    """根据当前 allow_write 开关过滤暴露给客户端的工具列表。"""
    allow_write = get_mcp_config()["allow_write"]
    tools = _tool_schemas()
    if allow_write:
        return tools
    return [tool for tool in tools if tool["name"] not in WRITE_TOOL_SET]


# ---------------------------------------------------------------------------
# 工具执行实现（18 个领域工具）
# ---------------------------------------------------------------------------


def _actor(args: dict) -> str:
    raw = str(args.get("actor") or "").strip()
    return raw or DEFAULT_ACTOR


def _csv_param(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        parts = [str(item).strip() for item in value if str(item).strip()]
        return ",".join(parts) if parts else None
    text = str(value).strip()
    return text or None


def _clean_counts(counts: Any) -> dict:
    if not isinstance(counts, dict):
        return {}
    return {k: v for k, v in counts.items() if k != "solutions"}


def _normalize_server_stats(raw_servers: Any) -> Any:
    if not isinstance(raw_servers, dict):
        return raw_servers
    if not raw_servers:
        return {}
    by_status = raw_servers.get("by_status") if isinstance(raw_servers.get("by_status"), dict) else {}
    cleaned = {k: v for k, v in raw_servers.items() if k not in ("unresolved", "resolved")}
    if "unresolved" in raw_servers or "resolved" in raw_servers or by_status:
        cleaned["online"] = int(by_status.get("online", raw_servers.get("online", 0)) or 0)
        cleaned["offline"] = int(by_status.get("offline", raw_servers.get("offline", 0)) or 0)
        cleaned["archived"] = int(by_status.get("archived", raw_servers.get("archived", 0)) or 0)
        if "active" in raw_servers:
            cleaned["active"] = int(raw_servers["active"] or 0)
        elif "unresolved" in raw_servers:
            cleaned["active"] = int(raw_servers["unresolved"] or 0)
        else:
            active_statuses = set(registry.ENTITY_TYPES["Server"].status.groups.get("active", ("online", "limited")))
            cleaned["active"] = sum(int(v or 0) for k, v in by_status.items() if k in active_statuses)
    return cleaned


def _parse_bool_arg(args: dict, key: str, default: bool = False) -> bool:
    raw = args.get(key, default)
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise GatewayError(f"{key} 必须是布尔值", status=400)
    return raw


def _tool_overview(args: dict) -> dict:
    include_archived = _parse_bool_arg(args, "include_archived", False)
    ov = read.overview(max_rank=2, include_archived=include_archived)
    servers_res = read.list_entities("Server", limit=200)
    projects_res = read.list_entities("Project", status_group="active", limit=200)
    servers = [
        {
            "id": item.get("id"),
            "key": item.get("key"),
            "name": item.get("name"),
            "ip": item.get("ip"),
            "status": item.get("status"),
        }
        for item in servers_res.get("items") or []
        if include_archived or item.get("status") != "archived"
    ]
    active_projects = [
        {
            "id": item.get("id"),
            "key": item.get("key"),
            "name": item.get("name"),
            "project_kind": item.get("project_kind"),
            "status": item.get("status"),
        }
        for item in projects_res.get("items") or []
    ]
    return {
        "servers": servers,
        "active_projects": active_projects,
        "counts": _clean_counts(ov.get("counts")),
        "counts_active": _clean_counts(ov.get("countsActive")),
    }


def _tool_search(args: dict) -> dict:
    raw_query = args.get("query")
    if raw_query is None or not str(raw_query).strip():
        raw_query = args.get("keyword")
    query = str(raw_query or "").strip()
    if not query:
        raise GatewayError("搜索关键词 query 不能为空", status=400)
    raw_limit = args.get("limit", 10)
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
        raise GatewayError("limit 必须是整数（1-50）", status=400)
    limit = max(1, min(raw_limit, 50))
    raw_offset = args.get("offset", 0)
    if raw_offset is None:
        offset = 0
    elif isinstance(raw_offset, bool) or not isinstance(raw_offset, int) or raw_offset < 0:
        raise GatewayError("offset 必须是非负整数", status=400)
    else:
        offset = raw_offset
    include_archived = _parse_bool_arg(args, "include_archived", False)
    types_csv = _csv_param(args.get("types"))
    statuses_csv = _csv_param(args.get("status"))
    res = search_api.search_global(
        q=query,
        limit=limit,
        offset=offset,
        entity_offset=offset,
        section_offset=offset,
        types=types_csv,
        statuses=statuses_csv,
        include_archived=include_archived,
    )
    nodes = []
    for node in res.get("nodes") or []:
        entry = {
            "id": node.get("id"),
            "key": node.get("key"),
            "label": node.get("label"),
            "name": node.get("name"),
            "status": node.get("status"),
            "summary": node.get("summary") or "",
            "match": node.get("match"),
        }
        for opt in ("ip", "port", "server_name", "project_kind"):
            if node.get(opt) not in (None, ""):
                entry[opt] = node[opt]
        nodes.append(entry)

    sections = [
        {
            "id": sec.get("id"),
            "key": sec.get("key"),
            "doc_path": sec.get("path"),
            "heading": sec.get("heading"),
            "snippet": sec.get("snippet") or "",
            "score": sec.get("score"),
        }
        for sec in res.get("sections") or []
    ]
    has_more = bool(res.get("has_more", False))
    return {
        "query": query,
        "keyword": query,
        "nodes": nodes,
        "sections": sections,
        "totals": res.get("totals") or {"nodes": len(nodes), "sections": len(sections)},
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "next_offset": (offset + limit) if has_more else None,
    }


def _find_other_name_matches(sess, text: str, primary_id: str, *, include_archived: bool = False) -> list[dict]:
    """查找与简称 text 同名或同别名的其他候选节点（排除 primary_id）。

    若调用方传入的是带前缀的精确 id/key（如 project:lab-portal），无需查歧义直接返回空。
    """
    if ":" in text:
        return []
    label_clause = "(n:Entity OR n:Archived)" if include_archived else "n:Entity"
    cypher = (
        f"MATCH (n) WHERE {label_clause} AND n.deleted_at IS NULL "
        "AND n.id <> $primary_id "
        "AND (toLower(trim(coalesce(n.name, ''))) = toLower(trim($name)) "
        "     OR ANY(a IN coalesce(n.aliases, []) WHERE toLower(trim(a)) = toLower(trim($name)))) "
        "RETURN n.id AS id, n.key AS key, n.name AS name, n.status AS status, "
        "labels(n) AS labels, n.archived_labels AS archived_labels LIMIT 10"
    )
    try:
        rows = sess.run(cypher, primary_id=primary_id, name=text).data()
    except Exception:  # noqa: BLE001 - 单测 stub 未实现该查询时降级不阻断
        return []
    out: list[dict] = []
    for row in rows or []:
        biz_label = (
            service._business_label(row.get("labels"))
            or service._business_label(row.get("archived_labels") or [])
            or "Entity"
        )
        out.append({
            "id": row.get("id"),
            "key": row.get("key"),
            "label": biz_label,
            "name": row.get("name"),
            "status": row.get("status"),
        })
    return out


def _resolve_ref_or_name(
    ref: str,
    *,
    include_archived: bool = False,
    sess=None,
    strict_ambiguity: bool = True,
) -> str:
    """统一实体引用解析：先走 id/key/aliases，404 未命中时按精确名称（忽略大小写与首尾空白）解析。

    - 恰好命中 1 个且无跨实体同名歧义 → 返回实体唯一 id；
    - 简称（不含 ':'）同时命中主实体与其他同名/同别名实体且 strict_ambiguity=True → 抛出 AmbiguousRef（409），防止写错对象；
    - 命中 0 个 → 抛出 404 GatewayError（由外层附带中文 fix_hint）。
    """
    text = str(ref or "").strip()
    if not text:
        raise GatewayError("实体引用不能为空", status=400)

    if sess is None:
        with service._session() as owned_sess:
            return _resolve_ref_or_name(
                text,
                include_archived=include_archived,
                sess=owned_sess,
                strict_ambiguity=strict_ambiguity,
            )

    try:
        node, label = resolve.resolve_ref(sess, text, include_archived=include_archived)
        primary_id = str(node["id"])
        if strict_ambiguity and ":" not in text:
            others = _find_other_name_matches(sess, text, primary_id, include_archived=include_archived)
            if others:
                primary_cand = {
                    "id": primary_id,
                    "key": node.get("key"),
                    "label": label,
                    "name": node.get("name"),
                    "status": node.get("status"),
                }
                raise AmbiguousRef(text, [primary_cand, *others])
        return primary_id
    except GatewayError as exc:
        if exc.status != 404:
            raise

    if include_archived:
        cypher = (
            "MATCH (n) WHERE (n:Entity OR n:Archived) AND n.deleted_at IS NULL "
            "AND toLower(trim(coalesce(n.name, ''))) = toLower(trim($name)) "
            "RETURN n.id AS id, n.key AS key, n.name AS name, labels(n) AS labels, "
            "n.archived_labels AS archived_labels LIMIT 10"
        )
    else:
        cypher = (
            "MATCH (n:Entity) WHERE n.deleted_at IS NULL "
            "AND toLower(trim(coalesce(n.name, ''))) = toLower(trim($name)) "
            "RETURN n.id AS id, n.key AS key, n.name AS name, labels(n) AS labels LIMIT 10"
        )
    rows = sess.run(cypher, name=text).data()
    if len(rows) == 1:
        row = rows[0]
        node_id = str(row.get("id") or "").strip()
        if node_id:
            return node_id
    if len(rows) > 1:
        candidates = []
        for row in rows:
            biz_label = (
                service._business_label(row.get("labels"))
                or service._business_label(row.get("archived_labels"))
                or ""
            )
            candidates.append({
                "id": row.get("id"),
                "key": row.get("key"),
                "label": biz_label,
                "name": row.get("name"),
            })
        raise AmbiguousRef(text, candidates)
    raise GatewayError(f"节点不存在：{text}", status=404)


def _tool_get_context(args: dict) -> dict:
    ref = str(args.get("ref") or "").strip()
    if not ref:
        raise GatewayError("实体引用 ref 不能为空", status=400)

    raw_max_notes = args.get("max_notes_chars", 2000)
    if raw_max_notes is None:
        max_notes_chars = 2000
    elif isinstance(raw_max_notes, bool) or not isinstance(raw_max_notes, int) or raw_max_notes < 0:
        raise GatewayError("max_notes_chars 必须是非负整数（默认 2000，0 返回全文）", status=400)
    else:
        max_notes_chars = raw_max_notes

    compact = _parse_bool_arg(args, "compact", False)
    include_archived = _parse_bool_arg(args, "include_archived", False)

    issue_active = list(registry.ENTITY_TYPES["Issue"].status.groups.get("active", ())) or ["open", "unfixed"]

    with service._session() as sess:
        node_id = _resolve_ref_or_name(ref, sess=sess, strict_ambiguity=False)
        found = service._node_by_id(sess, node_id)
        if found is None:
            raise GatewayError(f"节点不存在：{ref}", status=404)
        node, label = found
        node_id = str(node.get("id") or node_id)
        other_matches = _find_other_name_matches(sess, ref, node_id)

        entity_props = read._clean_props(dict(node))
        entity_props["id"] = node_id
        entity_props["key"] = node.get("key")
        entity_props["label"] = label
        entity_props["name"] = node.get("name") or node_id
        entity_props["rank"] = service._node_rank(node, label)
        if label == "Service":
            host = service._resolve_service_host(sess, node_id)
            entity_props["server_name"] = host["name"] if host else None
            entity_props["host"] = host["id"] if host else None

        raw_notes = entity_props.get("notes")
        notes_truncated = False
        notes_total_chars = len(raw_notes) if isinstance(raw_notes, str) else 0
        if compact:
            entity_props.pop("notes", None)
            notes_truncated = False
        elif isinstance(raw_notes, str) and max_notes_chars > 0 and notes_total_chars > max_notes_chars:
            entity_props["notes"] = raw_notes[:max_notes_chars]
            notes_truncated = True

        parent_info = None
        if label != "Core":
            p_row = sess.run(
                "MATCH (n:Entity {id:$id})-[:ORBITS]->(p:Entity) WHERE p.deleted_at IS NULL "
                "RETURN p.id AS id, p.key AS key, "
                "head([x IN labels(p) WHERE x IN " + read._ENTITY_LITERAL + "]) AS label, "
                "coalesce(p.name, p.key, p.id) AS name, p.status AS status, p.rank AS rank LIMIT 1",
                id=node_id,
            ).single()
            if p_row is not None:
                parent_info = read._jsonable(dict(p_row))

        child_rows = sess.run(
            "MATCH (c:Entity)-[:ORBITS]->(n:Entity {id:$id}) WHERE c.deleted_at IS NULL "
            "RETURN c.id AS id, c.key AS key, "
            "head([x IN labels(c) WHERE x IN " + read._ENTITY_LITERAL + "]) AS label, "
            "coalesce(c.name, c.key, c.id) AS name, "
            "c.status AS status, c.port AS port, c.ip AS ip, c.summary AS summary, c.rank AS rank "
            "ORDER BY coalesce(c.rank, 9), coalesce(c.name, c.id)",
            id=node_id,
        ).data()

        children_by_type: dict[str, list[dict]] = {}
        for row in child_rows:
            if not include_archived and row.get("status") == "archived":
                continue
            child_label = str(row.get("label") or "Unknown")
            child_item: dict[str, Any] = {
                "id": row.get("id"),
                "key": row.get("key"),
                "label": child_label,
                "name": row.get("name"),
                "status": row.get("status"),
            }
            if row.get("port") is not None:
                child_item["port"] = row.get("port")
            if row.get("ip") is not None:
                child_item["ip"] = row.get("ip")
            if not compact:
                child_item["summary"] = row.get("summary") or ""
                child_item["rank"] = row.get("rank")
            children_by_type.setdefault(child_label, []).append(child_item)

        issue_rows = sess.run(
            "MATCH (i:Entity:Issue) WHERE i.deleted_at IS NULL AND coalesce(i.status, '') IN $active "
            "AND (EXISTS { MATCH (i)-[:ORBITS]->(n:Entity {id:$id}) } "
            "     OR EXISTS { MATCH (i)-[:AFFECTS]->(n:Entity {id:$id}) }) "
            "RETURN DISTINCT i.id AS id, i.key AS key, coalesce(i.name, i.id) AS name, "
            "i.status AS status, i.summary AS summary "
            "ORDER BY coalesce(i.name, i.id)",
            id=node_id,
            active=issue_active,
        ).data()
        unresolved_issues = [
            {
                "id": row.get("id"),
                "key": row.get("key"),
                "name": row.get("name"),
                "status": row.get("status"),
                "summary": row.get("summary") or "",
            }
            for row in issue_rows
        ]

        lateral_rows = sess.run(
            "MATCH (n:Entity {id:$id})-[r:DEPENDS_ON|AFFECTS]-(m:Entity) WHERE m.deleted_at IS NULL "
            "RETURN type(r) AS type, "
            "CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, "
            "m.id AS id, m.key AS key, "
            "head([x IN labels(m) WHERE x IN " + read._ENTITY_LITERAL + "]) AS label, "
            "coalesce(m.name, m.key, m.id) AS name, m.status AS status, r.quote AS quote "
            "ORDER BY type, direction, name",
            id=node_id,
        ).data()
        lateral_relations = [read._jsonable(dict(row)) for row in lateral_rows]

    # 关联文档片段预览（compact=True 时跳过全文检索并直接返回空列表）
    sections_preview: list[dict] = []
    if not compact:
        search_kw = str(entity_props.get("name") or "").strip()
        if search_kw:
            try:
                sec_res = search_api.search_global(q=search_kw, limit=5)
                for sec in sec_res.get("sections") or []:
                    sections_preview.append({
                        "id": sec.get("id"),
                        "key": sec.get("key"),
                        "doc_path": sec.get("path"),
                        "heading": sec.get("heading"),
                        "snippet": sec.get("snippet") or "",
                    })
            except Exception:  # noqa: BLE001
                sections_preview = []

    out: dict[str, Any] = {
        "entity": entity_props,
        "notes_truncated": notes_truncated,
        "notes_total_chars": notes_total_chars,
        "parent": parent_info,
        "children_by_type": children_by_type,
        "unresolved_issues": unresolved_issues,
        "lateral_relations": lateral_relations,
        "sections": sections_preview,
    }
    if other_matches:
        brief = "、".join(
            f"{m.get('label')}:{m.get('name')}({m.get('id')})"
            for m in other_matches[:5]
        )
        out["other_matches"] = other_matches
        out["ambiguity_hint"] = (
            f"另检测到 {len(other_matches)} 个同名或同别名实体（{brief}），"
            "如需查看或修改特定实体请使用唯一 id 或带前缀 key。"
        )
    return out


def _tool_list_entities(args: dict) -> dict:
    label = str(args.get("label") or "").strip()
    status = str(args.get("status") or "").strip() or None
    raw_limit = args.get("limit", 50)
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
        raise GatewayError("limit 必须是整数", status=400)
    limit = max(1, min(raw_limit, 200))

    if label:
        return read.list_entities(label, status=status, limit=limit)

    items: list[dict] = []
    total = 0
    for ent_label in ("Server", "Project", "Service", "Issue", "Core"):
        if status and status not in (registry.STATUS_ENUMS.get(ent_label) or ()):
            continue
        res = read.list_entities(ent_label, status=status, limit=limit)
        total += int(res.get("total") or 0)
        for item in res.get("items") or []:
            if len(items) < limit:
                items.append(item)
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "has_more": total > len(items),
    }


def _tool_list_documents(args: dict) -> dict:
    raw_query = args.get("query")
    if raw_query is None or not str(raw_query).strip():
        raw_query = args.get("q")
    q = str(raw_query or "").strip()
    raw_limit = args.get("limit", 50)
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
        raise GatewayError("limit 必须是整数", status=400)
    limit = max(1, min(raw_limit, 200))
    raw_offset = args.get("offset", 0)
    if raw_offset is None:
        offset = 0
    elif isinstance(raw_offset, bool) or not isinstance(raw_offset, int) or raw_offset < 0:
        raise GatewayError("offset 必须是非负整数", status=400)
    else:
        offset = raw_offset
    include_archived = _parse_bool_arg(args, "include_archived", False)
    res = read.list_documents(
        q=q,
        archived="all" if include_archived else "active",
        limit=limit,
        offset=offset,
    )
    has_more = bool(res.get("has_more", False))
    return {
        **res,
        "limit": int(res.get("limit", limit)),
        "offset": int(res.get("offset", offset)),
        "has_more": has_more,
        "next_offset": (offset + limit) if has_more else None,
    }


def _tool_get_document(args: dict) -> dict:
    raw_path = args.get("path")
    if raw_path is None or not str(raw_path).strip():
        raw_path = args.get("ref")
    path = str(raw_path or "").strip()
    if not path:
        raise GatewayError("文档路径 path 不能为空", status=400)
    include_text = bool(args.get("include_text", True))
    raw_limit = args.get("limit", 50)
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
        raise GatewayError("limit 必须是整数", status=400)
    limit = max(1, min(raw_limit, 200))
    doc = read.get_document(path)
    secs = read.document_sections(path, include_text=include_text, limit=limit)
    return {
        "document": doc,
        "sections": secs.get("items") or [],
        "total": int(secs.get("total") or 0),
        "limit": secs.get("limit", limit),
        "has_more": bool(secs.get("has_more", False)),
    }


def _tool_health(_args: dict) -> dict:
    if not GATE.ready:
        GATE.ensure_ready_sync()
    st = stats.stats()
    try:
        bk = backups.list_backups()
        backups_summary = {
            "counts": bk.get("counts"),
            "config": bk.get("config"),
            "latest_auto": bk["auto"][0] if bk.get("auto") else None,
            "latest_manual": bk["manual"][0] if bk.get("manual") else None,
        }
    except Exception:  # noqa: BLE001
        backups_summary = None
    return {
        "status": "ok" if GATE.ready else "degraded",
        "degraded": not GATE.ready,
        "schema_gate": GATE.snapshot(),
        "counts": _clean_counts(st.get("counts")),
        "counts_active": _clean_counts(st.get("counts_active")),
        "issues": st.get("issues"),
        "servers": _normalize_server_stats(st.get("servers")),
        "documents": st.get("documents"),
        "sections": st.get("sections"),
        "recent_health": st.get("health"),
        "recent_backup": st.get("backup"),
        "backups_summary": backups_summary,
        "mcp": get_mcp_config(),
    }


_COMMON_ENTITY_FIELDS = frozenset({"name", "status", "rank", "summary", "notes", "pin_x", "pin_y", "aliases"})

_REL_DESCRIPTIONS: dict[str, str] = {
    "ORBITS": "单亲主干归属关系（围绕/下辖）：每个非奇点实体最多 1 条出边，上级星级必须小于或等于下级，禁止成环。",
    "DEPENDS_ON": "横向依赖关系：默认禁止成环，若业务确需双向或循环依赖可显式传 cycle_ok=true。",
    "AFFECTS": "故障影响关系：由 Issue 指向受影响的 Core、Server、Project 或 Service。",
}


_MCP_HIDDEN_FIELDS = frozenset({"pin_x", "pin_y"})


def _tool_describe_schema(_args: dict) -> dict:
    entities: list[dict] = []
    for label in registry.ENTITY_LABELS:
        spec = registry.ENTITY_TYPES[label]
        writable = [f.name for f in spec.fields if not f.readonly and f.name not in _MCP_HIDDEN_FIELDS]
        entry: dict[str, Any] = {
            "label": spec.label,
            "label_zh": spec.label_zh,
            "rank": registry.DEFAULT_RANKS[spec.label],
            "required_fields": [f.name for f in spec.fields if f.required],
            "writable_fields": writable,
            "special_fields": [
                fname for fname in writable
                if fname not in _COMMON_ENTITY_FIELDS
            ],
            "status_enum": list(spec.status.values),
            "status_groups": {
                group: list(spec.status.groups.get(group, ()))
                for group in ("active", "resolved", "archived")
            },
        }
        if spec.label == "Project":
            entry["project_kinds"] = list(registry.PROJECT_KINDS)
        entities.append(entry)

    relations: list[dict] = []
    for rel_name in registry.GENERIC_REL_TYPES:
        rule = registry.RELATIONS[rel_name]
        relations.append({
            "type": rule.name,
            "from_labels": list(rule.from_labels),
            "to_labels": list(rule.to_labels),
            "max_out": rule.max_out,
            "max_in": rule.max_in,
            "acyclic": bool(rule.acyclic),
            "description": _REL_DESCRIPTIONS.get(rule.name) or f"{rule.label_zh}（反向：{rule.label_zh_rev}）",
        })

    return {
        "schema_version": registry.SCHEMA_VERSION,
        "entities": entities,
        "relations": relations,
    }


# ---- 写工具实现 ----

_ENTITY_PROP_KEYS = ("name", "status", "summary", "notes", "ip", "port", "project_kind", "rank", "aliases")


def _parse_dry_run(args: dict) -> bool:
    raw = args.get("dry_run", False)
    if not isinstance(raw, bool):
        raise GatewayError("dry_run 必须是布尔值", status=400)
    return raw


def _tool_upsert_entity(args: dict) -> dict:
    label = str(args.get("label") or "").strip()
    if not label:
        raise GatewayError("必须提供实体类型 label", status=400)
    dry_run = _parse_dry_run(args)
    props = {k: args[k] for k in _ENTITY_PROP_KEYS if k in args and args[k] is not None}
    key_hint = args.get("key")
    parent_arg = str(args.get("parent") or "").strip()

    registry.validate_label(label)
    if label == "Core" and "rank" in props and props["rank"] != 0:
        raise GatewayError("Core 奇点的星级必须固定为 0", status=400, label="Core")
    if label == "Core" and parent_arg:
        raise GatewayError("0级奇点（Core）是宇宙根节点，不能设置上级 parent", status=400, label="Core")
    cleaned = registry.validate_entity(label, props)
    if key_hint and label not in registry.RECORD_LABELS:
        if not str(key_hint).startswith(identity.KEY_PREFIX[label] + ":"):
            raise GatewayError("key 前缀与 label 不匹配", status=400, label=label)
    if cleaned.get("aliases"):
        service._normalize_aliases(cleaned.get("aliases"))

    resolved_parent: str | None = None
    if dry_run:
        if parent_arg:
            with service._session() as sess:
                resolved_parent = _resolve_ref_or_name(parent_arg, sess=sess)
                p_found = service._node_by_id(sess, resolved_parent)
                if p_found is not None:
                    p_node, p_label = p_found
                    p_rank = service._node_rank(p_node, p_label)
                    target_rank = int(cleaned["rank"]) if cleaned.get("rank") is not None else registry.DEFAULT_RANKS[label]
                    if p_rank > target_rank:
                        raise Conflict(
                            f"星级倒挂：上级 {resolved_parent}（rank={p_rank}）不能低于下级（rank={target_rank}），请先调整星级",
                            code="rank_conflict",
                            label=label,
                        )
        elif label == "Service":
            existing = None
            if key_hint:
                with service._session() as sess:
                    existing = service._by_key(sess, str(key_hint))
            if existing is None:
                raise GatewayError("新建 Service 必须提供 parent（所属 Project 或 Server）", status=400, label="Service")
        return {
            "dry_run": True,
            "valid": True,
            "action": "upsert",
            "label": label,
            "resolved_ref": None,
            "resolved_parent": resolved_parent,
            "properties": cleaned,
        }

    if parent_arg:
        resolved_parent = _resolve_ref_or_name(parent_arg)
    return service.upsert_entity(
        label,
        props,
        actor=_actor(args),
        key_hint=key_hint,
        parent=resolved_parent,
    )


def _tool_update_entity(args: dict) -> dict:
    ref = str(args.get("ref") or "").strip()
    if not ref:
        raise GatewayError("必须提供目标实体引用 ref", status=400)
    dry_run = _parse_dry_run(args)
    prop_keys = ("name", "status", "summary", "notes", "ip", "port", "project_kind", "rank")
    props = {k: args[k] for k in prop_keys if k in args and args[k] is not None}
    parent_arg = str(args.get("parent") or "").strip()
    aliases_add = args.get("aliases_add")
    aliases_remove = args.get("aliases_remove")

    if dry_run:
        with service._session() as sess:
            resolved_ref = _resolve_ref_or_name(ref, sess=sess)
            found = service._node_by_id(sess, resolved_ref)
            if found is None:
                raise GatewayError(f"节点不存在：{ref}", status=404)
            node, label = found
            if label == "Core":
                if parent_arg:
                    raise GatewayError("0级奇点（Core）是宇宙根节点，不能设置上级 parent", status=400, label="Core")
                if "rank" in props and props["rank"] != 0:
                    raise GatewayError("0级奇点（Core）的星级固定为 0，不可修改", status=400, label="Core")
            old = dict(node)
            merged = {
                item: old.get(item)
                for item in registry.PROP_TYPES[label]
                if old.get(item) is not None and item not in ("server_name",)
            }
            merged.update(props)
            merged.pop("aliases", None)
            cleaned = registry.validate_entity(label, merged)
            cleaned.pop("server_name", None)
            if aliases_add is not None:
                service._normalize_aliases(aliases_add)
            if aliases_remove is not None:
                service._normalize_removed_aliases(aliases_remove)

            resolved_parent: str | None = None
            new_rank = 0 if label == "Core" else (
                int(cleaned["rank"]) if cleaned.get("rank") is not None else service._node_rank(node, label)
            )
            if label != "Core" and parent_arg:
                resolved_parent = _resolve_ref_or_name(parent_arg, sess=sess)
                if resolved_parent == resolved_ref:
                    raise GatewayError("禁止自环（不能围绕自身）", status=400, label=label)
                p_found = service._node_by_id(sess, resolved_parent)
                if p_found is not None:
                    p_node, p_label = p_found
                    p_rank = service._node_rank(p_node, p_label)
                    if p_rank > new_rank:
                        raise Conflict(
                            f"星级倒挂：上级 {resolved_parent}（rank={p_rank}）不能低于下级（rank={new_rank}），请先调整星级",
                            code="rank_conflict",
                            label=label,
                        )
        return {
            "dry_run": True,
            "valid": True,
            "action": "update",
            "label": label,
            "resolved_ref": resolved_ref,
            "resolved_parent": resolved_parent,
            "properties": cleaned,
        }

    resolved_ref = _resolve_ref_or_name(ref)
    resolved_parent = _resolve_ref_or_name(parent_arg) if parent_arg else None
    return service.update_entity(
        resolved_ref,
        props,
        actor=_actor(args),
        aliases_add=aliases_add,
        aliases_remove=aliases_remove,
        parent=resolved_parent,
    )


def _tool_relate(args: dict) -> dict:
    rel_type = str(args.get("type") or "").strip()
    from_ref = str(args.get("from_ref") or "").strip()
    to_ref = str(args.get("to_ref") or "").strip()
    if not rel_type or not from_ref or not to_ref:
        raise GatewayError("建立关系必须提供 type、from_ref 与 to_ref", status=400)
    resolved_from = _resolve_ref_or_name(from_ref)
    resolved_to = _resolve_ref_or_name(to_ref)
    evidence: dict[str, Any] = {}
    if args.get("quote") is not None:
        evidence["quote"] = str(args["quote"])
    if args.get("cycle_ok") is not None:
        evidence["cycle_ok"] = bool(args["cycle_ok"])
    return service.create_relation(rel_type, resolved_from, resolved_to, evidence=evidence, actor=_actor(args))


def _tool_unrelate(args: dict) -> dict:
    rel_type = str(args.get("type") or "").strip()
    from_ref = str(args.get("from_ref") or "").strip()
    to_ref = str(args.get("to_ref") or "").strip()
    if not rel_type or not from_ref or not to_ref:
        raise GatewayError("删除关系必须提供 type、from_ref 与 to_ref", status=400)
    resolved_from = _resolve_ref_or_name(from_ref)
    resolved_to = _resolve_ref_or_name(to_ref)
    try:
        res = service.delete_relation(rel_type, resolved_from, resolved_to, actor=_actor(args))
    except GatewayError as exc:
        if exc.status == 404 and "关系不存在" in str(exc):
            return {
                "deleted": 0,
                "already_absent": True,
                "type": rel_type,
                "from": resolved_from,
                "to": resolved_to,
                "from_id": resolved_from,
                "to_id": resolved_to,
            }
        raise
    deleted_cnt = int(res.get("deleted", 1))
    from_id = str(res.get("from") or resolved_from)
    to_id = str(res.get("to") or resolved_to)
    return {
        **res,
        "type": rel_type,
        "from": from_id,
        "to": to_id,
        "from_id": from_id,
        "to_id": to_id,
        "deleted": deleted_cnt,
        "already_absent": deleted_cnt == 0,
    }


def _tool_archive_entity(args: dict) -> dict:
    ref = str(args.get("ref") or "").strip()
    if not ref:
        raise GatewayError("必须提供目标实体引用 ref", status=400)
    mode = str(args.get("mode") or "trash").strip().lower()
    if mode not in ("business", "trash"):
        raise GatewayError("mode 只能是 business 或 trash", status=400)
    resolved_ref = _resolve_ref_or_name(ref)
    reason = str(args.get("reason") or "")
    actor = _actor(args)
    if mode == "business":
        return service.archive_business(resolved_ref, cascade=bool(args.get("cascade", False)), actor=actor, reason=reason)
    return service.archive_entity(resolved_ref, actor=actor, reason=reason)


def _tool_restore_entity(args: dict) -> dict:
    ref = str(args.get("ref") or "").strip()
    if not ref:
        raise GatewayError("必须提供回收站实体引用 ref", status=400)
    resolved_ref = _resolve_ref_or_name(ref, include_archived=True)
    with service._session() as sess:
        active = service._node_by_id(sess, resolved_ref)
    if active is not None:
        node, label = active
        name = node.get("name") or resolved_ref
        raise GatewayError(
            f"实体 {label}:{name}（{resolved_ref}）当前处于活跃在用状态（不在回收站中），无需恢复",
            status=409,
            code="already_active",
        )
    return service.restore_entity(resolved_ref, actor=_actor(args))


def _tool_merge_entities(args: dict) -> dict:
    survivor = str(args.get("survivor") or "").strip()
    victim = str(args.get("victim") or "").strip()
    confirm = args.get("confirm")
    if confirm is not True:
        raise GatewayError("合并实体不可逆，必须显式传入 confirm=true 进行二次确认", status=400)
    if not survivor or not victim:
        raise GatewayError("合并实体必须提供 survivor 与 victim", status=400)
    resolved_survivor = _resolve_ref_or_name(survivor)
    resolved_victim = _resolve_ref_or_name(victim)
    return service.merge_entities(
        resolved_survivor,
        resolved_victim,
        actor=_actor(args),
        canonical_key=str(args.get("canonical_key") or ""),
        canonical_name=str(args.get("canonical_name") or ""),
    )


def _tool_create_section(args: dict) -> dict:
    heading = str(args.get("heading") or "")
    text = args.get("text")
    if text is None:
        raise GatewayError("章节正文 text 不能为空", status=400)
    doc_path = str(args.get("doc_path") or "web/notes.md").strip() or "web/notes.md"
    title = str(args.get("title") or "工作台手记").strip() or "工作台手记"
    return service.create_section(doc_path, heading, str(text), title=title, actor=_actor(args))


def _tool_update_section(args: dict) -> dict:
    ref = str(args.get("ref") or "").strip()
    if not ref:
        raise GatewayError("必须提供章节引用 ref", status=400)
    text = args.get("text")
    if text is None:
        raise GatewayError("必须提供新的章节正文 text", status=400)
    return service.update_section(
        ref,
        str(text),
        rev=args.get("rev"),
        heading=args.get("heading"),
        actor=_actor(args),
    )


def _tool_backup_now(args: dict) -> dict:
    tag = str(args.get("tag") or "manual").strip() or "manual"
    return backups.create_manual_backup(tag=tag, actor=_actor(args))


_TOOL_HANDLERS = {
    "overview": _tool_overview,
    "search": _tool_search,
    "get_context": _tool_get_context,
    "list_entities": _tool_list_entities,
    "list_documents": _tool_list_documents,
    "get_document": _tool_get_document,
    "health": _tool_health,
    "describe_schema": _tool_describe_schema,
    "upsert_entity": _tool_upsert_entity,
    "update_entity": _tool_update_entity,
    "relate": _tool_relate,
    "unrelate": _tool_unrelate,
    "archive_entity": _tool_archive_entity,
    "restore_entity": _tool_restore_entity,
    "merge_entities": _tool_merge_entities,
    "create_section": _tool_create_section,
    "update_section": _tool_update_section,
    "backup_now": _tool_backup_now,
}


# ---------------------------------------------------------------------------
# 时间戳统一规范化（秒级 UTC ISO-8601：YYYY-MM-DDTHH:MM:SSZ）
# ---------------------------------------------------------------------------

_UNIX_TS_MIN = 1_000_000_000
_UNIX_TS_MAX = 4_102_444_800
_ISO_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$"
)


def _is_timestamp_field(key: str) -> bool:
    lowered = key.lower()
    return lowered.endswith("_at") or lowered in ("timestamp", "time")


def _normalize_timestamp_value(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, (int, float)):
        if _UNIX_TS_MIN <= value <= _UNIX_TS_MAX:
            try:
                return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (OverflowError, OSError, ValueError):
                return value
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return value
        match = _ISO_TS_RE.match(text)
        if not match:
            return value
        date_part, time_part, _frac, tz_part = match.groups()
        if not tz_part or tz_part == "Z":
            tz_norm = "+00:00"
        elif len(tz_part) == 5 and tz_part[0] in ("+", "-"):
            tz_norm = f"{tz_part[:3]}:{tz_part[3:]}"
        else:
            tz_norm = tz_part
        try:
            dt = datetime.fromisoformat(f"{date_part}T{time_part}{tz_norm}")
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, OverflowError):
            return value
    return value


def _normalize_timestamps(obj: Any) -> Any:
    """递归将返回值中的时间字段统一规范化为秒级 UTC ISO-8601（YYYY-MM-DDTHH:MM:SSZ）。"""
    if isinstance(obj, dict):
        normalized: dict[Any, Any] = {}
        for key, value in obj.items():
            if isinstance(key, str) and _is_timestamp_field(key) and not isinstance(value, (dict, list, tuple)):
                normalized[key] = _normalize_timestamp_value(value)
            else:
                normalized[key] = _normalize_timestamps(value)
        return normalized
    if isinstance(obj, list):
        return [_normalize_timestamps(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(_normalize_timestamps(item) for item in obj)
    return obj


# ---------------------------------------------------------------------------
# JSON-RPC 2.0 调度与 HTTP 路由
# ---------------------------------------------------------------------------


def _rpc_ok(req_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_err(req_id, code: int, message: str, data: dict | None = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _tool_result(payload: dict, *, is_error: bool = False) -> dict:
    if isinstance(payload, dict):
        wrapped = {"ok": not is_error, **payload}
        wrapped["ok"] = not is_error
    else:
        wrapped = {"ok": not is_error, "data": payload}
    normalized = _normalize_timestamps(wrapped)
    serialized = json.dumps(normalized, ensure_ascii=False, default=str)
    structured = json.loads(serialized)
    return {
        "content": [{"type": "text", "text": serialized}],
        "structuredContent": structured,
        "isError": is_error,
    }


async def _handle_tools_call(params: dict) -> dict:
    name = str(params.get("name") or "").strip()
    arguments = params.get("arguments")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        err_payload = enrich_error_payload(400, "工具参数 arguments 必须是 JSON 对象", code="invalid_arguments")
        return _tool_result(err_payload, is_error=True)

    handler = _TOOL_HANDLERS.get(name)
    if handler is None:
        err_payload = {
            "detail": f"未知工具：{name}",
            "code": "unknown_tool",
            "fix_hint": "请先调用 tools/list 获取当前可用的知识图谱工具列表。",
            "available_tools": [t["name"] for t in list_tools_for_client()],
        }
        return _tool_result(err_payload, is_error=True)

    # 严格校验参数名：拒绝不识别的未知参数（允许正式 schema 属性 + 兼容别名），避免静默忽略误导调用方
    tool_def = next((t for t in _tool_schemas() if t["name"] == name), None)
    if tool_def is not None:
        declared_props = list((tool_def.get("inputSchema") or {}).get("properties", {}).keys())
        compat_keys = set(_COMPAT_ARG_ALIASES.get(name, {}).keys())
        allowed_keys = set(declared_props) | compat_keys
        unknown_keys = sorted(str(k) for k in arguments.keys() if k not in allowed_keys)
        if unknown_keys:
            allowed_text = "、".join(declared_props) if declared_props else "（本工具无需参数）"
            err_payload = {
                "detail": f"工具 {name} 不支持参数：{', '.join(unknown_keys)}",
                "code": "unknown_arguments",
                "unknown_arguments": unknown_keys,
                "allowed_arguments": declared_props,
                "fix_hint": f"请移除未知参数（{', '.join(unknown_keys)}）；{name} 支持的参数为：{allowed_text}。",
            }
            return _tool_result(err_payload, is_error=True)

    if name in WRITE_TOOL_SET:
        if not get_mcp_config()["allow_write"]:
            err_payload = {
                "detail": "知识图谱 MCP 当前处于只读模式，写入工具已禁用。",
                "code": "mcp_read_only",
                "fix_hint": "如需通过 MCP 修改知识图谱，请在管理页开启 MCP 写入开关。",
            }
            return _tool_result(err_payload, is_error=True)
        if not await GATE.ensure_ready():
            err_payload = enrich_error_payload(503, GATE.write_block_reason(), code="schema_gate")
            return _tool_result(err_payload, is_error=True)

    hint_label = str(arguments.get("label") or "") if name == "upsert_entity" else ""
    try:
        res = await asyncio.to_thread(handler, arguments)
        return _tool_result(res, is_error=False)
    except AmbiguousRef as exc:
        err_payload = enrich_error_payload(
            exc.status,
            str(exc),
            code=exc.code,
            label=getattr(exc, "label", "") or hint_label,
            candidates=list(getattr(exc, "candidates", [])),
        )
        return _tool_result(err_payload, is_error=True)
    except GatewayError as exc:
        err_payload = enrich_error_payload(
            exc.status,
            str(exc),
            code=getattr(exc, "code", ""),
            label=getattr(exc, "label", "") or hint_label,
        )
        return _tool_result(err_payload, is_error=True)
    except SchemaError as exc:
        err_payload = enrich_error_payload(
            400,
            str(exc),
            code="validation_error",
            label=getattr(exc, "label", "") or hint_label,
        )
        return _tool_result(err_payload, is_error=True)
    except Exception as exc:  # noqa: BLE001 - 工具异常不返回 500 崩溃，转为清晰中文 isError
        err_payload = enrich_error_payload(
            500,
            f"执行工具 {name} 失败：{str(exc)[:300]}",
            code="internal_error",
            label=hint_label,
        )
        return _tool_result(err_payload, is_error=True)


async def _dispatch_single(msg: Any) -> dict | None:
    """处理单条 JSON-RPC 2.0 消息；通知类请求返回 None（由外层回 202）。"""
    if not isinstance(msg, dict):
        return _rpc_err(None, -32600, "非法的 JSON-RPC 2.0 请求对象")

    has_id = "id" in msg and msg.get("id") is not None
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params")

    if msg.get("jsonrpc") != "2.0" or not isinstance(method, str) or not method.strip():
        if not has_id:
            return None
        return _rpc_err(req_id, -32600, "缺少合法的 jsonrpc='2.0' 或 method 字段")

    # 通知（无 id 或 notifications/*）→ 202 Accepted
    if not has_id or method.startswith("notifications/"):
        return None

    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_err(req_id, -32602, "params 必须是 JSON 对象")

    if method == "initialize":
        client_ver = params.get("protocolVersion")
        proto = str(client_ver).strip() if isinstance(client_ver, str) and client_ver.strip() else DEFAULT_PROTOCOL_VERSION
        return _rpc_ok(
            req_id,
            {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": True}},
                "serverInfo": dict(SERVER_INFO),
                "instructions": "知识图谱读写工具集：建议修改前先用 describe_schema / overview / search / get_context 核对数据模型与实体信息；读写工具均支持 id、key、别名或精确名称寻址，写操作可先用 dry_run=true 预检。",
            },
        )

    if method == "ping":
        return _rpc_ok(req_id, {})

    if method == "tools/list":
        return _rpc_ok(req_id, {"tools": list_tools_for_client()})

    if method == "tools/call":
        result = await _handle_tools_call(params)
        return _rpc_ok(req_id, result)

    return _rpc_err(req_id, -32601, f"不支持的方法：{method}")


@router.post("/mcp", include_in_schema=False)
@router.post("/mcp/", include_in_schema=False)
async def mcp_post(request: Request):
    """MCP Streamable-HTTP JSON-RPC 2.0 入口。"""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse(_rpc_err(None, -32700, "JSON 解析失败"), status_code=400)

    if isinstance(body, list):
        if not body:
            return JSONResponse(_rpc_err(None, -32600, "空的 JSON-RPC 批处理请求"), status_code=400)
        responses = []
        for item in body:
            reply = await _dispatch_single(item)
            if reply is not None:
                responses.append(reply)
        if not responses:
            return Response(status_code=202)
        return JSONResponse(responses, status_code=200)

    reply = await _dispatch_single(body)
    if reply is None:
        return Response(status_code=202)
    return JSONResponse(reply, status_code=200)


@router.delete("/mcp", include_in_schema=False)
@router.delete("/mcp/", include_in_schema=False)
async def mcp_delete():
    """结束 MCP Streamable-HTTP 会话（无状态服务端直接返回 200）。"""
    return JSONResponse({"ok": True, "detail": "知识图谱 MCP 会话已关闭"}, status_code=200)


@router.get("/mcp", include_in_schema=False)
@router.get("/mcp/", include_in_schema=False)
async def mcp_get():
    """拒绝 GET 请求并给出明确中文协议提示。"""
    return JSONResponse(
        {"detail": "知识图谱 MCP 仅支持 POST JSON-RPC 2.0 请求，请改用 POST /mcp/"},
        status_code=405,
        headers={"Allow": "POST, DELETE"},
    )
