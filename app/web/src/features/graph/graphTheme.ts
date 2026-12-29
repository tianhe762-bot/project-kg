import type { Label } from '@/api/types'

/**
 * 图谱颜色主题（docs/11 §4.3 改造 2）。
 *
 * G6 绘制在 canvas 上，不能直接使用 CSS var()，因此这里通过 getComputedStyle
 * 读取 tokens.css 的 semantic 变量并转成可绘制的十六进制颜色；主题切换时
 * 重新 read + refresh，由 GraphCanvas 调 updateNodeData/updateEdgeData + draw()（不重排布局）。
 *
 * 注意：本文件属 features/graph/，同样受「禁止硬编码色值」约束，
 * 缺省回退只用命名颜色（gray/transparent 等），不写字面色值。
 */

export interface RelPalette {
  stroke: string
  lineWidth: number
  lineDash?: number[]
  opacity: number
}

export interface GraphTheme {
  type: Record<Label, string>
  rel: Record<string, string>
  relLabel: Record<string, string>
  text: string
  text2: string
  text3: string
  surface: string
  surface2: string
  surfaceRaised: string
  bg: string
  accent: string
  accentDeep: string
  border: string
  borderStrong: string
  danger: string
  success: string
  warning: string
  nodeStroke: string
  nodeStrokeArchived: string
  label: string
  labelBg: string
  labelBgStrong: string
  badge: string
  badgeBg: string
  comboLabel: string
  comboLabelBg: string
  comboFill: string
  comboStroke: string
  edgeLabelBg: string
}

/** 大写十六进制归一；支持 rgb(r,g,b) / rgba(...) / #rgb / #rrggbb / #rrggbbaa。无法解析时回退。 */
export function toHex(input: string, fallback = 'gray'): string {
  const raw = (input || '').trim()
  if (!raw) return fallback
  if (raw.startsWith('#')) {
    const hex = raw.slice(1)
    if (hex.length === 3) {
      return ('#' + hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2]).toLowerCase()
    }
    if (hex.length === 4) {
      return (
        '#' + hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2] + hex[3] + hex[3]
      ).toLowerCase()
    }
    if (hex.length === 6) return '#' + hex.toLowerCase()
    if (hex.length === 8) return '#' + hex.toLowerCase()
    return fallback
  }
  const match = raw.match(/^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)$/i)
  if (match) {
    const channel = (value: string) => Math.max(0, Math.min(255, Math.round(Number(value)))).toString(16).padStart(2, '0')
    const alpha = match[4] === undefined ? 1 : Math.max(0, Math.min(1, Number(match[4])))
    const base = '#' + channel(match[1]) + channel(match[2]) + channel(match[3])
    if (alpha >= 1) return base
    return base + Math.round(alpha * 255).toString(16).padStart(2, '0')
  }
  return fallback
}

/** 给十六进制颜色加透明度，返回 #rrggbbaa。 */
export function withAlpha(hex: string, alpha: number): string {
  const base = toHex(hex, 'gray')
  if (!base.startsWith('#') || base.length !== 7) return base
  return base + Math.round(Math.max(0, Math.min(1, alpha)) * 255).toString(16).padStart(2, '0')
}

function readVar(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return value || fallback
}

