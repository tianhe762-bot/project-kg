/**
 * 前端 API 类型（手写最小集，v3 契约：docs/09 + docs/11 §3.6 / docs/12 §3）。
 *
 * TODO(backend-api): 生成 app/web/src/api/openapi.json 与 types.gen.ts 后，
 * 本文件改为从 './types.gen' re-export 并仅保留前端归一化类型（Normalized*）。
 * 在生成物到位前，这里以 docs/09 与 docs/12 的契约为准，字段保持宽松/可选，
 * 以保证后端 additive 演进不会让前端构建失败。
 */

export type Label = 'Core' | 'Server' | 'Service' | 'Project' | 'Issue'

export type OrbitRank = 0 | 1 | 2 | 3 | 4

export type EntityStatusGroup = 'active' | 'resolved' | 'archived'

/* ---------------- 图元素 ---------------- */

export interface GNode {
  /** 不可变 ULID 主键（读寻址 / G6 元素 id / 边端点） */
  id: string
  /** 自然键（创建时冻结，可展示给用户） */
  key?: string
  label: Label
  name: string
  /** v4 天体星级（0=奇点 / 1=恒星 / 2=行星 / 3=卫星 / 4=陨石） */
  rank?: number
  /** v4 画布用户固定坐标（可选） */
  pin_x?: number | null
  pin_y?: number | null
  /** v4 直属下级数（不含 Issue）与故障角标统计 */
  child_count?: number
  issue_open?: number
  issue_total?: number
  sub?: string
  status?: string
  props?: Record<string, unknown>
  /* ---- v3/v4 additive 列表列值（有值才返回，None 省略；注册表 list_columns 直接用） ---- */
  ip?: string
  port?: number
  /** Service：沿 ORBITS 祖先链（兜底 DEPENDS_ON）派生，节点不存属性 */
  server_name?: string
  project_kind?: string
}

export interface GEdge {
  id: string
  type: string
  source: string
  target: string
  /** 总览聚合边：由中间 Service 推导/汇总，不是库内真实关系，禁止走删除关系写接口 */
  derived?: boolean
  /** 聚合边汇总计数 */
  count?: number
  /** 聚合边展示文案 */
  label?: string
  /** 规划态直连 */
  planned?: boolean
}

export interface OverviewCounts {
  cores?: number
  servers?: number
  services?: number
  projects?: number
  issues?: number
}

export interface OverviewResponse {
  nodes?: GNode[]
  edges?: GEdge[]
  counts?: OverviewCounts
  countsActive?: OverviewCounts
  max_rank?: number
  include_archived?: boolean
}

export interface GraphQuery {
  focus?: string
  depth?: 1 | 2 | 3 | 'all'
  limit?: number
  labels?: Label[]
  include_issues?: boolean
}

export interface GraphResponse {
  focus?: string
  nodes?: GNode[]
  edges?: GEdge[]
  truncated?: boolean
  /** v3：被截断/过滤时按类型的省略计数 */
  omitted_by_type?: Record<string, number>
}

/* ---------------- 实体 ---------------- */

export interface EntityListQuery {
  label?: Label
  q?: string
  /** v3：状态精确筛选 */
  status?: string
  /** v3：状态组筛选 */
  status_group?: EntityStatusGroup
  /** v3：仅返回与某实体相关（1 跳）的实体 */
  related_to?: string
  sort?: string
  order?: 'asc' | 'desc'
  limit?: number
  offset?: number
}

export interface EntityListResponse {
  items?: GNode[]
  total?: number
  limit?: number
  offset?: number
  has_more?: boolean
}

export interface EntityNode {
  id: string
  key?: string
  label: Label
  name: string
  sub?: string
  status?: string
  props?: Record<string, unknown>
}

export interface RelationEvidence {
  source_type?: string | null
  quote?: string | null
  quote_hash?: string | null
  start_line?: number | null
  heading_path?: string | null
  confidence?: number | null
  verified?: boolean | null
}

export interface RelationItem {
  id: string
  key?: string
  type: string
  direction: 'out' | 'in'
  label: Label
  name: string
  sub?: string
  status?: string
  /** v3：关系来源（agent/manual/sync） */
  agent?: string
  evidence?: RelationEvidence
  created_at?: string
  updated_at?: string
}

export interface SectionItem {
  id: string
  key?: string
  path: string
  heading?: string
  heading_path?: string
  text: string
  start_line?: number
  order?: number
  anchor?: string
  updated_at?: string
  /** 乐观锁版本（后端可能用 rev 或 edit_version） */
  rev?: number
  edit_version?: number
  edited_by?: string
  archived_at?: string
  source_hash?: string
}

export interface AssetItem {
  id: string
  path: string
  display_path?: string
  name?: string
  original_name?: string
  title?: string
  mime?: string
  size?: number
  sha256?: string
  created_at?: string
}

/** GET /entities/{ref}/detail（docs/09 旧契约，v3 保留） */
export interface EntityDetailResponse {
  node: EntityNode
  relations?: RelationItem[]
  assets?: AssetItem[]
}

