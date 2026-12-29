import { http } from './client'
import type { StatsResponse } from './types'

export const statsApi = {
  /** GET /v2/stats（v3 新增）：计数、状态分布、未解决 Issue、离线 Server、最近更新、备份/体检状态。 */
  get: () => http.get<StatsResponse>('/v2/stats')
}
