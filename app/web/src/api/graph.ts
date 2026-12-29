import { http } from './client'
import type { GEdge, GNode, GraphResponse, Label, OverviewResponse } from './types'

export interface OverviewOptions {
  maxRank?: number
  includeArchived?: boolean
}

export interface FocusOptions {
  labels?: Label[]
  includeIssues?: boolean
}

export interface GraphDataSource {
  overview: (options?: OverviewOptions) => Promise<OverviewResponse>
  focus: (focus: string, depth: 1 | 2 | 3 | 'all', labelsOrOpts?: Label[] | FocusOptions) => Promise<GraphResponse>
}

/** v4 读图 API（真数据直出，零假推导边）。 */
export const graphApi: GraphDataSource = {
  async overview(options?: OverviewOptions) {
    const data = await http.get<OverviewResponse>('/v2/overview', {
      query: {
        max_rank: options?.maxRank,
        include_archived: options?.includeArchived === undefined ? undefined : options.includeArchived
      }
    })
    return {
      nodes: normalizeNodes(data?.nodes),
      edges: normalizeEdges(data?.edges),
      counts: data?.counts,
      countsActive: data?.countsActive,
      max_rank: data?.max_rank,
      include_archived: data?.include_archived
    }
  },
  async focus(focus: string, depth: 1 | 2 | 3 | 'all' = 1, labelsOrOpts?: Label[] | FocusOptions) {
    const labels = Array.isArray(labelsOrOpts) ? labelsOrOpts : labelsOrOpts?.labels
    const includeIssues = Array.isArray(labelsOrOpts) ? undefined : labelsOrOpts?.includeIssues
    const data = await http.get<GraphResponse>('/v2/graph', {
      query: {
        focus,
        depth,
        labels: labels && labels.length > 0 ? labels.join(',') : undefined,
        include_issues: includeIssues === undefined ? undefined : includeIssues
      }
    })
    return {
      focus: data?.focus,
      nodes: normalizeNodes(data?.nodes),
      edges: normalizeEdges(data?.edges),
      truncated: Boolean(data?.truncated),
      omitted_by_type: data?.omitted_by_type
    }
  }
}

export function normalizeNodes(nodes: GNode[] | undefined): GNode[] {
  return Array.isArray(nodes) ? nodes : []
}

export function normalizeEdges(edges: GEdge[] | undefined): GEdge[] {
  return Array.isArray(edges) ? edges : []
}
