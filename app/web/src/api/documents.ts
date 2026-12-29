import { encodeRef, http } from './client'
import type {
  DocumentItem,
  DocumentListQuery,
  DocumentListResponse,
  DocumentQuery,
  DocumentSectionsResponse,
  SaveSectionPayload,
  SectionItem,
  SectionRevision,
  SectionRevisionDetail
} from './types'

const enc = encodeRef

export const documentApi = {
  /** GET /v2/documents（v3）：文档列表（managed_by/q 过滤 + 分页，含已归档） */
  list: async (query: DocumentListQuery = {}): Promise<DocumentListResponse> => {
    const data = await http.get<DocumentListResponse>('/v2/documents', {
      query: {
        managed_by: query.managed_by,
        q: query.q,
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

  /** POST /v2/documents：新建/获取 Document（path 相对 + 白名单前缀） */
  create: (payload: { path: string; title?: string; actor?: string; create_only?: boolean }) =>
    http.post<DocumentItem>('/v2/documents', payload),

  /** GET /v2/documents/{ref}（v3 新增）：文档元信息 */
  get: (ref: string) => http.get<DocumentItem>('/v2/documents/' + enc(ref)),

  /** GET /v2/documents/{ref}/sections：默认全量；传 limit 返回分页信封 */
  sections: async (ref: string, query: DocumentQuery = {}): Promise<DocumentSectionsResponse> => {
    const data = await http.get<DocumentSectionsResponse>('/v2/documents/' + enc(ref) + '/sections', {
      query: {
        include_text: query.include_text,
        include_archived: query.include_archived,
        limit: query.limit,
        offset: query.offset
      }
    })
    return {
      document: data?.document,
      items: Array.isArray(data?.items) ? data.items : [],
      total: typeof data?.total === 'number' ? data.total : 0,
      limit: data?.limit,
      offset: data?.offset,
      has_more: data?.has_more
    }
  },

  /** POST /v2/documents/{ref}/convert（v3 新增）：切换 file/web 管理方 */
  convert: (ref: string, payload: { managed_by: 'file' | 'web'; actor?: string }) =>
    http.post<DocumentItem>('/v2/documents/' + enc(ref) + '/convert', payload)
}

export const sectionApi = {
  /** GET /v2/sections/{ref}：单节正文 */
  get: (ref: string) => http.get<SectionItem>('/v2/sections/' + enc(ref)),

  /** POST /v2/sections：新建节（v3 sync.new_hash 通道） */
  create: (payload: {
    entity_ref?: string
    document_ref?: string
    heading?: string
    text: string
    anchor?: string
    order?: number
    heading_path?: string
    sync?: { new_hash: string }
  }) => http.post<{ section_id: string; key?: string }>('/v2/sections', payload),

  /** PUT /v2/sections/{ref}：编辑（text+rev 乐观锁；file 文档需 Bearer+sync） */
  save: (ref: string, payload: SaveSectionPayload) =>
    http.put<{ rev?: number }>('/v2/sections/' + enc(ref), payload),

  /** POST /v2/sections/{ref}/archive：软归档（只写 archived_at，不打 :Archived） */
  archive: (ref: string, reason = 'user-archive') =>
    http.post<{ id: string; key?: string; archived: boolean }>('/v2/sections/' + enc(ref) + '/archive', { reason }),

  /** POST /v2/sections/{ref}/restore */
  restore: (ref: string) =>
    http.post<{ id: string; key?: string; restored: boolean }>('/v2/sections/' + enc(ref) + '/restore', {}),

  /** GET /v2/sections/{ref}/revisions（默认 50） */
  revisions: async (ref: string, limit = 50): Promise<SectionRevision[]> => {
    const data = await http.get<SectionRevision[] | { items?: SectionRevision[] }>(
      '/v2/sections/' + enc(ref) + '/revisions',
      { query: { limit } }
    )
    return Array.isArray(data) ? data : data.items || []
  },

  /** GET /v2/sections/{ref}/revisions/{name} */
  revision: (ref: string, name: string) =>
    http.get<SectionRevisionDetail>('/v2/sections/' + enc(ref) + '/revisions/' + enc(name)),

  /** 回滚 = 读旧版本 + 保存（保持原有乐观锁语义） */
  rollback: async (ref: string, name: string, rev: number) => {
    const detail = await sectionApi.revision(ref, name)
    const text = typeof detail.text === 'string' ? detail.text : ''
    const saved = await sectionApi.save(ref, { text, rev })
    return { rev: saved.rev ?? rev + 1, text }
  }
}
