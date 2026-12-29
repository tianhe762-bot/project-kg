import { encodeRef, http } from './client'
import type {
  ArchivedResponse,
  AssetHealth,
  CreateEntityPayload,
  CreateRelationPayload,
  DeletedNodeItem,
  EntityDetailResponse,
  EvidenceItem,
  EntityListQuery,
  EntityListResponse,
  GNode,
  NormalizedEntityDetail,
  PatchEntityPayload,
  SimilarResponse,
  RelationItem,
  RelationGroup,
  EntityEvidenceResponse as EvidenceResponse,
  EntityRelationsResponse as RelationsResponse
} from './types'

const enc = encodeRef

function normalizeEntity(raw: unknown): { id: string; key?: string; label: GNode['label']; name: string; props?: Record<string, unknown> } {
  const record = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>
  const id = String(record.id || '')
  const key = typeof record.key === 'string' && record.key ? record.key : undefined
  return {
    id,
    key,
    label: record.label as GNode['label'],
    name: String(record.name || key || id),
    props: record.props && typeof record.props === 'object' ? (record.props as Record<string, unknown>) : undefined
  }
}

function unwrapNode(data: unknown): NormalizedEntityDetail['node'] {
  const record = (data && typeof data === 'object' ? data : {}) as Record<string, unknown>
  const inner = record.node && typeof record.node === 'object' ? record.node : record
  return normalizeEntity(inner)
}

function normalizeRelations(data: RelationsResponse | undefined): RelationItem[] {
  if (Array.isArray(data)) return data
  if (!data) return []
  if (Array.isArray(data.items)) return data.items
  if (Array.isArray(data.relations)) return data.relations
  // v3 实际响应：{entity, groups:[{type, direction, label_zh, label_zh_rev, items}], total}
  if (Array.isArray(data.groups)) {
    return data.groups.flatMap((group) =>
      (Array.isArray(group.items) ? group.items : []).map((item) => ({
        ...item,
        type: item.type || group.type,
        direction: item.direction || group.direction
      }))
    )
  }
  return []
}

function normalizeRelationGroups(data: RelationsResponse | undefined): RelationGroup[] {
  if (!data || Array.isArray(data)) return []
  return Array.isArray(data.groups) ? data.groups : []
}

function normalizeEvidence(data: EvidenceResponse | undefined): EvidenceItem[] {
  if (!data) return []
  const items = Array.isArray(data.items) ? data.items : []
  return items
    .filter((item): item is EvidenceItem => Boolean(item && item.id))
    .map((item) => ({
      id: item.id,
      content: item.content || '',
      quote: item.quote,
      source_type: item.source_type,
      confidence: item.confidence,
      verified: item.verified,
      agent: item.agent,
      created_at: item.created_at,
      updated_at: item.updated_at
    }))
}