export interface NormalizedEntityDetail {
  node: EntityNode
  relations: RelationItem[]
  assets: AssetItem[]
}

/** GET /entities/{ref}/evidence 的条目（:Evidence.content + DEFINED_IN 边元数据，无来源字段） */
export interface EvidenceItem {
  id?: string
  content?: string
  quote?: string
  source_type?: string
  confidence?: number | null
  verified?: boolean | null
  agent?: string
  created_at?: string
  updated_at?: string
  [key: string]: unknown
}

/** GET /entities/{ref}/evidence：Evidence 条目列表 + 真实总数 / 分页标记。 */
export type EntityEvidenceResponse =
  {
    entity?: EntityNode
    items?: EvidenceItem[]
    total?: number
    limit?: number
    has_more?: boolean
  }

/** 关系分组（v3 /entities/{ref}/relations 的 groups[] 元素）。 */
export interface RelationGroup {
  type: string
  direction: 'out' | 'in'
  label_zh?: string
  label_zh_rev?: string
  /** 注册表关系样式 token */
  style_token?: string
  total?: number
  items: RelationItem[]
}

/** GET /entities/{ref}/relations（v3 新增）。既支持扁平数组，也支持 {entity, groups, total}。 */
export type EntityRelationsResponse =
  | RelationItem[]
  | {
      entity?: EntityNode
      items?: RelationItem[]
      relations?: RelationItem[]
      groups?: RelationGroup[]
      total?: number
    }

/** GET /entities/similar（v3 新增） */
export interface SimilarEntityItem {
  id: string
  key?: string
  label: Label
  name: string
  sub?: string
  score?: number
}

export interface SimilarResponse {
  items?: SimilarEntityItem[]
}

/* ---------------- 搜索 ---------------- */

export interface SearchNodeResult {
  id: string
  key?: string
  label: Label
  name: string
  sub?: string
  /** 实体状态（实体行状态徽标用） */
  status?: string
  match?: string
  score?: number
  /** v3 双索引 RRF 融合分 */
  rrf?: number
  /** 命中所属字段（name/key/aliases 等） */
  field?: string
}

export interface SearchSectionResult {
  id: string
  key?: string
  path: string
  heading?: string
  snippet: string
  score?: number
  /** v3 双索引 RRF 融合分 */
  rrf?: number
  /** 软归档时间；仅 include_archived=true 时可能非空 */
  archived_at?: string
}

export interface SearchQuery {
  q: string
  limit?: number
  /** 兼容分页（未传 entity_offset / section_offset 时后端沿用该值） */
  offset?: number
  /** 实体面板独立分页 */
  entity_offset?: number
  /** 原文面板独立分页 */
  section_offset?: number
  /** 类型过滤（多选 OR） */
  types?: Label[] | string
  /** 状态过滤（多选 OR） */
  statuses?: string[] | string
  /** 主机过滤（多选 OR，值为 server:<key>） */
  hosts?: string[] | string
  /** 项目过滤（多选 OR，值为 project:<key>） */
  projects?: string[] | string
  /** 原文结果是否包含已软归档的 Section（默认不包含） */
  include_archived?: boolean
}

/** 分面候选项（后端 /v2/search facets.* 元素；计数已排除该维度自身筛选） */
export interface FacetItem {
  value: string
  label: string
  count: number
  selected: boolean
}

/** 分面维度：类型 / 状态 / 主机 / 项目 */
export interface SearchFacets {
  type?: FacetItem[]
  status?: FacetItem[]
  host?: FacetItem[]
  project?: FacetItem[]
}

/** 后端回显的实际生效筛选 */
export interface SearchAppliedFilters {
  types: string[]
  statuses: string[]
  hosts: string[]
  projects: string[]
}

export interface SearchResponse {
  nodes?: SearchNodeResult[]
  sections?: SearchSectionResult[]
  limit?: number
  offset?: number
  entity_offset?: number
  section_offset?: number
  has_more?: boolean
  totals?: { nodes?: number; sections?: number }
  /** 请求回显：类型 */
  types?: string[]
  /** 分面菜单与筛选回显 */
  facets?: SearchFacets
  filters?: SearchAppliedFilters
  /** 查询生成时间（后端返回，用于搜索结果页脚） */
  generated_at?: string
}

/* ---------------- 文档 / 原文 ---------------- */

export interface DocumentItem {
  id: string
  key?: string
  path: string
  title: string
  chapter?: string
  managed_by?: 'file' | 'web'
  section_count?: number
  created_at?: string
  updated_at?: string
  archived_at?: string
  archived_by?: string
  archive_reason?: string
  created_by?: string
  updated_by?: string
  counts?: { sections?: number; active?: number; archived?: number }
}

export interface DocumentListQuery {
  managed_by?: 'file' | 'web'
  q?: string
  limit?: number
  offset?: number
}

export interface DocumentListResponse {
  items: DocumentItem[]
  total: number
  limit?: number
  offset?: number
  has_more?: boolean
}

export interface DocumentSectionsResponse {
  document: DocumentItem
  items: SectionItem[]
  total: number
  /** 传 limit 时返回分页信封（v3） */
  limit?: number
  offset?: number
  has_more?: boolean
}

