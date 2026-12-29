"""v2 写入网关 HTTP 路由（挂在 /api/v2）。"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import mcp_server
from . import backups, read, registry as schema, service, stats
from . import search as search_api
from .errors import AmbiguousRef, GatewayError, enrich_error_payload
from .registry import SchemaError

router = APIRouter()


class EntityBody(BaseModel):
    label: str
    properties: dict = Field(default_factory=dict)
    key: str | None = None
    actor: str = "web"
    batch: str = ""
    create_only: bool = False
    # v4：新建非 Core 节点可指定 parent（建立 ORBITS）；兼容旧 host 参数
    host: str | None = None
    parent: str | None = None


class RelationBody(BaseModel):
    type: str
    from_ref: str
    to_ref: str
    evidence: dict = Field(default_factory=dict)
    actor: str = "web"
    batch: str = ""


class ArchiveBody(BaseModel):
    actor: str = "web"
    reason: str = ""
    merged_into: str = ""


class MergeBody(BaseModel):
    survivor: str
    victim: str
    canonical_key: str = ""
    canonical_name: str = ""
    actor: str = "web"


class ImportBody(BaseModel):
    items: list[dict] = Field(default_factory=list)
    actor: str = "import"
    batch: str = ""


class EvidenceBody(BaseModel):
    entity_ref: str
    section_ref: str
    evidence: dict = Field(default_factory=dict)
    actor: str = "agent:deepseek"


class SectionCreateBody(BaseModel):
    doc_path: str = "web/notes.md"
    title: str = "工作台手记"
    heading: str
    text: str = ""
    anchor: str = ""
    order: int | None = None
    heading_path: str | None = None
    actor: str = "agent:deepseek"
    # v3 sync 协议：{new_hash} 与正文 hash 一致时写 Section.source_hash（无需修订历史）
    sync: dict | None = None


class SectionUpdateBody(BaseModel):
    text: str
    rev: int | None = None
    heading: str | None = None
    heading_path: str | None = None
    order: int | None = None
    anchor: str | None = None
    aliases: list[str] | None = None
    actor: str = "agent:deepseek"
    # v3 sync 协议（file 文档专用通道）：{base_hash,new_hash,override?}
    sync: dict | None = None


class SectionArchiveBody(BaseModel):
    actor: str = "web"
    reason: str = ""


class DocumentBody(BaseModel):
    path: str
    title: str = ""
    actor: str = "web"
    create_only: bool = True


class AssetBody(BaseModel):
    entity_ref: str
    path: str
    sha256: str = ""
    size: int = 0
    mime: str = ""
    original_name: str = ""
    title: str = ""
    actor: str = "agent:deepseek"


class DocumentConvertBody(BaseModel):
    managed_by: str
    actor: str = "web"


class DocumentArchiveBody(BaseModel):
    actor: str = "web"
    reason: str = ""


class OrphansDeleteBody(BaseModel):
    paths: list[str] = Field(default_factory=list)
    confirm: bool = False
    actor: str = "web"


class BackupConfigBody(BaseModel):
    auto_cypher_keep: int | None = None
    auto_dump_keep: int | None = None
    manual_keep: int | None = None
    prune_now: bool = True
    actor: str = "web"


class ManualBackupBody(BaseModel):
    tag: str = "manual"
    actor: str = "web"


class McpConfigBody(BaseModel):
    enabled: bool | None = None
    allow_write: bool | None = None
    actor: str = "web"


def _fail(exc: Exception, *, label: str = ""):
    """错误映射：GatewayError → 自身 status（含 code/candidates/fix_hint），SchemaError → 400。"""
    if isinstance(exc, GatewayError):
        payload = enrich_error_payload(
            exc.status,
            str(exc),
            code=getattr(exc, "code", ""),
            label=getattr(exc, "label", "") or label,
            candidates=list(getattr(exc, "candidates", [])) if isinstance(exc, AmbiguousRef) else None,
        )
        return JSONResponse(payload, status_code=exc.status)
    if isinstance(exc, SchemaError):
        payload = enrich_error_payload(
            400,
            str(exc),
            code="validation_error",
            label=getattr(exc, "label", "") or label,
        )
        return JSONResponse(payload, status_code=400)
    raise exc


def _is_bearer(request: Request) -> bool:
    """是否为 Bearer 令牌请求（已由 main.py 中间件校验；file 同步通道要求 Bearer）。"""
    return request.headers.get("authorization", "").lower().startswith("bearer ")


@router.post("/entities", status_code=201)
def upsert_entity(body: EntityBody):
    try:
        return service.upsert_entity(body.label, body.properties, actor=body.actor, batch=body.batch,
                                      key_hint=body.key, create_only=body.create_only,
                                      host=body.host, parent=body.parent)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc, label=body.label)


# --- M2 读接口：/entities 列表与 /entities/{ref}/detail 必须注册在通用 {ref:path} 之前 ---
@router.get("/entities")
def list_entities(label: str, q: str = "", limit: int = 200, offset: int = 0,
                  status: str | None = None, status_group: str | None = None,
                  related_to: str | None = None, parent: str | None = None,
                  sort: str | None = None, order: str = "asc"):
    """实体列表（v3/v4）：支持 status/status_group/related_to/parent/sort/order 过滤与排序。"""
    try:
        return read.list_entities(label, q=q, limit=limit, offset=offset, status=status,
                                  status_group=status_group, related_to=related_to,
                                  parent=parent, sort=sort, order=order)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/entities/similar")
def similar_entities(label: str, text: str = "", limit: int = 10):
    """相似条目（v3 新建 Issue 前提示）：registry 记录型实体相似检索。"""
    try:
        return service.similar_entities(label, text, limit=limit)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/entities/{ref:path}/detail")
def entity_detail(ref: str, include_archived: bool = False):
    """节点详情：props + relations + 空 sections（A 方案不再关联原文节）+ assets。

    include_archived 仅为旧调用兼容，sections 恒为空。
    """
    try:
        return read.entity_detail(ref, include_archived=include_archived)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/entities/{ref:path}/relations")
def entity_relations(ref: str):
    """实体关系分组（v3）：按注册表正/反向中文名分组，含 agent 与 evidence 摘要。"""
    try:
        return read.entity_relations(ref)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/entities/{ref:path}/evidence")
def entity_evidence(ref: str, limit: int = 200):
    """实体证据：只返回 :Evidence 的 content 与 DEFINED_IN 边元数据（无来源/跳转字段）。"""
    try:
        return read.entity_evidence(ref, limit=limit)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/entities/{ref:path}/subtree")
def entity_subtree(ref: str, max_depth: int = 3, include_archived: bool = False):
    """ORBITS 子树递归视图（借鉴自树形知识库，便于 AI/前端一次拉回完整星系树）。"""
    try:
        return read.entity_subtree(ref, max_depth=max_depth, include_archived=include_archived)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/entities/{ref:path}")
def get_entity(ref: str):
    try:
        return service.get_entity(ref)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.patch("/entities/{ref:path}")
def update_entity(ref: str, body: dict):
    """PATCH：properties 走属性更新；v4 支持同事务改挂 parent；别名只接受 aliases_add / aliases_remove。"""
    try:
        return service.update_entity(
            ref,
            body.get("properties") or {},
            actor=body.get("actor", "web"),
            aliases_add=body.get("aliases_add"),
            aliases_remove=body.get("aliases_remove"),
            parent=body.get("parent"),
            append_notes=body.get("append_notes"),
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/schema")
def get_schema():
    """schema 快照：状态枚举/属性白名单/关系规则（与前端生成物同源）。"""
    return schema.schema_payload()


@router.get("/archived")
def list_archived(label: str = "", limit: int = 200, offset: int = 0):
    """回收站：items + 真实 total；label 过滤/merged_into 排除/分页均在 Cypher 完成。"""
    try:
        return service.list_archived(label=label, limit=limit, offset=offset)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


class BusinessArchiveBody(BaseModel):
    """业务归档（status=archived）请求体；cascade 仅对 Project 生效。"""
    cascade: bool = False
    actor: str = "web"
    reason: str = ""


@router.post("/entities/{ref:path}/archive-business")
def archive_business(ref: str, body: BusinessArchiveBody | None = None):
    """业务归档：status→archived（仍是 :Entity）；cascade=true 时连带归档项目的 Issue/Service。"""
    try:
        payload = body or BusinessArchiveBody()
        return service.archive_business(
            ref, cascade=payload.cascade, actor=payload.actor, reason=payload.reason)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


class PurgeBody(BaseModel):
    """回收站永久删除请求体：ids 优先，其次 label，都没有=清空全部。"""
    confirm: bool = False
    ids: list[str] | None = None
    label: str = ""
    actor: str = "web"


@router.post("/trash/purge")
def purge_trash(body: PurgeBody):
    """永久删除回收站节点（DETACH DELETE，不可恢复）；写审计 trash.purge。"""
    try:
        return service.purge_archived(
            ids=body.ids, label=body.label, confirm=body.confirm, actor=body.actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.delete("/relations", status_code=204)
def delete_relation(type: str = Query(...), from_ref: str = Query(...), to_ref: str = Query(...),
                    actor: str = "web"):
    try:
        service.delete_relation(type, from_ref, to_ref, actor=actor)
        return None
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/relations", status_code=201)
def create_relation(body: RelationBody):
    try:
        return service.create_relation(body.type, body.from_ref, body.to_ref, body.evidence, actor=body.actor, batch=body.batch)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/entities/{entity_id}/archive")
def archive_entity(entity_id: str, body: ArchiveBody):
    try:
        return service.archive_entity(entity_id, actor=body.actor, reason=body.reason, merged_into=body.merged_into)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/entities/{entity_id}/restore")
def restore_entity(entity_id: str, body: ArchiveBody | None = None):
    try:
        return service.restore_entity(entity_id, actor=body.actor if body else "web")
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/merge")
def merge(body: MergeBody):
    try:
        return service.merge_entities(body.survivor, body.victim, actor=body.actor,
                                      canonical_key=body.canonical_key, canonical_name=body.canonical_name)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/assets", status_code=201)
def add_asset(body: AssetBody):
    try:
        return service.add_asset(body.entity_ref, body.path, body.sha256, body.size, body.mime,
                                 body.original_name, body.title, actor=body.actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/assets")
def list_assets(entity_ref: str = Query(...)):
    try:
        return service.list_assets(entity_ref)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.delete("/assets/{asset_ref:path}", status_code=204)
def remove_asset(asset_ref: str, entity_ref: str = Query(...), actor: str = "web"):
    try:
        service.remove_asset(entity_ref, asset_ref, actor=actor)
        return None
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/import/batch", status_code=201)
def import_batch(body: ImportBody):
    try:
        result = service.import_batch(body.items, actor=body.actor, batch=body.batch)
        if result.get("failed"):
            return JSONResponse(result, status_code=207)
        return result
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/evidence", status_code=201)
def add_evidence(body: EvidenceBody):
    try:
        return service.add_evidence(body.entity_ref, body.section_ref, body.evidence, actor=body.actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/entities/{ref:path}/sections", status_code=201)
def create_entity_section(ref: str, body: SectionCreateBody):
    try:
        return service.create_entity_section(ref, body.heading, body.text, actor=body.actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/sections", status_code=201)
def create_section(body: SectionCreateBody):
    try:
        return service.create_section(body.doc_path, body.heading, body.text, title=body.title,
                                      actor=body.actor, anchor=body.anchor, order=body.order,
                                      heading_path=body.heading_path, sync=body.sync)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.delete("/sections/{ref:path}", status_code=200)
def purge_section(ref: str, actor: str = "web"):
    """永久删除单个 Section（DETACH DELETE）；保留已生成的 :Evidence 副本；写审计 section.purge。"""
    try:
        return service.purge_section(ref, actor=actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.put("/sections/{ref:path}")
def update_section(ref: str, body: SectionUpdateBody, request: Request):
    """Section 编辑（v3）：file 文档仅接受 Bearer + sync{base_hash,new_hash,override?}。

    - file_managed（Cookie/网页端或无 sync）→ 409 file_managed；
    - 正文/source_hash 与 base_hash 不符且未 override → 409 sync_conflict；
    - 事务与哈希校验在 service.update_section（backend-core）。
    """
    try:
        return service.update_section(ref, body.text, rev=body.rev, actor=body.actor,
                                      heading=body.heading, heading_path=body.heading_path,
                                      order=body.order, anchor=body.anchor, aliases=body.aliases,
                                      sync=body.sync, file_write=_is_bearer(request))
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


# --- M3 增量同步支撑：Document Section 列表 / Section 软归档与恢复 ---

@router.get("/documents")
def list_documents(managed_by: str = "all", q: str = "", archived: str = "all",
                   limit: int = 100, offset: int = 0):
    """文档中心列表（v3）：managed_by/q/archived 过滤 + 分页，默认含已归档（不再有 tier）；必须先于通用 GET /documents/{ref:path}。"""
    try:
        return read.list_documents(managed_by=managed_by, q=q, archived=archived,
                                   limit=limit, offset=offset)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/documents/{ref:path}/sections")
def document_sections(ref: str, include_text: int = 0, include_archived: int = 0,
                      limit: int | None = None, offset: int = 0):
    """按 Document 列出 Section：ref 支持 id/key/path；默认排除已软归档；按 order 升序。

    - 不传 limit：全量旧结构（kgdoc_sync 依赖）；传 limit：分页信封（含 limit/offset/has_more）。
    """
    try:
        return read.document_sections(ref, include_text=bool(include_text),
                                      include_archived=bool(include_archived),
                                      limit=limit, offset=offset)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/documents/{ref:path}")
def get_document(ref: str):
    """文档元信息（v3）：path/id/key 寻址，含 managed_by + 节数。"""
    try:
        return read.get_document(ref)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.delete("/documents/{ref:path}", status_code=200)
def purge_document(ref: str, actor: str = "web"):
    """永久删除 Document 及其 Section（DETACH DELETE）；保留 :Evidence 副本；写审计 document.purge。"""
    try:
        return service.purge_document(ref, actor=actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/documents/{ref:path}/archive")
def archive_document(ref: str, body: DocumentArchiveBody):
    """软归档 Document：列表里归入「历史归档」组（不删节/证据边）。"""
    try:
        return service.archive_document(ref, actor=body.actor, reason=body.reason)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/documents/{ref:path}/restore")
def restore_document(ref: str, body: DocumentArchiveBody | None = None):
    """取消文档归档（清 archived_at/by/reason）。"""
    try:
        return service.restore_document(ref, actor=body.actor if body else "web")
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/documents/{ref:path}/convert")
def convert_document(ref: str, body: DocumentConvertBody):
    """切换文档管理方（v3）：file ↔ web；审计 document.convert。"""
    try:
        return service.convert_document(ref, body.managed_by, actor=body.actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/documents", status_code=201)
def create_document(body: DocumentBody):
    """新建 Document（M3 增量同步）：path 相对白名单；create_only 已存在返回 409。"""
    try:
        return service.create_document(body.path, title=body.title, actor=body.actor,
                                       create_only=body.create_only)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/sections/{ref:path}/archive")
def archive_section(ref: str, body: SectionArchiveBody):
    """Section 软归档：写 archived_at/by/reason，不打 :Archived（保持 Document->HAS_SECTION 可读）。"""
    try:
        return service.archive_section(ref, actor=body.actor, reason=body.reason)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/sections/{ref:path}/restore")
def restore_section(ref: str, body: SectionArchiveBody | None = None):
    """恢复软归档 Section（清 archived_at/by/reason）。"""
    try:
        return service.restore_section(ref, actor=body.actor if body else "web")
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


# ---------------------------------------------------------------------------
# M2 只读接口（docs/09）。注意顺序：
# - /sections/{ref}/revisions* 必须先于通用 GET /sections/{ref:path}；
# - 通用 /entities/{ref:path} 的 detail 已注册在其前面（见文件上部）。
# 文件末尾断言兜底，防止以后调整顺序时静默吞路由。
# ---------------------------------------------------------------------------


@router.get("/overview")
def overview(max_rank: int = 2, include_archived: bool = False):
    """天体首屏总览（v4 真数据直出）：按 max_rank 返回真实节点、ORBITS/DEPENDS_ON 边与故障角标。"""
    try:
        return read.overview(max_rank=max_rank, include_archived=include_archived)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/graph")
def graph(focus: str | None = None, depth: str = "1", limit: int = 300,
          labels: str | None = None, include_issues: bool = True):
    """聚焦子图：focus 支持 id/key/aliases；include_issues=false 时默认折叠 4级陨石故障。"""
    try:
        return read.graph(focus=focus, depth=depth, limit=limit, labels=labels,
                          include_issues=include_issues)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/search")
def search(q: str = "", limit: int = 20, offset: int = 0, types: str | None = None,
           statuses: str | None = None, hosts: str | None = None,
           projects: str | None = None,
           entity_offset: int | None = None, section_offset: int | None = None,
           include_archived: bool = False):
    """全局搜索（v3）：实体双索引 RRF + Section 全文，带分面筛选。

    - 关键词：q
    - 筛选：types / statuses / hosts / projects（逗号分隔多选）
    - 分页：entity_offset / section_offset 让实体与原文各自翻页；缺省沿用 offset
    - include_archived：原文结果是否包含软归档 Section（默认 false）
    - 响应新增 facets：每个维度的候选值与计数（计数已排除本维度自身的筛选）
    """
    try:
        return search_api.search_global(
            q=q, limit=limit, offset=offset, types=types,
            statuses=statuses, hosts=hosts, projects=projects,
            entity_offset=entity_offset, section_offset=section_offset,
            include_archived=include_archived,
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/migrations")
def get_migrations():
    """迁移版本列表（v3 /admin）：只读 :Migration + 当前 SchemaMeta.version。"""
    try:
        return read.list_migrations()
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/stats")
def get_stats():
    """仪表盘聚合：图库计数/状态分布/最近更新 + 备份与体检状态。"""
    try:
        return stats.stats()
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


# ---------------------------------------------------------------------------
# 备份双路径管理与在线手动备份（/backups*）
# ---------------------------------------------------------------------------


@router.get("/backups")
def list_backups():
    """列出定时备份（auto）与手动备份（manual）文件及当前保留策略。"""
    try:
        return backups.list_backups()
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.put("/backups/config")
def update_backup_config(body: BackupConfigBody):
    """更新备份保留数量配置，并可立即按新策略清理超额旧文件。"""
    try:
        return backups.update_backup_config(
            auto_cypher_keep=body.auto_cypher_keep,
            auto_dump_keep=body.auto_dump_keep,
            manual_keep=body.manual_keep,
            prune_now=body.prune_now,
            actor=body.actor,
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/backups/manual", status_code=201)
def create_manual_backup(body: ManualBackupBody | None = None):
    """立即执行一次在线全量手动备份到 backups/manual/。"""
    try:
        payload = body or ManualBackupBody()
        return backups.create_manual_backup(tag=payload.tag, actor=payload.actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.delete("/backups/{bucket}/{filename}")
def delete_backup(bucket: str, filename: str, actor: str = "web"):
    """安全删除指定分类下的单个备份文件及 .sha256。"""
    try:
        return backups.delete_backup(bucket, filename, actor=actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


# ---------------------------------------------------------------------------
# 内置「知识图谱」MCP 开关配置（/mcp/config）
# ---------------------------------------------------------------------------


@router.get("/mcp/config")
def get_mcp_config():
    """获取内置知识图谱 MCP 服务状态、读写开关与工具清单。"""
    try:
        return mcp_server.get_mcp_config()
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.put("/mcp/config")
def update_mcp_config(body: McpConfigBody):
    """更新内置知识图谱 MCP 总开关与写入开关。"""
    try:
        return mcp_server.update_mcp_config(
            enabled=body.enabled,
            allow_write=body.allow_write,
            actor=body.actor,
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/sections/{ref:path}/revisions")
def list_section_revisions(ref: str, limit: int = 50):
    """历史版本列表（同 v1）：最新在前，默认 50、最多 KEEP(=50) 份（M4 对齐）。"""
    try:
        return read.list_revisions(ref, limit=limit)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/sections/{ref:path}/revisions/{name}")
def get_section_revision(ref: str, name: str):
    """单个历史版本正文。"""
    try:
        return read.get_revision(ref, name)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/sections/{ref:path}")
def get_section(ref: str):
    """单节正文：{id,key,text,rev,...,document}；ref 支持 id/key。"""
    try:
        return read.get_section(ref)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.get("/assets/health")
def assets_health():
    """附件巡检（同 v1 /api/assets/health）：死链 + 孤儿 + 统计。"""
    try:
        return read.assets_health()
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@router.post("/assets/orphans/delete")
def delete_orphan_assets(body: OrphansDeleteBody):
    """清理孤儿文件（仅此入口）；写审计 asset.orphans.delete。"""
    try:
        return read.delete_orphans(body.paths, confirm=body.confirm, actor=body.actor)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


def _assert_read_route_order() -> None:
    """启动期兜底断言：具体 GET 读路由不能被同方法的通用 path 转换器吞掉。

    v3 新增子资源（/relations、/evidence、/documents/{ref}）与静态段（/entities/similar）
    同样必须先于通用 {ref:path} 注册；顺序错了会静默把子路径当 ref 解析。
    """
    entries = [
        (getattr(route, "path", ""), set(getattr(route, "methods", None) or ()))
        for route in router.routes
    ]

    def first_index(path: str, method: str) -> int:
        for index, (item_path, methods) in enumerate(entries):
            if item_path == path and method in methods:
                return index
        return -1

    # 通用 path 路由 → 必须排在其前面的具体 GET 路由
    requirements = {
        "/entities/{ref:path}": (
            "/entities/similar",
            "/entities/{ref:path}/detail",
            "/entities/{ref:path}/relations",
            "/entities/{ref:path}/evidence",
        ),
        "/documents/{ref:path}": ("/documents", "/documents/{ref:path}/sections"),
        "/sections/{ref:path}": ("/sections/{ref:path}/revisions", "/sections/{ref:path}/revisions/{name}"),
    }
    for generic, specifics in requirements.items():
        generic_index = first_index(generic, "GET")
        if generic_index < 0:
            continue
        for specific in specifics:
            specific_index = first_index(specific, "GET")
            if 0 <= specific_index and specific_index > generic_index:
                raise RuntimeError(f"v2 路由顺序错误：{specific} 必须注册在 {generic} 之前")

    # 同名静态段必须先于通用 path 段（Starlette 按注册顺序匹配）
    static_first = ("/entities/similar", "/entities/{ref:path}")
    if first_index(static_first[0], "GET") > first_index(static_first[1], "GET") >= 0:
        raise RuntimeError(f"v2 路由顺序错误：{static_first[0]} 必须注册在 {static_first[1]} 之前")


_assert_read_route_order()