/** 读取当前主题（浅/暗）下的图谱色板。 */
export function readGraphTheme(): GraphTheme {
  const surface = toHex(readVar('--surface', 'white'), 'white')
  return {
    type: {
      Core: toHex(readVar('--type-core', 'slateblue'), 'slateblue'),
      Server: toHex(readVar('--type-server', 'gray'), 'gray'),
      Service: toHex(readVar('--type-service', 'gray'), 'gray'),
      Project: toHex(readVar('--type-project', 'gray'), 'gray'),
      Issue: toHex(readVar('--type-issue', 'gray'), 'gray')
    },
    rel: {
      ORBITS: toHex(readVar('--rel-orbits', 'gray'), 'gray'),
      DEPENDS_ON: toHex(readVar('--rel-depends-on', 'gray'), 'gray'),
      AFFECTS: toHex(readVar('--rel-affects', 'gray'), 'gray'),
      fallback: toHex(readVar('--rel-fallback', 'gray'), 'gray')
    },
    relLabel: {
      ORBITS: toHex(readVar('--rel-label-orbits', 'gray'), 'gray'),
      DEPENDS_ON: toHex(readVar('--rel-label-depends-on', 'gray'), 'gray'),
      AFFECTS: toHex(readVar('--rel-label-affects', 'gray'), 'gray'),
      fallback: toHex(readVar('--rel-label-fallback', 'gray'), 'gray')
    },
    text: toHex(readVar('--text', 'black'), 'black'),
    text2: toHex(readVar('--text-2', 'gray'), 'gray'),
    text3: toHex(readVar('--text-3', 'gray'), 'gray'),
    surface,
    surface2: toHex(readVar('--surface-2', 'gray'), 'gray'),
    surfaceRaised: toHex(readVar('--surface-raised', 'white'), 'white'),
    bg: toHex(readVar('--bg', 'white'), 'white'),
    accent: toHex(readVar('--accent', 'orange'), 'orange'),
    accentDeep: toHex(readVar('--accent-deep', 'orange'), 'orange'),
    border: toHex(readVar('--border', 'gray'), 'gray'),
    borderStrong: toHex(readVar('--border-strong', 'gray'), 'gray'),
    danger: toHex(readVar('--danger', 'firebrick'), 'firebrick'),
    success: toHex(readVar('--success', 'seagreen'), 'seagreen'),
    warning: toHex(readVar('--warning', 'orange'), 'orange'),
    nodeStroke: toHex(readVar('--graph-node-stroke', 'black'), 'black'),
    nodeStrokeArchived: toHex(readVar('--graph-node-stroke-archived', 'gray'), 'gray'),
    label: toHex(readVar('--text', 'black'), 'black'),
    labelBg: withAlpha(surface, 0.82),
    labelBgStrong: withAlpha(surface, 0.94),
    badge: toHex(readVar('--text-3', 'gray'), 'gray'),
    badgeBg: withAlpha(surface, 0.9),
    comboLabel: toHex(readVar('--graph-combo-label', 'gray'), 'gray'),
    comboLabelBg: withAlpha(surface, 0.92),
    comboFill: withAlpha(toHex(readVar('--surface-2', 'gray'), 'gray'), 0.24),
    comboStroke: toHex(readVar('--graph-combo-stroke', 'gray'), 'gray'),
    edgeLabelBg: withAlpha(surface, 0.86)
  }
}

/** 可变的当前色板：组件初始化与主题切换时 refresh。 */
export const graphTheme: GraphTheme = readGraphTheme()

export function refreshGraphTheme(): GraphTheme {
  Object.assign(graphTheme, readGraphTheme())
  return graphTheme
}

/** 关系连线的线型（Schema 4.0：1条主干 ORBITS 实线 + 2条横向 DEPENDS_ON/AFFECTS 虚线）。 */
export function edgePalette(type: string): RelPalette {
  switch (type) {
    case 'ORBITS':
      return { stroke: graphTheme.rel.ORBITS, lineWidth: 1.45, opacity: 0.56 }
    case 'DEPENDS_ON':
      return { stroke: graphTheme.rel.DEPENDS_ON, lineWidth: 1.25, lineDash: [5, 4], opacity: 0.42 }
    case 'AFFECTS':
      return { stroke: graphTheme.rel.AFFECTS, lineWidth: 1.2, lineDash: [3, 4], opacity: 0.44 }
    default:
      return { stroke: graphTheme.rel.fallback, lineWidth: 1.2, opacity: 0.48 }
  }
}

/** 边浮标签颜色（低对比暖灰 / 语义色柔化版）。 */
export function edgeLabelColor(type: string, _derived = false): string {
  if (type === 'ORBITS') return graphTheme.relLabel.ORBITS
  if (type === 'AFFECTS') return graphTheme.relLabel.AFFECTS
  if (type === 'DEPENDS_ON') return graphTheme.relLabel.DEPENDS_ON
  return graphTheme.relLabel.fallback
}
