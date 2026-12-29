import { ALL_LABELS, LABEL_ZH } from '@/registry'
import type { Label } from '@/api/types'

export interface NavItem {
  key: string
  label: string
  to: string
  icon: string
  /** 实体类型导航项对应的类型（用于彩色圆点） */
  entityType?: Label
  match?: (path: string) => boolean
}

/** 导航展示名覆盖：Issue 在导航层统一叫「故障处理」（数据层仍以注册表 label_zh 为准）。 */
const NAV_LABEL_OVERRIDE: Partial<Record<Label, string>> = {
  Issue: '故障处理'
}

function navLabel(label: Label): string {
  return NAV_LABEL_OVERRIDE[label] ?? LABEL_ZH[label]
}

/** 侧边导航（docs/11 §4.2：档案为主、图谱为辅）。 */
export const NAV_ITEMS: NavItem[] = [
  { key: 'dashboard', label: '仪表盘', to: '/', icon: 'dashboard', match: (path) => path === '/' },
  ...ALL_LABELS.map((label) => ({
    key: 'entity:' + label,
    label: navLabel(label),
    to: '/e/' + label,
    icon: 'entity',
    entityType: label,
    match: (path: string) => path === '/e/' + label || path.startsWith('/e/' + label + '/')
  })),
  {
    key: 'graph',
    label: '全局图谱',
    to: '/graph',
    icon: 'graph',
    match: (path) => path === '/graph' || path.startsWith('/graph')
  },
  {
    key: 'docs',
    label: '文档中心',
    to: '/docs',
    icon: 'docs',
    match: (path) => path === '/docs' || path.startsWith('/docs/')
  },
  {
    key: 'search',
    label: '全库搜索',
    to: '/search',
    icon: 'search',
    match: (path) => path === '/search'
  },
  {
    key: 'trash',
    label: '回收站',
    to: '/trash',
    icon: 'trash',
    match: (path) => path === '/trash'
  },
  { key: 'admin', label: '管理', to: '/admin', icon: 'admin', match: (path) => path === '/admin' }
]
