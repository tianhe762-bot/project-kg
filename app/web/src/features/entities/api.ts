/**
 * 实体 feature API（档案页 / 列表页 / 回收站用）。
 *
 * 只通过 @/api/client 的 http 访问后端；shapes 按 backend v4.0 实际响应归一化：
 * - GET /v2/entities/{ref}/detail → {node,relations,sections,assets}
 * - GET /v2/entities/{ref}/relations → {entity,groups,total}（v3 新增）
 * - GET /v2/entities/{ref}/evidence → {entity,items:[{id,content,quote,source_type,...}],total,limit,has_more}（仅内容+边元数据）
 * - GET /v2/entities → {items,total,limit,offset,has_more}
 * - GET /v2/archived → {items,total,limit,offset,has_more}
 * - PATCH /v2/entities/{ref} → 节点（扁平属性）；别名只走 aliases_add/aliases_remove
 */
import { encodeRef, http } from '@/api/client'
import { entityApi } from '@/api/entities'
import type {
  AssetHealth,
  AssetItem,
  EntityListQuery,
  EntityListResponse,
  GNode,
  SectionItem
} from '@/api/types'

import type { Label } from '@/api/types'

const enc = encodeRef

export interface EntityNodeView {
  id: string
  key?: string
  label: Label
  name: string
  sub?: string
  status?: string
  props: Record<string, unknown>
}

export interface DetailRelationItem {
  id: string
  key?: string
  type: string
  direction: 'out' | 'in'
  label?: Label
  name: string
  status?: string
}

export interface EntityDetailView {
  node: EntityNodeView
  relations: DetailRelationItem[]
  assets: AssetItem[]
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

export interface EntityRelationItem {
  id: string
  key?: string
  label?: Label
  name: string
  status?: string
  agent?: string
  evidence?: RelationEvidence
  created_at?: string
  updated_at?: string
}

export interface EntityRelationGroup {
  type: string
  direction: 'out' | 'in'
  label_zh: string
  label_zh_rev?: string
  style_token?: string
  total: number
  items: EntityRelationItem[]
}

export interface EvidenceItem {
  id: string
  /** 证据内容（:Evidence.content） */
  content: string
  quote?: string
  source_type?: string
  confidence?: number | null
  verified?: boolean | null
  agent?: string
  created_at?: string
  updated_at?: string
}

/** GET /v2/entities/{ref}/evidence 的归一化结果（保留分页/总数提示）。 */
export interface EntityEvidenceView {
  items: EvidenceItem[]
  total: number
  limit?: number
  hasMore: boolean
}

export interface ArchivedItem {
  id: string
  key?: string
  /** 原始归档标签；历史遗留类型（如已下线的 Solution）可能不在当前 Label 枚举内，空串表示未知 */
  label: string
  name: string
  summary?: string
  status?: string
  deleted_at?: string
  deleted_by?: string
  reason?: string
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {}
}

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string')
}

function normalizeNode(raw: unknown, fallbackLabel?: Label): EntityNodeView {
  const record = asRecord(raw)
  const inner = asRecord(record.node)
  const source = Object.keys(inner).length > 0 ? inner : record
  const props = asRecord(source.props)
  const label = (source.label || fallbackLabel || 'Server') as Label
  // detail 的 node 包装层不带 status，状态在 props.status 里；列表项则在顶层。
  const status =
    typeof source.status === 'string'
      ? source.status
      : typeof props.status === 'string'
        ? props.status
        : undefined
  return {
    id: String(source.id || ''),
    key: typeof source.key === 'string' && source.key ? source.key : undefined,
    label,
    name: String(source.name || source.key || source.id || ''),
    sub: typeof source.sub === 'string' ? source.sub : undefined,
    status,
    props
  }
}

export async function fetchEntityDetail(ref: string, includeArchived = false): Promise<EntityDetailView> {
  const data = await http.get<Record<string, unknown>>('/v2/entities/' + enc(ref) + '/detail', {
    query: includeArchived ? { include_archived: 1 } : undefined
  })
  const node = normalizeNode(data?.node)
  const relations = Array.isArray(data?.relations) ? (data.relations as DetailRelationItem[]) : []
  const assets = Array.isArray(data?.assets) ? (data.assets as AssetItem[]) : []
  return {
    node,
    relations,
    assets
  }
}

