import { http } from './client'
import type { SearchQuery, SearchResponse } from './types'

/** 多值筛选统一转逗号分隔字符串；空数组视为不过滤。 */
function csv(value?: string[] | string): string | undefined {
  if (value === undefined) return undefined
  if (Array.isArray(value)) return value.length > 0 ? value.join(',') : undefined
  return value || undefined
}

export const searchApi = {
  /**
   * GET /v2/search：实体（双索引 RRF）+ 原文全文 + 分面筛选。
   * - 关键词可空（空查询只回 facets，供用户先点选筛选）
   * - types/statuses/hosts/projects 多选 OR
   * - entity_offset / section_offset 让实体与原文各自独立翻页
   */
  search: async (query: SearchQuery): Promise<SearchResponse> => {
    const data = await http.get<SearchResponse>('/v2/search', {
      query: {
        q: query.q,
        limit: query.limit,
        offset: query.offset,
        entity_offset: query.entity_offset,
        section_offset: query.section_offset,
        types: csv(query.types),
        statuses: csv(query.statuses),
        hosts: csv(query.hosts),
        projects: csv(query.projects),
        include_archived: query.include_archived === undefined ? undefined : query.include_archived
      }
    })
    return {
      nodes: Array.isArray(data?.nodes) ? data.nodes : [],
      sections: Array.isArray(data?.sections) ? data.sections : [],
      limit: data?.limit,
      offset: data?.offset,
      entity_offset: data?.entity_offset,
      section_offset: data?.section_offset,
      has_more: data?.has_more,
      totals: data?.totals,
      types: data?.types,
      facets: data?.facets,
      filters: data?.filters,
      generated_at: data?.generated_at
    }
  }
}
