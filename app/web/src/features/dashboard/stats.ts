/**
 * 仪表盘数据（GET /api/v2/stats）。
 *
 * 以 backend v3 stats.py 实际响应为准（比 api/types.ts 占位类型更完整）：
 * counts / counts_active / status_distribution / issues / servers / recent /
 * documents / sections / backup(+meta) / health(+meta) / schema / degraded。
 */
import { http } from '@/api/client'
import type { GNode } from '@/api/types'

export interface LabelStatsView {
  total: number
  unresolved: number
  resolved?: number
  by_status: Record<string, number>
}

export interface StatusFileMeta {
  path?: string
  modified_at?: string | null
  age_seconds?: number | null
}

export interface BackupStatusView {
  status?: string
  finished_at?: string
  size_bytes?: number
  snapshot?: string
  error?: string
}

export interface HealthStatusView {
  status?: string
  checked_at?: string
  failed?: string[]
  passed?: number
  total?: number
}

export interface SchemaGateView {
  expected?: string
  actual?: string
  ready?: boolean
  write_block_reason?: string
}

export interface RecentNodeView {
  id: string
  key?: string
  label: string
  name: string
  status?: string
  updated_at?: string
}

export interface DashboardStatsView {
  generated_at?: string
  degraded?: boolean
  schema?: SchemaGateView
  counts?: Record<string, number>
  counts_active?: Record<string, number>
  total?: number
  status_distribution?: Record<string, Record<string, number>>
  issues?: LabelStatsView
  servers?: LabelStatsView & { offline?: number }
  projects?: LabelStatsView
  services?: LabelStatsView
  archived?: number
  recent?: RecentNodeView[]
  documents?: { total?: number; web?: number; file?: number; legacy?: number }
  sections?: { total?: number; active?: number }
  backup?: BackupStatusView | null
  backup_meta?: StatusFileMeta | null
  health?: HealthStatusView | null
  health_meta?: StatusFileMeta | null
}

export function fetchDashboardStats(): Promise<DashboardStatsView> {
  return http.get<DashboardStatsView>('/v2/stats')
}

/** 状态文件是否过期（默认 36h；备份每日 03:00，体检每日一次）。 */
export function isStale(meta: StatusFileMeta | null | undefined, maxAgeSeconds = 36 * 3600): boolean {
  if (!meta || typeof meta.age_seconds !== 'number') return false
  return meta.age_seconds > maxAgeSeconds
}

/** 统计卡片定义（顺序 = 注册表类型顺序；「故障处理」即 Issue）。 */
export const COUNT_CARDS: Array<{ key: string; label: string; labelKey: string; to: string }> = [
  { key: 'cores', label: '奇点', labelKey: 'Core', to: '/e/Core' },
  { key: 'servers', label: '服务器', labelKey: 'Server', to: '/e/Server' },
  { key: 'services', label: '服务', labelKey: 'Service', to: '/e/Service' },
  { key: 'projects', label: '项目', labelKey: 'Project', to: '/e/Project' },
  { key: 'issues', label: '故障处理', labelKey: 'Issue', to: '/e/Issue' }
]

export function recentToNode(item: RecentNodeView): GNode {
  return {
    id: item.id,
    key: item.key,
    label: item.label as GNode['label'],
    name: item.name,
    status: item.status
  }
}