export const entityApi = {
  /** GET /v2/entities：列表（v3 扩展 status/status_group/related_to/sort/order） */
  list: async (query: EntityListQuery = {}): Promise<EntityListResponse> => {
    const data = await http.get<EntityListResponse>('/v2/entities', {
      query: {
        label: query.label,
        q: query.q,
        status: query.status,
        status_group: query.status_group,
        related_to: query.related_to,
        sort: query.sort,
        order: query.order,
        limit: query.limit,
        offset: query.offset
      }
    })
    return {
      items: Array.isArray(data?.items) ? data.items : [],
      total: typeof data?.total === 'number' ? data.total : 0,
      limit: data?.limit,
      offset: data?.offset,
      has_more: data?.has_more
    }
  },

  /** GET /v2/entities/{ref}/detail：节点 + 关系 + 资产（sections 恒为空，A 方案） */
  detail: async (ref: string, includeArchived = false): Promise<NormalizedEntityDetail> => {
    const data = await http.get<EntityDetailResponse>('/v2/entities/' + enc(ref) + '/detail', {
      query: includeArchived ? { include_archived: 1 } : undefined
    })
    return {
      node: unwrapNode(data),
      relations: Array.isArray(data?.relations) ? data.relations : [],
      assets: Array.isArray(data?.assets) ? data.assets : []
    }
  },

  /** GET /v2/entities/{ref}：单实体（返回节点） */
  get: async (ref: string): Promise<GNode> => {
    const data = await http.get<unknown>('/v2/entities/' + enc(ref))
    return unwrapNode(data) as GNode
  },

  /** GET /v2/entities/{ref}/relations（v3 新增）：扁平化 RelationItem[]（groups 展开） */
  relations: async (ref: string): Promise<RelationItem[]> => {
    const data = await http.get<RelationsResponse>('/v2/entities/' + enc(ref) + '/relations')
    return normalizeRelations(data)
  },

  /** 关系分组原样返回（档案页按 groups 展示正/反向中文名，避免二次分组）。 */
  relationsGrouped: async (ref: string): Promise<RelationGroup[]> => {
    const data = await http.get<RelationsResponse>('/v2/entities/' + enc(ref) + '/relations')
    return normalizeRelationGroups(data)
  },

  /** GET /v2/entities/{ref}/evidence：归一化为内容 + 边元数据的 EvidenceItem[] */
  evidence: async (ref: string): Promise<EvidenceItem[]> => {
    const data = await http.get<EvidenceResponse>('/v2/entities/' + enc(ref) + '/evidence')
    return normalizeEvidence(data)
  },

  /** 证据原样返回（内容 + 边元数据）。 */
  evidenceRaw: (ref: string) =>
    http.get<EvidenceResponse>('/v2/entities/' + enc(ref) + '/evidence'),

  /** GET /v2/entities/similar（v3 新增；新建记录型实体前查重） */
  similar: async (label: string, text: string, limit = 10) => {
    const data = await http.get<SimilarResponse>('/v2/entities/similar', {
      query: { label, text, limit },
      silentToast: true
    })
    return Array.isArray(data?.items) ? data.items : []
  },

  /** POST /v2/entities：新建（create_only → 409） */
  create: async (payload: CreateEntityPayload): Promise<NormalizedEntityDetail['node']> => {
    const data = await http.post<unknown>('/v2/entities', payload)
    return unwrapNode(data)
  },

  /** PATCH /v2/entities/{ref}：属性更新 / aliases_add / aliases_remove */
  update: async (ref: string, payload: PatchEntityPayload): Promise<NormalizedEntityDetail['node']> => {
    const data = await http.patch<unknown>('/v2/entities/' + enc(ref), payload)
    return unwrapNode(data)
  },

  /** POST /v2/entities/{ref}/archive：软删除（回收站） */
  archive: (ref: string, reason = 'user-soft-delete') =>
    http.post<void>('/v2/entities/' + enc(ref) + '/archive', { reason }),

  /** POST /v2/entities/{ref}/restore */
  restore: async (ref: string): Promise<NormalizedEntityDetail['node']> => {
    const data = await http.post<unknown>('/v2/entities/' + enc(ref) + '/restore', {})
    return unwrapNode(data)
  },

  /** POST /v2/entities/{ref}/sections：给实体追加正文（web 文档） */
  addSection: (ref: string, heading: string, text: string) =>
    http.post<{ section_id: string; key?: string }>('/v2/entities/' + enc(ref) + '/sections', { heading, text }),

  /** GET /v2/archived：回收站列表 */
  archived: async (query: { label?: string; limit?: number; offset?: number } = {}): Promise<{ items: DeletedNodeItem[]; total: number }> => {
    const data = await http.get<ArchivedResponse>('/v2/archived', {
      query: { label: query.label, limit: query.limit, offset: query.offset }
    })
    return {
      items: Array.isArray(data?.items) ? data.items : [],
      total: typeof data?.total === 'number' ? data.total : 0
    }
  }
}

export const relationApi = {
  create: (payload: CreateRelationPayload) =>
    http.post<{ created?: boolean }>('/v2/relations', payload),
  remove: (type: string, fromRef: string, toRef: string) =>
    http.del<void>('/v2/relations', { query: { type, from_ref: fromRef, to_ref: toRef } })
}

export const assetApi = {
  health: () => http.get<AssetHealth>('/v2/assets/health'),
  deleteOrphans: (paths: string[]) =>
    http.post<{ removed: string[] }>('/v2/assets/orphans/delete', { paths, confirm: true })
}
