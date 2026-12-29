/** 属性值 / 时间的展示格式化工具（v3）。 */

export type FormattedValue =
  | { kind: 'empty' }
  | { kind: 'text'; text: string }
  | { kind: 'chips'; items: string[] }
  | { kind: 'code'; text: string }
  | { kind: 'link'; href: string; text: string }

export function formatPropValue(value: unknown): FormattedValue {
  if (value === null || value === undefined) return { kind: 'empty' }
  if (typeof value === 'boolean') return { kind: 'text', text: value ? '是' : '否' }
  if (typeof value === 'number') return { kind: 'text', text: String(value) }
  if (typeof value === 'string') {
    const text = value.trim()
    if (!text) return { kind: 'empty' }
    if (/^https?:\/\//i.test(text)) return { kind: 'link', href: text, text }
    if (/^\/uploads\//.test(text)) return { kind: 'link', href: text, text }
    return { kind: 'text', text }
  }
  if (Array.isArray(value)) {
    const items = value.map((item) => {
      if (typeof item === 'string') return item
      if (item === null || item === undefined) return ''
      return JSON.stringify(item)
    })
    const cleaned = items.filter((item) => item !== '')
    return cleaned.length > 0 ? { kind: 'chips', items: cleaned } : { kind: 'empty' }
  }
  const text = JSON.stringify(value)
  if (!text || text === '{}') return { kind: 'empty' }
  return { kind: 'code', text }
}

export function formatDateTime(input?: string): string {
  if (!input) return ''
  const date = new Date(input)
  if (Number.isNaN(date.getTime())) return input
  const pad = (value: number) => String(value).padStart(2, '0')
  return (
    date.getFullYear() +
    '-' +
    pad(date.getMonth() + 1) +
    '-' +
    pad(date.getDate()) +
    ' ' +
    pad(date.getHours()) +
    ':' +
    pad(date.getMinutes())
  )
}

/** 相对时间（用于「最近更新」列表）。 */
export function formatRelativeTime(input?: string, now: number = Date.now()): string {
  if (!input) return ''
  const time = new Date(input).getTime()
  if (Number.isNaN(time)) return input
  const diff = Math.max(0, now - time)
  const minute = 60_000
  const hour = 60 * minute
  const day = 24 * hour
  if (diff < minute) return '刚刚'
  if (diff < hour) return Math.floor(diff / minute) + ' 分钟前'
  if (diff < day) return Math.floor(diff / hour) + ' 小时前'
  if (diff < 30 * day) return Math.floor(diff / day) + ' 天前'
  return formatDateTime(input).slice(0, 10)
}

/** 常见属性键的中文名；未知键原样显示。 */
export const PROP_KEY_LABELS: Record<string, string> = {
  name: '名称',
  status: '状态',
  rank: '星级',
  summary: '摘要',
  notes: '备注',
  aliases: '别名',
  ip: 'IP 地址',
  port: '端口',
  project_kind: '项目类型',
  server_name: '所属服务器',
  pin_x: '固定 X 坐标',
  pin_y: '固定 Y 坐标',
  created_at: '创建时间',
  updated_at: '更新时间',
  created_by: '创建者',
  updated_by: '更新者'
}

export function propLabel(key: string): string {
  return PROP_KEY_LABELS[key] || key
}

/** 属性展示顺序：常用字段优先，其后保持后端顺序。 */
const PROP_ORDER = [
  'name',
  'status',
  'summary',
  'notes',
  'aliases',
  'rank',
  'ip',
  'port',
  'project_kind',
  'server_name',
  'pin_x',
  'pin_y',
  'created_at',
  'updated_at'
]

export function sortPropKeys(keys: string[]): string[] {
  const rank = (key: string) => {
    const index = PROP_ORDER.indexOf(key)
    return index === -1 ? PROP_ORDER.length : index
  }
  return [...keys].sort((a, b) => {
    const diff = rank(a) - rank(b)
    return diff !== 0 ? diff : a.localeCompare(b)
  })
}

/** 状态分组（与后端注册表 status.groups 对齐）。 */
export type StatusTone = 'active' | 'success' | 'warning' | 'danger' | 'muted'

export function statusTone(status?: string): StatusTone {
  const value = String(status || '').toLowerCase()
  if (!value) return 'muted'
  if (['online', 'running', 'active', 'fixed', 'workaround'].includes(value)) return 'active'
  if (['limited', 'paused', 'planned', 'open', 'unfixed'].includes(value)) return 'warning'
  if (['offline', 'stopped', 'invalid', 'wontfix', 'by_design'].includes(value)) return 'danger'
  if (['archived', 'external', 'unknown'].includes(value)) return 'muted'
  return 'active'
}