export async function fetchEntityRelations(ref: string): Promise<EntityRelationGroup[]> {
  const data = await http.get<Record<string, unknown>>('/v2/entities/' + enc(ref) + '/relations')
  const groups = Array.isArray(data?.groups) ? data.groups : []
  return groups.map((raw) => {
    const group = asRecord(raw)
    const items = Array.isArray(group.items) ? group.items : []
    return {
      type: String(group.type || ''),
      direction: group.direction === 'in' ? 'in' : 'out',
      label_zh: String(group.label_zh || group.type || ''),
      label_zh_rev: typeof group.label_zh_rev === 'string' ? group.label_zh_rev : undefined,
      style_token: typeof group.style_token === 'string' ? group.style_token : undefined,
      total: typeof group.total === 'number' ? group.total : items.length,
      items: items.map((item) => {
        const row = asRecord(item)
        return {
          id: String(row.id || ''),
          key: typeof row.key === 'string' ? row.key : undefined,
          label: (row.label as Label) || undefined,
          name: String(row.name || row.id || ''),
          status: typeof row.status === 'string' ? row.status : undefined,
          agent: typeof row.agent === 'string' ? row.agent : undefined,
          evidence: row.evidence ? (row.evidence as RelationEvidence) : undefined,
          created_at: typeof row.created_at === 'string' ? row.created_at : undefined,
          updated_at: typeof row.updated_at === 'string' ? row.updated_at : undefined
        }
      })
    }
  })
}

export async function fetchEntityEvidence(ref: string, limit = 500): Promise<EntityEvidenceView> {
  const data = await http.get<Record<string, unknown>>('/v2/entities/' + enc(ref) + '/evidence', {
    query: { limit }
  })
  const rawItems = Array.isArray(data?.items) ? data.items : []
  const items = rawItems.map((raw) => {
    const row = asRecord(raw)
    return {
      id: String(row.id || ''),
      content: typeof row.content === 'string' ? row.content : '',
      quote: typeof row.quote === 'string' ? row.quote : undefined,
      source_type: typeof row.source_type === 'string' ? row.source_type : undefined,
      confidence: typeof row.confidence === 'number' ? row.confidence : null,
      verified: typeof row.verified === 'boolean' ? row.verified : null,
      agent: typeof row.agent === 'string' && row.agent ? row.agent : undefined,
      created_at: typeof row.created_at === 'string' ? row.created_at : undefined,
      updated_at: typeof row.updated_at === 'string' ? row.updated_at : undefined
    }
  })
  const total = typeof data?.total === 'number' ? data.total : items.length
  return {
    items,
    total,
    limit: typeof data?.limit === 'number' ? data.limit : limit,
    hasMore: data?.has_more === true || total > items.length
  }
}

/** GET /v2/entities（列表）：直接复用 api/entities 的归一化，但补一条 sort 回退。 */
export function listEntities(query: EntityListQuery): Promise<EntityListResponse> {
  return entityApi.list(query)
}

export interface PatchEntityBody {
  properties?: Record<string, unknown>
  parent?: string
  aliases_add?: string[]
  aliases_remove?: string[]
  actor?: string
}

/**
 * 业务归档：把 status 置为 archived（仍是 :Entity，可检索）。
 * 与 archiveEntity（放入回收站）不同；cascade 仅对 Project 生效，连带归档其 Issue/Service。
 */
export async function archiveBusiness(
  ref: string,
  options: { cascade?: boolean; reason?: string } = {}
): Promise<{ id: string; label: string; status: string; cascade: boolean; cascaded: { issues: number; services: number } }> {
  const data = await http.post<Record<string, unknown>>(
    '/v2/entities/' + enc(ref) + '/archive-business',
    { cascade: options.cascade === true, reason: options.reason || '', actor: 'web' }
  )
  const record = asRecord(data)
  const cascaded = asRecord(record.cascaded)
  return {
    id: String(record.id || ''),
    label: String(record.label || ''),
    status: String(record.status || 'archived'),
    cascade: record.cascade === true,
    cascaded: {
      issues: Number(cascaded.issues || 0),
      services: Number(cascaded.services || 0)
    }
  }
}