export interface DocumentQuery {
  include_text?: boolean | number
  include_archived?: boolean | number
  /** 不传 = 全量（供同步脚本）；传 = 分页信封（v3） */
  limit?: number
  offset?: number
}

export interface SectionRevision {
  name: string
  size: number
  created_at?: string
}

export interface SectionRevisionDetail extends SectionRevision {
  text?: string
}

/* ---------------- 统计 ---------------- */

/** 最近更新条目（/stats recent[]） */
export interface RecentEntityItem extends GNode {
  updated_at?: string
}

/** 状态文件元信息（backup_meta / health_meta）。 */
export interface StatusFileMeta {
  path?: string
  modified_at?: string | null
  age_seconds?: number | null
}

export interface StatsLabelBucket {
  total?: number
  unresolved?: number
  resolved?: number
  by_status?: Record<string, number>
  offline?: number
}

/**
 * GET /api/v2/stats（v3）：仪表盘/管理页唯一统计入口。
 * 结构以 backend v3 stats.py 为准（frontend-pages 已按实际响应归一化）。
 */
export interface StatsResponse {
  generated_at?: string
  degraded?: boolean
  schema?: {
    ready?: boolean
    expected?: string
    actual?: string
    error?: string | null
    checked_at?: string
  }
  counts?: OverviewCounts
  counts_active?: OverviewCounts
  total?: number
  status_distribution?: Record<string, Record<string, number>>
  issues?: StatsLabelBucket
  servers?: StatsLabelBucket
  projects?: StatsLabelBucket
  services?: StatsLabelBucket
  archived?: number
  recent?: RecentEntityItem[]
  documents?: { total?: number; web?: number; file?: number; legacy?: number }
  sections?: { total?: number; active?: number }
  backup?: {
    status?: string
    finished_at?: string
    size_bytes?: number
    snapshot?: string
    error?: string
    [key: string]: unknown
  } | null
  backup_meta?: StatusFileMeta | null
  health?: {
    status?: string
    checked_at?: string
    failed?: string[]
    passed?: number
    total?: number
    [key: string]: unknown
  } | null
  health_meta?: StatusFileMeta | null
  [key: string]: unknown
}

/* ---------------- 回收站 / 资产 ---------------- */

export interface DeletedNodeItem extends GNode {
  summary?: string
  deleted_at?: string
  deleted_by?: string
  reason?: string
}

export interface ArchivedResponse {
  items?: DeletedNodeItem[]
  total?: number
  limit?: number
  offset?: number
  has_more?: boolean
}

export interface AssetDeadLink {
  section_id: string
  path: string
  url: string
}

export interface AssetOrphan {
  path: string
  size: number
  mtime?: string
}

export interface AssetHealth {
  dead_links?: AssetDeadLink[]
  orphans?: AssetOrphan[]
  stats?: Record<string, number>
}

/* ---------------- 认证 / 健康 ---------------- */

export interface MeResponse {
  authenticated?: boolean
  username?: string
}

export interface HealthResponse {
  neo4j?: string
  version?: string
  schema_version?: string
  [key: string]: unknown
}

/* ---------------- 写入载荷 ---------------- */

export interface CreatedNodeResponse {
  node: EntityNode
}

export interface CreateEntityPayload {
  label: Label
  properties: Record<string, unknown>
  /** v4：非 Core 节点上级（ORBITS 目标 ref）；Service 必填 */
  parent?: string
  /** 兼容旧参：Service 宿主（Server ref） */
  host?: string
  /** create_only 同名同 key 返回 409 */
  create_only?: boolean
}

export interface PatchEntityPayload {
  properties?: Record<string, unknown>
  /** v4：同事务改挂 ORBITS 上级（支持与 properties.rank 一并更新） */
  parent?: string
  /** 别名只接受增量字段；properties.aliases 传了会 400 */
  aliases_add?: string[]
  aliases_remove?: string[]
}

export interface CreateRelationPayload {
  type: string
  from_ref: string
  to_ref: string
  evidence?: { source_type?: string; quote?: string; section_ref?: string }
}

export interface CreateSectionPayload {
  entity_ref?: string
  document_ref?: string
  heading?: string
  text: string
  anchor?: string
  order?: number
  heading_path?: string
  /** v3 同步通道：new_hash 与正文一致即可写入 source_hash */
  sync?: { new_hash: string }
}

export interface SaveSectionPayload {
  text: string
  rev: number
  heading?: string
  heading_path?: string
  order?: number
  anchor?: string
  aliases?: string[]
  /** v3：file 文档仅 Bearer + 合法 sync 可写 */
  sync?: { base_hash: string; new_hash: string; override?: boolean }
}

/** 409 错误体（file_managed / sync_conflict / ambiguous_ref）。 */
export interface ConflictPayload {
  code?: 'file_managed' | 'sync_conflict' | 'ambiguous_ref'
  message?: string
  candidates?: Array<{ id?: string; key?: string; label?: string; name?: string }>
}
