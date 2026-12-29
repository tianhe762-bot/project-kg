"""内置知识图谱 MCP 服务（Streamable HTTP /mcp/，JSON-RPC 2.0，纯 SQLite 驱动）。"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import config, db
from .v2 import backups, read, registry as schema, search as search_api, service, stats
from .v2.audit import audit
from .v2.errors import GatewayError
from .v2.gate import GATE

router = APIRouter()
_CONFIG_LOCK = threading.Lock()

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "knowledge-graph", "version": "3.0.0"}

READ_TOOLS = [
    {
        "name": "overview",
        "description": "获取知识图谱总体概览、各类型统计与骨架节点。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_rank": {"type": "integer", "default": 2},
                "include_archived": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "search",
        "description": "全库检索实体与文档正文（SQLite FTS5 + 子串兜底）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "搜索关键词。"},
                "types": {"type": "string", "description": "可选逗号分隔类型，如 Server,Project"},
                "limit": {"type": "integer", "default": 20},
            },
            "required": ["q"],
        },
    },
    {
        "name": "get_context",
        "description": "获取单个实体的完整上下文（属性、归属上级、正反向关系分组）。",
        "inputSchema": {
            "type": "object",
            "properties": {"ref": {"type": "string", "description": "实体 id / key / 名称 / 别名。"}},
            "required": ["ref"],
        },
    },
    {
        "name": "get_subtree",
        "description": "沿 ORBITS 归属树递归拉取某实体下的完整星系子树（如某服务器下的项目/服务/故障）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "根节点 id / key / 名称。"},
                "max_depth": {"type": "integer", "default": 3},
                "include_archived": {"type": "boolean", "default": False},
            },
            "required": ["ref"],
        },
    },
    {
        "name": "list_entities",
        "description": "按类型列出实体，支持按关键词、状态、状态组与直属 ORBITS 上级（parent）筛选。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "label": {"type": "string", "enum": list(schema.ENTITY_LABELS)},
                "q": {"type": "string"},
                "status": {"type": "string"},
                "status_group": {"type": "string", "enum": ["active", "resolved", "archived"]},
                "parent": {"type": "string", "description": "可选：只列出直属某 ORBITS 上级的子节点。"},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["label"],
        },
    },
    {
        "name": "list_documents",
        "description": "列出文档中心的所有文档。",
        "inputSchema": {
            "type": "object",
            "properties": {"q": {"type": "string"}, "limit": {"type": "integer", "default": 50}},
        },
    },
    {
        "name": "get_document",
        "description": "读取指定文档及章节正文。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string"},
                "include_text": {"type": "boolean", "default": True},
            },
            "required": ["ref"],
        },
    },
    {
        "name": "health",
        "description": "检查知识图谱存储引擎与 Schema 门禁健康状态。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "describe_schema",
        "description": "返回当前知识图谱的实体类型、状态枚举、字段与关系规则。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

WRITE_TOOLS = [
    {
        "name": "upsert_entity",
        "description": "新建或按 key 更新实体（自动校验字段、星级与 ORBITS 归属）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "label": {"type": "string", "enum": list(schema.ENTITY_LABELS)},
                "name": {"type": "string", "description": "实体名称（必填）。"},
                "properties": {"type": "object", "description": "其余业务属性（status/summary/notes/ip/port/rank 等）。"},
                "parent": {"type": "string", "description": "ORBITS 上级 ref（Service 必填）。"},
                "create_only": {"type": "boolean", "default": False},
            },
            "required": ["label", "name"],
        },
    },
    {
        "name": "update_entity",
        "description": "更新实体属性、改挂 ORBITS 上级、增删别名，或通过 append_notes 增量追加备注。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string"},
                "properties": {"type": "object"},
                "append_notes": {"type": "string", "description": "增量追加到 notes 末尾（不覆盖旧内容）。"},
                "parent": {"type": "string"},
                "aliases_add": {"type": "array", "items": {"type": "string"}},
                "aliases_remove": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["ref"],
        },
    },
    {
        "name": "relate",
        "description": "建立实体间关系（ORBITS / DEPENDS_ON / AFFECTS）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["ORBITS", "DEPENDS_ON", "AFFECTS"]},
                "from_ref": {"type": "string"},
                "to_ref": {"type": "string"},
            },
            "required": ["type", "from_ref", "to_ref"],
        },
    },
    {
        "name": "unrelate",
        "description": "删除实体间关系。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["ORBITS", "DEPENDS_ON", "AFFECTS"]},
                "from_ref": {"type": "string"},
                "to_ref": {"type": "string"},
            },
            "required": ["type", "from_ref", "to_ref"],
        },
    },
    {
        "name": "archive_entity",
        "description": "将实体软删除放入回收站，或传 mode='business' 执行业务归档。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string"},
                "mode": {"type": "string", "enum": ["trash", "business"], "default": "trash"},
                "reason": {"type": "string"},
                "cascade": {"type": "boolean", "default": False},
            },
            "required": ["ref"],
        },
    },
    {
        "name": "restore_entity",
        "description": "从回收站恢复实体。",
        "inputSchema": {
            "type": "object",
            "properties": {"ref": {"type": "string"}},
            "required": ["ref"],
        },
    },
    {
        "name": "merge_entities",
        "description": "将 victim 实体合并到 survivor 实体（关系、别名与备注自动归并）。",
        "inputSchema": {
            "type": "object",
            "properties": {"survivor": {"type": "string"}, "victim": {"type": "string"}},
            "required": ["survivor", "victim"],
        },
    },
    {
        "name": "create_section",
        "description": "创建文档章节正文。",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "heading": {"type": "string"}, "text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "update_section",
        "description": "更新章节正文（支持乐观锁 rev）。",
        "inputSchema": {
            "type": "object",
            "properties": {"ref": {"type": "string"}, "text": {"type": "string"}, "expected_rev": {"type": "integer"}},
            "required": ["ref", "text"],
        },
    },
    {
        "name": "backup_now",
        "description": "立即触发一次 SQLite 在线原子热备到 backups/manual/。",
        "inputSchema": {
            "type": "object",
            "properties": {"tag": {"type": "string"}},
        },
    },
]

WRITE_TOOL_NAMES = {t["name"] for t in WRITE_TOOLS}


def _config_file() -> str:
    return os.path.join(config.load().appdata_dir, "mcp_config.json")


def get_mcp_config() -> dict:
    cfg = config.load()
    enabled = cfg.mcp_enabled
    allow_write = cfg.mcp_allow_write
    try:
        with open(_config_file(), encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            if isinstance(raw.get("enabled"), bool):
                enabled = raw["enabled"]
            if isinstance(raw.get("allow_write"), bool):
                allow_write = raw["allow_write"]
    except (FileNotFoundError, OSError, ValueError):
        pass
    tools = list(READ_TOOLS) + (list(WRITE_TOOLS) if allow_write else [])
    return {
        "enabled": enabled,
        "allow_write": allow_write,
        "endpoint": "/mcp/",
        "protocol": "streamable-http",
        "tool_count": len(tools),
        "read_tools": [t["name"] for t in READ_TOOLS],
        "write_tools": [t["name"] for t in WRITE_TOOLS],
        "active_tools": [t["name"] for t in tools],
    }


def update_mcp_config(*, enabled: bool | None = None, allow_write: bool | None = None, actor: str = "web") -> dict:
    with _CONFIG_LOCK:
        cur = get_mcp_config()
        next_enabled = cur["enabled"] if enabled is None else bool(enabled)
        next_write = cur["allow_write"] if allow_write is None else bool(allow_write)
        path = _config_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + f".tmp-{uuid.uuid4().hex}"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(
                {"enabled": next_enabled, "allow_write": next_write, "updated_at": datetime.now(timezone.utc).isoformat()},
                fh,
                ensure_ascii=False,
                indent=2,
            )
        os.replace(tmp, path)
    audit("mcp.config.update", actor=actor, details={"enabled": next_enabled, "allow_write": next_write})
    return get_mcp_config()


def _dispatch_tool(name: str, args: dict) -> dict:
    if name in WRITE_TOOL_NAMES:
        if not get_mcp_config()["allow_write"]:
            raise GatewayError("MCP 写入开关已关闭（当前为只读模式）", status=403)
        if not GATE.ready:
            raise GatewayError(GATE.write_block_reason(), status=503)

    if name == "overview":
        return {
            "stats": stats.stats(),
            "graph": read.overview(max_rank=int(args.get("max_rank", 2)), include_archived=bool(args.get("include_archived", False))),
        }
    if name == "search":
        return search_api.search_global(q=str(args.get("q", "")), types=args.get("types"), limit=int(args.get("limit", 20)))
    if name == "get_context":
        ref = str(args.get("ref", ""))
        return {"detail": read.entity_detail(ref), "relations": read.entity_relations(ref)}
    if name == "get_subtree":
        return read.entity_subtree(
            str(args.get("ref", "")),
            max_depth=int(args.get("max_depth", 3)),
            include_archived=bool(args.get("include_archived", False)),
        )
    if name == "list_entities":
        return read.list_entities(
            str(args.get("label", "")),
            q=str(args.get("q", "")),
            status=args.get("status"),
            status_group=args.get("status_group"),
            parent=args.get("parent"),
            limit=int(args.get("limit", 50)),
        )
    if name == "list_documents":
        return read.list_documents(q=str(args.get("q", "")), limit=int(args.get("limit", 50)))
    if name == "get_document":
        return read.document_sections(str(args.get("ref", "")), include_text=bool(args.get("include_text", True)))
    if name == "health":
        return {"db": db.health(), "schema": GATE.snapshot()}
    if name == "describe_schema":
        return schema.schema_dict()
    if name == "upsert_entity":
        props = dict(args.get("properties") or {})
        props["name"] = args["name"]
        return service.upsert_entity(
            str(args["label"]),
            props,
            parent=args.get("parent"),
            create_only=bool(args.get("create_only", False)),
            actor="mcp",
        )
    if name == "update_entity":
        return service.update_entity(
            str(args["ref"]),
            args.get("properties") or {},
            parent=args.get("parent"),
            aliases_add=args.get("aliases_add"),
            aliases_remove=args.get("aliases_remove"),
            append_notes=args.get("append_notes"),
            actor="mcp",
        )
    if name == "relate":
        return service.create_relation(str(args["type"]), str(args["from_ref"]), str(args["to_ref"]), actor="mcp")
    if name == "unrelate":
        service.delete_relation(str(args["type"]), str(args["from_ref"]), str(args["to_ref"]), actor="mcp")
        return {"deleted": True}
    if name == "archive_entity":
        if args.get("mode") == "business":
            return service.archive_business(str(args["ref"]), cascade=bool(args.get("cascade", False)), reason=str(args.get("reason", "")), actor="mcp")
        return service.archive_entity(str(args["ref"]), reason=str(args.get("reason", "")), actor="mcp")
    if name == "restore_entity":
        return service.restore_entity(str(args["ref"]), actor="mcp")
    if name == "merge_entities":
        return service.merge_entities(str(args["survivor"]), str(args["victim"]), actor="mcp")
    if name == "create_section":
        return service.create_section(path=str(args.get("path", "")), heading=str(args.get("heading", "")), text=str(args.get("text", "")), actor="mcp")
    if name == "update_section":
        return service.update_section(str(args["ref"]), text=str(args.get("text", "")), expected_rev=args.get("expected_rev"), actor="mcp")
    if name == "backup_now":
        return backups.create_manual_backup(tag=str(args.get("tag", "")), actor="mcp")
    raise GatewayError(f"未知 MCP 工具：{name}", status=404)


@router.post("/mcp")
@router.post("/mcp/")
async def mcp_endpoint(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}, status_code=400)

    req_id = payload.get("id")
    method = payload.get("method", "")
    params = payload.get("params") or {}

    if method == "notifications/initialized":
        return JSONResponse({}, status_code=202)
    if method == "ping":
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})
    if method == "initialize":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        })
    if method == "tools/list":
        cfg = get_mcp_config()
        tools = list(READ_TOOLS) + (list(WRITE_TOOLS) if cfg["allow_write"] else [])
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}})
    if method == "tools/call":
        tool_name = str(params.get("name", ""))
        tool_args = params.get("arguments") or {}
        try:
            result = _dispatch_tool(tool_name, tool_args)
            return JSONResponse({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            })
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            })
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
