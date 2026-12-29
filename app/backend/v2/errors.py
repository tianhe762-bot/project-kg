"""知识图谱写入网关错误类型与中文自愈提示（独立模块，避免 service ↔ resolve 循环导入）。

错误约定：
    GatewayError → 400，Conflict → 409，AmbiguousRef → 409 ambiguous_ref，
    file_managed / sync_conflict → 409（code 属性供前端和内置 MCP 判别）。
"""
from __future__ import annotations

import re


class GatewayError(ValueError):
    def __init__(self, message: str, status: int = 400, code: str = "", label: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code
        self.label = label


class Conflict(GatewayError):
    def __init__(self, message: str, code: str = "", label: str = ""):
        super().__init__(message, status=409, code=code or "conflict", label=label)


class AmbiguousRef(Conflict):
    """别名命中多个实体：409 ambiguous_ref，附候选列表。"""

    def __init__(self, ref: str, candidates: list[dict]):
        self.ref = ref
        self.candidates = candidates
        ids = "、".join(str(item.get("id") or item.get("key") or "?") for item in candidates[:10])
        super().__init__(
            f"ambiguous_ref: 引用 {str(ref)[:120]} 命中 {len(candidates)} 个实体（{ids}）",
            code="ambiguous_ref",
        )


class SchemaGateError(GatewayError):
    """SchemaGate 版本/库不可用：写接口 503。"""

    def __init__(self, message: str):
        super().__init__(message, status=503, code="schema_gate")


_LABEL_PATTERN = re.compile(r"\b(Core|Server|Service|Project|Issue)\b")


def _infer_label(detail: str, explicit_label: str = "") -> str:
    """确定与错误相关的实体类型（优先显式 label，其次从报错文案推断）。"""
    from .registry import ENTITY_TYPES

    if explicit_label and explicit_label in ENTITY_TYPES:
        return explicit_label
    if not detail:
        return ""
    match = _LABEL_PATTERN.search(detail)
    if match:
        candidate = match.group(1)
        if candidate in ENTITY_TYPES:
            return candidate
    if "奇点" in detail:
        return "Core"
    return ""


def _allowed_fields_for(label: str) -> list[str]:
    from .registry import ENTITY_TYPES

    spec = ENTITY_TYPES.get(label)
    if spec is None:
        return []
    return [field.name for field in spec.fields if not field.readonly]


def _build_fix_hint(status: int, detail: str, code: str, resolved_label: str) -> str:
    """根据 HTTP 状态码、错误码与详细说明，生成面向人/AI 的清晰中文修改建议。"""
    text = str(detail or "")
    err_code = str(code or "")

    # 1. 503 / 门禁未就绪
    if status == 503 or err_code == "schema_gate":
        return "知识图谱数据版本门禁未就绪或服务已暂停，请先确认迁移状态或在管理页检查服务状态后重试。"

    # 2. 明确冲突错误码（409）
    if err_code in ("ambiguous_ref", "ambiguous_parent"):
        return "存在多个同名或同别名匹配项，请从 candidates 中选取唯一的 id 或 key 后重试。"
    if err_code == "already_active":
        return "目标实体当前已在活跃使用中（不在回收站内），无需执行恢复操作。"
    if err_code == "rank_conflict" or "星级倒挂" in text or "星级" in text:
        return (
            "上级星级（rank）必须小于或等于下级星级（0=奇点，1=恒星，2=行星，3=卫星，4=陨石）。"
            "请调低上级星级、调高下级星级，或改挂到更高级节点（如 0 级奇点 Core）。"
        )
    if err_code == "cycle_conflict" or "形成环" in text:
        if "DEPENDS_ON" in text:
            return "DEPENDS_ON 关系默认禁止成环；如业务确需双向或循环依赖，请显式传入 cycle_ok=true。"
        return "ORBITS 主干归属树不允许成环，请检查上下级归属方向后重试。"
    if err_code == "cardinality_conflict" or ("已有" in text and "ORBITS" in text):
        return "每个非奇点实体只能有 1 条 ORBITS 上级关系；更换上级请调用更新接口传 parent 参数原子改挂。"
    if err_code == "singleton_core":
        return "知识图谱全局只允许存在 1 个 0 级奇点（Core），请直接更新现有奇点而不要新建。"
    if err_code == "alias_conflict" or "别名已被占用" in text:
        return "该别名或键已被其他实体占用，请先搜索确认是否重复实体；若为同一实体请合并或更新，否则更换别名。"
    if err_code in ("key_conflict", "already_exists", "canonical_key_conflict"):
        return "目标 key 或节点已存在，请先查询确认是否应改为更新现有节点，或更换不冲突的 key。"
    if err_code == "file_managed":
        return "该文档由本地文件托管，禁止直接在线覆盖；请编辑对应 Markdown 文件并同步，或先将文档转为网页托管（web）。"
    if err_code in ("sync_conflict", "rev_conflict"):
        return "文档章节已被其他操作修改，请先重新读取最新内容与版本号（rev / source_hash）后再提交更新。"

    # 3. 404 未找到
    if status == 404 or "不存在" in text:
        if "Document" in text or "文档" in text:
            return "未找到目标文档，请先列出全部文档确认准确的 path、key 或 id 后重试。"
        if "Section" in text or "章节" in text:
            return "未找到目标章节，请先读取对应文档的章节列表确认准确的章节 id 或 key 后重试。"
        if "备份" in text:
            return "未找到目标备份文件，请先刷新备份列表确认准确分类（auto/manual）与文件名。"
        return "目标未找到：引用 ref 支持 id、key、精确名称或已登记别名。请先搜索（search）查出准确 id、key 或名称后重试。"

    # 4. 400 参数/属性校验错误（支持多错组合提示）
    hints: list[str] = []
    specific_prop_matched = False

    if "不允许写入属性：key" in text:
        hints.append("key 是独立外层参数，不要放进 properties 中（新建实体请通过外层 key 参数传入）")
        specific_prop_matched = True
    if "不允许写入属性：title" in text:
        hints.append("title 字段已下线并统一合并为 name，请改用 name 字段")
        specific_prop_matched = True
    if "不允许写入属性：parent" in text:
        hints.append("parent 是独立外层参数，请通过外层 parent 指定上级节点，不要放进 properties")
        specific_prop_matched = True
    if "不允许写入属性：host" in text or "host 不是可写属性" in text:
        hints.append("host 不是实体属性，请通过外层 parent 参数指定所属服务器或项目")
        specific_prop_matched = True
    if "server_name" in text:
        hints.append("server_name 为只读派生字段（沿 ORBITS 祖先链自动推导），请通过外层 parent 参数指定上级")
        specific_prop_matched = True
    if "不允许写入属性：aliases" in text or "aliases_add" in text:
        hints.append("更新别名请使用外层 aliases_add / aliases_remove 参数，不要把 aliases 放进 properties")
        specific_prop_matched = True
    if "不允许写入属性" in text and not specific_prop_matched:
        if resolved_label:
            hints.append(f"请仅传入 {resolved_label} 允许的可写字段（见 allowed_fields）")
        else:
            hints.append("存在不允许写入的字段，请移除非法属性名并对照实体允许字段重试")
    if "非法 status" in text:
        if resolved_label:
            hints.append(f"请将 status 改为 {resolved_label} 允许的状态值（见 allowed_status）")
        else:
            hints.append("请传入该实体类型允许的 status 枚举值")
    if "非法 project_kind" in text:
        hints.append("project_kind 仅允许：deployment、standalone、orchestration、topic、asset")
    if "必须提供 parent" in text:
        hints.append("新建 Service 必须通过外层 parent 指定所属 Project 或 Server 的 id/key")
    if "必须提供 name" in text:
        hints.append("请提供非空的必填名称字段 name")
    elif "必须提供" in text:
        hints.append("请补齐错误详情 detail 中指出的必填参数")
    if "非法 label" in text:
        hints.append("实体类型 label 仅允许：Core、Server、Service、Project、Issue")
    if "非法关系类型" in text or "关系方向不允许" in text:
        hints.append("现役关系仅支持 ORBITS（非 Core → 任意实体）、DEPENDS_ON（Server/Project/Service 之间）、AFFECTS（Issue → Core/Server/Project/Service）")
    if "禁止自环" in text:
        hints.append("关系的起点与终点不能指向同一个实体")
    if "别名不能是 IP" in text:
        hints.append("IP 地址请写入 Server 的 ip 字段，不要作为别名写入 aliases")
    if "confirm" in text:
        hints.append("高危操作需要显式传入 confirm=true 进行二次确认")
    if "端口必须在" in text:
        hints.append("port 必须是 0 到 65535 之间的整数")

    if hints:
        return "；".join(hints) + "。"

    return "请检查请求参数、字段类型与必填项是否符合知识图谱约束（详见 detail）。"


_DEFAULT_ERROR_CODES: dict[int, str] = {
    400: "validation_error",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    503: "service_unavailable",
}


def enrich_error_payload(
    status: int,
    detail: str,
    code: str = "",
    label: str = "",
    candidates=None,
) -> dict:
    """构造面向人/AI 的统一中文错误载荷（HTTP 路由与内置 MCP 共用）。"""
    from .registry import STATUS_ENUMS

    resolved_code = str(code or "").strip() or _DEFAULT_ERROR_CODES.get(status, f"http_{status}")
    payload: dict = {"detail": str(detail or ""), "code": resolved_code}
    if candidates is not None:
        payload["candidates"] = list(candidates)

    resolved_label = _infer_label(payload["detail"], explicit_label=label)
    payload["fix_hint"] = _build_fix_hint(status, payload["detail"], resolved_code, resolved_label)

    if resolved_label:
        allowed_fields = _allowed_fields_for(resolved_label)
        allowed_status = list(STATUS_ENUMS.get(resolved_label) or ())
        if allowed_fields:
            payload["allowed_fields"] = allowed_fields
        if allowed_status:
            payload["allowed_status"] = allowed_status

    return payload