/** PATCH 返回扁平节点；补 layer 归一化为 EntityNodeView（props = 顶层业务字段）。 */
export async function patchEntity(ref: string, body: PatchEntityBody): Promise<EntityNodeView> {
  const data = await http.patch<Record<string, unknown>>('/v2/entities/' + enc(ref), body)
  const record = asRecord(data)
  const props: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(record)) {
    if (!['id', 'key', 'label'].includes(key)) props[key] = value
  }
  return {
    id: String(record.id || ''),
    key: typeof record.key === 'string' ? record.key : undefined,
    label: (record.label as Label) || 'Server',
    name: String(record.name || record.key || record.id || ''),
    status: typeof record.status === 'string' ? record.status : undefined,
    props
  }
}

export function archiveEntity(ref: string, reason = 'user-soft-delete'): Promise<void> {
  return http.post<void>('/v2/entities/' + enc(ref) + '/archive', { reason })
}

export function restoreEntity(ref: string): Promise<void> {
  return http.post<void>('/v2/entities/' + enc(ref) + '/restore', {})
}

export interface PurgeTrashPayload {
  confirm: true
  /** 指定节点（单条或批量）优先 */
  ids?: string[]
  /** 否则按归档标签清空（如全部 Solution） */
  label?: string
}

export interface PurgeTrashResult {
  deleted: number
  label?: string
  sample_ids: string[]
  snapshot_hint?: string
}

/**
 * 回收站永久删除（POST /v2/trash/purge，DETACH DELETE，不可恢复）。
 * 取法优先级：ids > label > 全部；必须 confirm=true。
 */
export async function purgeTrash(payload: PurgeTrashPayload): Promise<PurgeTrashResult> {
  const data = await http.post<Record<string, unknown>>('/v2/trash/purge', payload)
  return {
    deleted: typeof data?.deleted === 'number' ? data.deleted : 0,
    label: typeof data?.label === 'string' ? data.label : undefined,
    sample_ids: asStringList(data?.sample_ids),
    snapshot_hint: typeof data?.snapshot_hint === 'string' ? data.snapshot_hint : undefined
  }
}

export function mergeEntities(payload: {
  survivor: string
  victim: string
  canonical_key?: string
  canonical_name?: string
}): Promise<Record<string, unknown>> {
  return http.post<Record<string, unknown>>('/v2/merge', payload)
}

export function createRelation(payload: {
  type: string
  from_ref: string
  to_ref: string
  evidence?: { source_type?: string; quote?: string; section_ref?: string }
}): Promise<Record<string, unknown>> {
  return http.post<Record<string, unknown>>('/v2/relations', payload)
}

export function deleteRelation(type: string, fromRef: string, toRef: string): Promise<void> {
  return http.del<void>('/v2/relations', { query: { type, from_ref: fromRef, to_ref: toRef } })
}

/** 关系新建时的目标实体候选（按目标 label + 关键词检索，走 /entities?q）。 */
export async function findRelationTargets(label: Label, keyword: string, limit = 10): Promise<GNode[]> {
  if (!keyword.trim()) return []
  const data = await entityApi.list({ label, q: keyword.trim(), limit })
  return data.items || []
}

/** 回收站列表（service.list_archived 形状：items[].deleted_at/deleted_by）。 */
export async function listArchived(query: {
  label?: string
  limit?: number
  offset?: number
}): Promise<{ items: ArchivedItem[]; total: number }> {
  const data = await http.get<Record<string, unknown>>('/v2/archived', {
    query: { label: query.label || undefined, limit: query.limit, offset: query.offset }
  })
  const items = Array.isArray(data?.items) ? data.items : []
  return {
    total: typeof data?.total === 'number' ? data.total : 0,
    items: items.map((raw) => {
      const row = asRecord(raw)
      return {
        id: String(row.id || ''),
        key: typeof row.key === 'string' ? row.key : undefined,
        label: typeof row.label === 'string' ? row.label : '',
        name: String(row.name || row.id || ''),
        summary: typeof row.summary === 'string' ? row.summary : undefined,
        status: typeof row.status === 'string' ? row.status : undefined,
        deleted_at: typeof row.deleted_at === 'string' ? row.deleted_at : undefined,
        deleted_by: typeof row.deleted_by === 'string' ? row.deleted_by : undefined,
        reason: typeof row.reason === 'string' ? row.reason : undefined
      }
    })
  }
}

// 兼容导出：避免页面直接依赖 api/entities 的 asset 类型细节
export type { AssetHealth, AssetItem, GNode, SectionItem }
export { asStringList }
