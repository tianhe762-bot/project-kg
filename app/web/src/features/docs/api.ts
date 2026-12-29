/**
 * 文档中心 API（feature 层）。
 *
 * 已就绪：GET /v2/documents/{ref}、GET /v2/documents/{ref}/sections、POST convert、
 * Section 编辑/修订（复用 api/documents.ts）。
 * 已就绪：GET /v2/documents（列表：managed_by/q 过滤；归档文档一并返回）；
 * A 方案下 Evidence 不指向 Section，阅读器不再展示“引用实体”。
 */
import { encodeRef, http } from '@/api/client'
import { documentApi, sectionApi } from '@/api/documents'
import type { DocumentItem, DocumentSectionsResponse, SectionItem, SectionRevision } from '@/api/types'

const enc = encodeRef

export interface DocumentListView {
  id: string
  key?: string
  path: string
  title: string
  managed_by: 'file' | 'web'
  section_count?: number
  updated_at?: string
  archived_at?: string
  archived_by?: string
  archive_reason?: string
}

export interface DocumentListResponse {
  items: DocumentListView[]
  total: number
  limit?: number
  offset?: number
  has_more?: boolean
}

export interface DocumentDetailView extends DocumentItem {
  created_at?: string
  updated_at?: string
  counts?: { sections?: number; active?: number; archived?: number }
}

function normalizeDocument(raw: unknown): DocumentDetailView {
  const record = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
  const path = String(record.path || '')
  const managed = record.managed_by === 'web' ? 'web' : 'file'
  return {
    id: String(record.id || ''),
    key: typeof record.key === 'string' ? record.key : undefined,
    path,
    title: String(record.title || path),
    chapter: typeof record.chapter === 'string' ? record.chapter : undefined,
    managed_by: managed,
    section_count: typeof record.section_count === 'number' ? record.section_count : undefined,
    created_at: typeof record.created_at === 'string' ? record.created_at : undefined,
    updated_at: typeof record.updated_at === 'string' ? record.updated_at : undefined,
    created_by: typeof record.created_by === 'string' ? record.created_by : undefined,
    updated_by: typeof record.updated_by === 'string' ? record.updated_by : undefined,
    archived_at: typeof record.archived_at === 'string' ? record.archived_at : undefined,
    archived_by: typeof record.archived_by === 'string' ? record.archived_by : undefined,
    archive_reason: typeof record.archive_reason === 'string' ? record.archive_reason : undefined,
    counts: record.counts && typeof record.counts === 'object' ? (record.counts as DocumentDetailView['counts']) : undefined
  }
}

/** 文档列表（backend-api 待补接口）；404/未实现时抛 ApiError 由页面降级。 */
export async function fetchDocumentList(query: {
  managed_by?: 'file' | 'web' | 'all'
  archived?: 'all' | 'active' | 'archived'
  q?: string
  limit?: number
  offset?: number
}): Promise<DocumentListResponse> {
  const data = await http.get<Record<string, unknown>>('/v2/documents', {
    query: {
      managed_by: query.managed_by && query.managed_by !== 'all' ? query.managed_by : undefined,
      archived: query.archived && query.archived !== 'all' ? query.archived : undefined,
      q: query.q,
      limit: query.limit,
      offset: query.offset
    },
    silentToast: true
  })
  const rawItems = Array.isArray(data?.items) ? data.items : []
  const items: DocumentListView[] = rawItems.map((raw) => {
    const record = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
    const path = String(record.path || '')
    return {
      id: String(record.id || ''),
      key: typeof record.key === 'string' ? record.key : undefined,
      path,
      title: String(record.title || path),
      managed_by: record.managed_by === 'web' ? 'web' : 'file',
      section_count: typeof record.section_count === 'number' ? record.section_count : undefined,
      updated_at: typeof record.updated_at === 'string' ? record.updated_at : undefined,
      archived_at: typeof record.archived_at === 'string' ? record.archived_at : undefined,
      archived_by: typeof record.archived_by === 'string' ? record.archived_by : undefined,
      archive_reason: typeof record.archive_reason === 'string' ? record.archive_reason : undefined
    }
  })
  return {
    items,
    total: typeof data?.total === 'number' ? data.total : items.length,
    limit: typeof data?.limit === 'number' ? data.limit : undefined,
    offset: typeof data?.offset === 'number' ? data.offset : undefined,
    has_more: Boolean(data?.has_more)
  }
}

export async function fetchDocument(ref: string): Promise<DocumentDetailView> {
  const data = await http.get<unknown>('/v2/documents/' + enc(ref))
  return normalizeDocument(data)
}

export function fetchDocumentSections(ref: string, includeArchived = false): Promise<DocumentSectionsResponse> {
  return documentApi.sections(ref, { include_text: 1, include_archived: includeArchived ? 1 : 0 })
}

export function convertDocument(ref: string, managedBy: 'file' | 'web'): Promise<DocumentItem> {
  return documentApi.convert(ref, { managed_by: managedBy })
}

export function saveSection(ref: string, text: string, rev: number): Promise<{ rev?: number }> {
  return sectionApi.save(ref, { text, rev })
}

export function listSectionRevisions(ref: string, limit = 50): Promise<SectionRevision[]> {
  return sectionApi.revisions(ref, limit)
}

export function fetchSectionRevision(ref: string, name: string): Promise<{ text?: string; name: string }> {
  return sectionApi.revision(ref, name)
}

/** 阅读器内“引用该节的实体”（待后端接口；缺失时返回空数组，不阻断阅读）。 */
export async function fetchSectionEntities(sectionRef: string): Promise<Array<{ id: string; key?: string; label: string; name: string }>> {
  try {
    const data = await http.get<Record<string, unknown>>('/v2/sections/' + enc(sectionRef) + '/entities', {
      silentToast: true
    })
    const items = Array.isArray(data?.items) ? data.items : Array.isArray(data) ? data : []
    return items
      .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object')
      .map((item) => ({
        id: String(item.id || ''),
        key: typeof item.key === 'string' ? item.key : undefined,
        label: String(item.label || ''),
        name: String(item.name || item.id || '')
      }))
      .filter((item) => item.id)
  } catch {
    return []
  }
}

export type { DocumentItem, DocumentSectionsResponse, SectionItem, SectionRevision }

/** 取消文档归档：POST /v2/documents/{ref}/restore */
export async function restoreDocument(ref: string): Promise<void> {
  await http.post('/v2/documents/' + enc(ref) + '/restore', { actor: 'web' })
}
