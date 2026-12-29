import { http } from './client'
import type { HealthResponse } from './types'

export { ApiError, conflictPayload, errorKind, errorMessage, encodeRef, http, request, setBearerToken, setUnauthorizedHandler } from './client'
export type { ApiErrorKind, RequestOptions } from './client'
export { authApi, healthApi } from './auth'
export { entityApi, relationApi, assetApi } from './entities'
export { graphApi, normalizeEdges, normalizeNodes } from './graph'
export type { GraphDataSource } from './graph'
export { searchApi } from './search'
export { statsApi } from './stats'
export { documentApi, sectionApi } from './documents'
export type * from './types'

export const systemApi = {
  /** GET /api/health：存活 + Neo4j 连通性（不返回图谱数据） */
  health: () => http.get<HealthResponse>('/health', { silentToast: true })
}
