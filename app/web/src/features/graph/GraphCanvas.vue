<script setup lang="ts">
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { Graph, isCollapsed } from '@antv/g6'
import { useRouter } from 'vue-router'

import CopyButton from '@/components/CopyButton.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import { entityApi } from '@/api/entities'
import { LABEL_ZH, NAV_LABELS, REL_LABELS, rankLabel } from '@/registry'
import type { GEdge, GNode, Label } from '@/api/types'
import { usePrefsStore } from '@/stores/prefs'
import { copyText } from '@/utils/clipboard'
import { toast } from '@/utils/toast'

import ContextMenu from './ContextMenu.vue'
import type { MenuItem } from './ContextMenu.vue'
import { edgeLabelColor, edgePalette, graphTheme, refreshGraphTheme, withAlpha } from './graphTheme'
import {
  LABEL_FONT_SIZE,
  type LayoutPoint,
  type OrbitRing,
  buildFocusGalaxyTree,
  buildOrbitGalaxyTree,
  degreeOf,
  isPinnedNode,
  labelHalfSize,
  layoutGalaxyTree,
  nodeRadius,
  nodeRank,
  pickFallbackRoot,
  stableNameKey
} from './galaxyLayout'
import { useGraphState } from './state'
import type { ExpandDepth, OverviewFilter, OverviewMaxRank } from './state'

/**
 * AntV G6 v5 专业图谱画布（v3 复用）。
 *
 * docs/11 §4.3：冻结布局算法、手势缩放、标签分级 LOD，
 * 仅做三处改造：状态实例隔离（provide/inject）、CSS 变量取色（graphTheme）、
 * 交互改 vue-router（embedded 单击跳档案页；full 单击预览卡、右键编辑跳 ?edit=1）。
 */
const props = withDefaults(
  defineProps<{
    /** full=全局图谱页（预览卡/完整工具栏）；embedded=档案页局部图（单击跳档案页） */
    mode?: 'full' | 'embedded'
    /** 聚焦节点 id（embedded 必传；full 可选，缺省加载总览） */
    focus?: string
    /** 展开深度 */
    depth?: ExpandDepth
    /** 页面级过滤类型列表（空数组=全部） */
    labels?: Label[]
    /** 是否允许滚轮缩放；embedded 默认 false（需 Ctrl/⌘ 才缩放，避免抢页面滚动） */
    wheelZoom?: boolean
    /** 画布高度（CSS 长度） */
    height?: string
    /** 是否显示工具栏（embedded 可关） */
    showToolbar?: boolean
  }>(),
  { mode: 'full', focus: '', depth: 1, labels: () => [], wheelZoom: undefined, height: '100%', showToolbar: true }
)

const emit = defineEmits<{
  (event: 'node-open', id: string): void
  (event: 'loaded', count: number): void
  (event: 'focus-change', payload: { focus: string; depth?: ExpandDepth }): void
}>()

const router = useRouter()
const prefs = usePrefsStore()
const state = useGraphState()

/** 主题色板在组件挂载前再同步一次（main.ts 已先 applyTheme） */
refreshGraphTheme()

type LayoutMode = 'force' | 'combo'

/**
 * /api/v2/overview 聚合边扩展字段（后端与 api/state.ts 由 Lead 维护）。
 * 用局部结构类型兜底：即使 api 类型暂未同步，画布也能编译并以「无聚合边」鲁棒降级。
 */
type EdgeExtra = { derived?: boolean; count?: number; label?: string; planned?: boolean }
type EdgeLike = GEdge & EdgeExtra

const RELATION_LABELS: Record<string, string> = { ...REL_LABELS }

/** 边标签文字：100% 真实关系中文名（Schema 4.0 已零假推导边）。 */
function edgeLabelText(edge: { type: string; derived?: boolean; count?: number; label?: string; planned?: boolean }): string {
  const base = edge.label || RELATION_LABELS[edge.type] || edge.type
  if (edge.derived && edge.count) return base + ' ×' + edge.count
  if (edge.planned) return base + '（规划）'
  return base
}

/**
 * 五级天体基础半径（0..4）：
 * - 0级奇点（Core 根节点）：体积小巧（7.5px），但用独特紫金双环 halo 凸显中心锚点，绝不黑球霸屏
 * - 1级恒星（Star）：全场最大（21px）
 * - 2级行星（Planet）：次大（14px）
 * - 3级卫星（Moon）：中号（8.8px）
 * - 4级陨石（Meteor）：极小（3.8px，靠 lineAppendWidth 保持可点）
 */
const canvasRef = ref<HTMLElement | null>(null)
const orbitCanvasRef = ref<HTMLCanvasElement | null>(null)
const g6Stage = ref<HTMLElement | null>(null)
const graphRef = shallowRef<any>(null)
const layoutMode = ref<LayoutMode>('force')
const canvasReady = ref(false)
const renderError = ref('')
const hoverFocusId = ref('')
const hoverEdgeId = ref('')
const hoverTip = ref<{ x: number; y: number; name: string } | null>(null)
const selectedEdge = ref<EdgeRef | null>(null)
/** 画布计数：任何模式都按「实际可见」的节点/边统计（与类型筛选、时空滤镜一致）。 */
const nodeCountText = computed(() => {
  const nodes = visibleGraphNodes()
  const edges = visibleGraphEdges(nodes)
  return nodes.length + ' 节点 · ' + edges.length + ' 关系'
})

/** 被节点上限/深度探针剪掉的邻居（按类型），后端 omitted_by_type。 */
const omittedSummary = computed(() => {
  const entries = Object.entries(state.omittedByType || {})
    .filter(([, count]) => Number(count) > 0)
    .sort((a, b) => Number(b[1]) - Number(a[1]))
  if (entries.length === 0) return ''
  return entries
    .map(([label, count]) => (LABEL_ZH[label as Label] || label) + ' ' + count)
    .join('、')
})

/** G6 v5 的 Point 是 [x,y] 元组，统一转换，避免相机 API 报错。 */
function toPoint(value: any): [number, number] {
  if (!value) return [0, 0]
  if (typeof value === 'object' && typeof value.length === 'number') {
    return [Number(value[0]) || 0, Number(value[1]) || 0]
  }
  return [Number(value.x) || 0, Number(value.y) || 0]
}

let syncTimer: number | null = null
/** 同步代次：resize 触发多次 scheduleSync 时，旧一轮的异步 fit 不得覆盖新一轮相机。 */
let syncGeneration = 0
let firstRender = true
let anchorSnapshot: { id: string; x: number; y: number } | null = null
let elementStateReady = false
/** G6 画布当前渲染尺寸（用于 resize 前捕获视口中心对应的图坐标）。 */
let viewportWidth = 0
let viewportHeight = 0
/** <KeepAlive> 失活标记：隐藏期间拦截 ResizeObserver，防止 0x0 破坏相机与视口。 */
let deactivated = false
let pendingThemeRefresh = false
/** 记录已应用到画布的 focus/depth，避免画布内聚焦回流 props 触发二次重绘。 */
let lastAppliedFocus = props.focus || ''
let lastAppliedDepth: ExpandDepth = props.depth

interface EdgeRef {
  id: string
  type: string
  source: string
  target: string
  derived?: boolean
  count?: number
  label?: string
}

const contextMenu = reactive<{ show: boolean; x: number; y: number; items: MenuItem[] }>({
  show: false,
  x: 0,
  y: 0,
  items: []
})
const menuContext = ref<{ type: 'pane' | 'node' | 'edge'; id?: string; edge?: EdgeRef | null }>({ type: 'pane' })

/* ---------------- 样式映射 ---------------- */

function nodeStyle(node: GNode, edges: GEdge[]): Record<string, unknown> {
  const radius = nodeRadius(node, edges)
  const rank = nodeRank(node)
  const isCore = rank === 0 || node.label === 'Core'
  const isStar = rank === 1
  const isPlanet = rank === 2
  const isMeteor = rank === 4
  const pinned = isPinnedNode(node)
  // 状态区分（绝不刷淡文字）：
  //  - 离线故障：现役/全量都要陶土红虚线警示环（真宕机不能藏）
  //  - 已归档：仅在「全量」里用虚线外圈 + 徽标做区分；纯「已归档」视图里保持正常清晰度
  const archived = isArchivedNode(node)
  const offline = isOfflineNode(node)
  const markArchived = archived && state.overviewFilter === 'all'
  const showStatusMark = offline || markArchived

  // 双态故障角标 + 折叠子天体计数：
  // 1) 未终结故障（open / unfixed / workaround，即 issue_open > 0）：醒目红橙角标 `⚠ N`
  // 2) 全已解决（issue_open === 0）：画布绝不挂警示色角标，仅在预览卡低调显示历史故障数
  // 3) 总览折叠卫星时（maxRank < 3 且 child_count > 0）：在左上角给一个低对比度的子天体数提示
  const badges: Array<Record<string, unknown>> = []
  const openIssues = typeof node.issue_open === 'number' ? node.issue_open : 0
  if (openIssues > 0 && node.label !== 'Issue') {
    badges.push({
      text: '⚠' + openIssues,
      placement: 'right-top',
      fontSize: 9,
      fill: graphTheme.surfaceRaised,
      backgroundFill: graphTheme.danger,
      backgroundRadius: 6,
      padding: [1, 4]
    })
  } else if (markArchived) {
    badges.push({
      text: '归档',
      placement: 'right-top',
      fontSize: 9,
      fill: graphTheme.badge,
      backgroundFill: graphTheme.badgeBg,
      backgroundRadius: 3,
      padding: [0, 3]
    })
  }
  const hiddenChildren =
    state.mode === 'overview' &&
    state.maxRank < 3 &&
    rank === 2 &&
    typeof node.child_count === 'number' &&
    node.child_count > 0
  if (hiddenChildren) {
    badges.push({
      text: String(node.child_count),
      placement: 'left-top',
      fontSize: 8.5,
      fill: graphTheme.text2,
      backgroundFill: graphTheme.badgeBg,
      backgroundRadius: 6,
      padding: [0, 3.5]
    })
  }

  return {
    size: Math.round(radius * 2),
    fill: graphTheme.type[node.label],
    stroke: offline
      ? graphTheme.danger
      : isCore
        ? graphTheme.accentDeep
        : pinned
          ? graphTheme.accentDeep
          : markArchived
            ? graphTheme.nodeStrokeArchived
            : isMeteor
              ? 'transparent'
              : graphTheme.nodeStroke,
    lineWidth: isCore ? 2.4 : showStatusMark ? 1.6 : isStar ? 2.1 : isPlanet ? 1.7 : isMeteor ? 0 : 1.25,
    lineDash: showStatusMark ? [4, 3] : undefined,
    lineAppendWidth: isMeteor ? 10 : 8,
    cursor: 'pointer',
    // 0级奇点与1级恒星层级略高，节点永远压在连线/边标签之上
    zIndex: isCore ? 14 : isStar ? 12 : isMeteor ? 8 : 10,
    opacity: isMeteor ? 0.8 : 1,
    label: true,
    labelText: isCore ? '✦ ' + node.name : node.name,
    labelPlacement: 'bottom',
    labelOffsetY: isCore ? 9 : isStar ? 10 : isMeteor ? 5 : 7,
    labelFill: graphTheme.label,
    labelOpacity: isMeteor ? 0.85 : 1,
    // 11px / 500，深墨但秀气；陨石单独 9.5px 更短更轻
    labelFontSize: isMeteor ? 9.5 : 11,
    labelFontWeight: 500,
    labelFontFamily:
      '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
    labelMaxWidth: isMeteor ? 88 : 146,
    labelWordWrap: true,
    labelMaxLines: 1,
    labelTextOverflow: '...',
    labelBackground: true,
    labelBackgroundFill: isCore ? graphTheme.labelBgStrong : graphTheme.labelBg,
    labelBackgroundRadius: 3,
    labelPadding: [0, 3],
    labelZIndex: 2,
    // 0级奇点常驻独特柔和光晕环：体积小但一眼识别宇宙原点
    halo: isCore,
    haloStroke: isCore ? graphTheme.type.Core : undefined,
    haloLineWidth: isCore ? 7 : undefined,
    haloStrokeOpacity: isCore ? 0.28 : undefined,
    badge: badges.length > 0,
    badges: badges.length > 0 ? badges : undefined
  }
}

function baseEdgeStyle(edge: EdgeLike, curveOffset = 0, isMeteorEdge = false): Record<string, unknown> {
  const palette = edgePalette(edge.type)
  const isOrbits = edge.type === 'ORBITS'
  const isCrossOverview = !isOrbits && state.mode === 'overview'
  return {
    type: 'cubic',
    stroke: palette.stroke,
    lineWidth: isMeteorEdge ? 0.95 : palette.lineWidth,
    // 主干 ORBITS 用实线，横向 DEPENDS_ON / AFFECTS 用低调虚线
    lineDash: Boolean((edge as EdgeLike).planned) ? [2, 3] : palette.lineDash || undefined,
    // 陨石保留清晰可见的细实线；横向虚线压淡但不彻底消失
    opacity: isMeteorEdge ? 0.42 : isCrossOverview ? 0.14 : palette.opacity,
    // 横向依赖边若无平行边冲突，给轻微弧度区分主干轨道边
    curveOffset: curveOffset !== 0 ? curveOffset : isOrbits ? 0 : 18,
    curvePosition: 0.5,
    endArrow: false,
    label: false,
    labelText: '',
    cursor: 'pointer',
    lineAppendWidth: isMeteorEdge ? 6 : 12
  }
}

/** 从 G6 元素数据取边语义（buildGraphData 已把 derived/count/label 放进 data）。 */
function edgeMetaOf(datum: any): {
  id: string
  type: string
  source: string
  target: string
  derived: boolean
  count?: number
  label?: string
  planned?: boolean
} {
  const data = datum?.data || {}
  const count = typeof data.count === 'number' ? data.count : undefined
  return {
    id: String(datum?.id || ''),
    type: String(data.type || ''),
    source: String(data.source || ''),
    target: String(data.target || ''),
    derived: Boolean(data.derived),
    count,
    label: typeof data.label === 'string' ? data.label : undefined,
    planned: Boolean(data.planned)
  }
}

/** #1 聚焦高亮：只加粗/加深线 + 箭头，绝不带文字标签（避免发散边标签压字）。 */
function highlightEdgeStyle(datum: any): Record<string, unknown> {
  const meta = edgeMetaOf(datum)
  const curveOffset = Number(datum?.style?.curveOffset ?? datum?.curveOffset ?? 0)
  const palette = edgePalette(meta.type)
  return {
    ...baseEdgeStyle(meta, curveOffset),
    stroke: palette.stroke,
    lineWidth: palette.lineWidth + 0.9,
    opacity: 0.95,
    label: false,
    labelText: '',
    endArrow: true,
    endArrowSize: 7,
    endArrowFill: palette.stroke,
    endArrowStroke: palette.stroke
  }
}

/** #1 单条边浮现文字：9.5px / 400 低对比暖灰，纸底胶囊更轻（仅 hover / 选中某一条边时使用）。 */
function labeledEdgeStyle(datum: any): Record<string, unknown> {
  const meta = edgeMetaOf(datum)
  return {
    ...highlightEdgeStyle(datum),
    label: true,
    labelText: edgeLabelText(meta),
    labelFill: edgeLabelColor(meta.type, meta.derived),
    labelFontSize: 9.5,
    labelFontWeight: 400,
    labelBackground: true,
    labelBackgroundFill: graphTheme.edgeLabelBg,
    labelBackgroundRadius: 4,
    labelPadding: [1, 4],
    labelOffsetY: 0
  }
}

/* ---------------- 数据构建 ---------------- */

function visibleGraphNodes(): GNode[] {
  const pageFilter = props.labels && props.labels.length > 0 ? props.labels : null
  const byLabel = state.nodes.filter((node) => {
    if (node.label === 'Core') return true
    if (pageFilter && !pageFilter.includes(node.label)) return false
    return state.visibleLabels.includes(node.label)
  })
  // 时空滤镜只作用于总览；聚焦/展开视图必须能看到归档节点，否则点进去就"消失"
  if (state.mode !== 'overview') return byLabel
  return byLabel.filter((node) => state.isNodeVisibleInOverview(node.status, node.label))
}

function visibleGraphEdges(nodes: GNode[]): GEdge[] {
  const ids = new Set(nodes.map((node) => node.id))
  return state.edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target))
}

/** 平行/双向边：按无向对分组，分配相反方向弧线，避免完全重合。 */
function edgeCurvature(edges: GEdge[]): Map<string, number> {
  const pairMap = new Map<string, GEdge[]>()
  for (const edge of edges) {
    const key = [edge.source, edge.target].sort().join('::')
    if (!pairMap.has(key)) pairMap.set(key, [])
    pairMap.get(key)!.push(edge)
  }
  const offsets = new Map<string, number>()
  for (const [, pair] of pairMap) {
    if (pair.length === 1) {
      offsets.set(pair[0].id, 0)
      continue
    }
    pair.forEach((edge, index) => {
      const base = (index - (pair.length - 1) / 2) * 34
      const reverse = pair[0].source !== edge.source
      offsets.set(edge.id, reverse ? -base : base)
    })
  }
  return offsets
}

interface ComboPlan {
  combos: any[]
  assignments: Map<string, string>
}

/** 已归档：主动退役/到期停用（不再参与现役视图）。 */
function isArchivedNode(node: GNode): boolean {
  return String(node.status || '').toLowerCase() === 'archived'
}

/** 离线故障：仍属现役体系但当前失联，必须在现役视图里保留并高亮警示。 */
function isOfflineNode(node: GNode): boolean {
  return String(node.status || '').toLowerCase() === 'offline'
}

let activeComboAssignments = new Map<string, string>()

function comboBoxStyle(label: string): Record<string, unknown> {
  return {
    labelText: label,
    labelFill: graphTheme.comboLabel,
    labelFontSize: 11,
    labelFontWeight: 700,
    labelMaxWidth: 190,
    labelWordWrap: false,
    labelTextOverflow: '...',
    labelPlacement: 'top',
    labelBackground: true,
    labelBackgroundFill: graphTheme.comboLabelBg,
    labelBackgroundRadius: 4,
    labelPadding: [2, 5],
    fill: graphTheme.comboFill,
    stroke: graphTheme.comboStroke,
    lineWidth: 1.2,
    lineDash: [6, 4],
    radius: 12,
    padding: 34
  }
}

/**
 * Combo 分组计划（仅聚焦模式下用户手动切到 Combo 视图时启用；总览星图 100% 真实天体零分组框）：
 * 按 1级恒星（或聚焦树的一级 ORBITS 锚点）把其直属下辖节点收进同一个虚线框。
 */
function buildComboPlan(nodes: GNode[], edges: GEdge[]): ComboPlan {
  if (state.mode !== 'graph') {
    return { combos: [], assignments: new Map() }
  }
  const nodeMap = new Map(nodes.map((node) => [node.id, node]))
  const assignments = new Map<string, string>()
  const combos: any[] = []

  // 按 rank=1 恒星 → rank=2 行星顺序为有 ≥2 个直属 ORBITS 子节点的父节点建框
  const anchors = [...nodes]
    .filter((node) => node.label !== 'Core' && nodeRank(node) <= 2)
    .sort((a, b) => nodeRank(a) - nodeRank(b) || stableNameKey(a).localeCompare(stableNameKey(b)))

  for (const anchor of anchors) {
    if (assignments.has(anchor.id)) continue
    const children: string[] = []
    for (const edge of edges) {
      if (edge.type !== 'ORBITS') continue
      // ORBITS 方向：child -[:ORBITS]-> parent
      if (edge.target === anchor.id && nodeMap.has(edge.source) && !assignments.has(edge.source)) {
        children.push(edge.source)
      }
    }
    if (children.length < 2) continue
    const comboId = 'combo:orbit:' + anchor.id
    combos.push({ id: comboId, type: 'rect', style: comboBoxStyle(LABEL_ZH[anchor.label] + ' · ' + anchor.name) })
    for (const member of [anchor.id, ...new Set(children)]) assignments.set(member, comboId)
  }
  return { combos, assignments }
}

const COMBO_X_GAP = 168
const COMBO_Y_GAP = 94
const COMBO_PAD = 58
const COMBO_GAP = 100

/** 无 G6 内置 combo 布局依赖：按分组手工排成互不重叠的矩形区域，节点 x/y 直接写入数据。 */
function layoutComboGroups(
  nodes: GNode[],
  plan: ComboPlan,
  gap: number = COMBO_GAP
): Map<string, { x: number; y: number }> {
  const nodeMap = new Map(nodes.map((node) => [node.id, node]))
  const members = new Map<string, GNode[]>()
  for (const combo of plan.combos) members.set(combo.id, [])
  for (const [id, comboId] of plan.assignments) {
    const node = nodeMap.get(id)
    if (node && members.has(comboId)) members.get(comboId)!.push(node)
  }
  const groups: Array<{ comboId: string; members: GNode[] }> = []
  for (const combo of plan.combos) {
    const list = (members.get(combo.id) || []).sort((a, b) => nodeRank(a) - nodeRank(b) || a.name.localeCompare(b.name))
    if (list.length > 0) groups.push({ comboId: combo.id, members: list })
  }
  const free = nodes.filter((node) => !plan.assignments.has(node.id))
  if (free.length > 0) groups.push({ comboId: '', members: free.sort((a, b) => a.name.localeCompare(b.name)) })
  if (groups.length === 0) return new Map()

  const boxes = groups.map((group) => {
    const cols = Math.max(1, Math.min(8, Math.ceil(Math.sqrt(group.members.length))))
    const rows = Math.ceil(group.members.length / cols)
    return {
      group,
      cols,
      rows,
      width: COMBO_PAD * 2 + Math.max(0, cols - 1) * COMBO_X_GAP + 150,
      height: COMBO_PAD * 2 + Math.max(0, rows - 1) * COMBO_Y_GAP + 58
    }
  })
  const outerCols = boxes.length <= 2 ? Math.max(1, boxes.length) : 2
  const rows: Array<typeof boxes> = []
  for (let i = 0; i < boxes.length; i += outerCols) rows.push(boxes.slice(i, i + outerCols))
  const rowHeights = rows.map((row) => Math.max(...row.map((box) => box.height)))
  const rowWidths = rows.map((row) => row.reduce((sum, box) => sum + box.width, 0) + gap * Math.max(0, row.length - 1))
  const totalHeight = rowHeights.reduce((sum, h) => sum + h, 0) + COMBO_GAP * Math.max(0, rows.length - 1)
  const { width, height } = canvasSize()
  let top = Math.max(40, (height - totalHeight) / 2)
  const positions = new Map<string, { x: number; y: number }>()
  rows.forEach((row, rowIndex) => {
    let left = Math.max(30, (width - rowWidths[rowIndex]) / 2)
    for (const box of row) {
      box.group.members.forEach((node, index) => {
        const col = index % box.cols
        const line = Math.floor(index / box.cols)
        positions.set(node.id, {
          x: left + COMBO_PAD + col * COMBO_X_GAP,
          y: top + COMBO_PAD + line * COMBO_Y_GAP
        })
      })
      left += box.width + gap
    }
    top += rowHeights[rowIndex] + gap
  })
  return positions
}

function buildGraphData(): any {
  const nodes = visibleGraphNodes()
  const edges = visibleGraphEdges(nodes) as EdgeLike[]
  const offsets = edgeCurvature(edges)
  // 总览 100% 真实天体轨道布局（零虚拟 Combo 框）；聚焦模式下仅在用户显式选 Combo 时画分组框
  const comboPlan =
    layoutMode.value === 'combo' && state.mode === 'graph'
      ? buildComboPlan(nodes, edges)
      : { combos: [] as any[], assignments: new Map<string, string>() }
  activeComboAssignments = comboPlan.assignments

  let manualPositions: Map<string, { x: number; y: number }>
  if (state.mode === 'overview') {
    manualPositions = buildCelestialOverviewPositions(nodes, edges)
  } else if (layoutMode.value === 'combo' && comboPlan.combos.length > 0) {
    manualPositions = layoutComboGroups(nodes, comboPlan, COMBO_GAP)
    // Combo 分组模式下不画天体轨道圈，避免旧轨道与分组框叠加
    activeOrbitRings = []
  } else {
    manualPositions = buildSectorPositions(nodes, edges)
  }
  const dataNodes = nodes.map((node) => {
    const position = manualPositions.get(node.id)
    const style: Record<string, unknown> = nodeStyle(node, edges)
    if (position) {
      style.x = position.x
      style.y = position.y
    }
    return {
      id: node.id,
      type: 'circle',
      style,
      data: {
        id: node.id,
        label: node.label,
        name: node.name,
        rank: nodeRank(node),
        sub: node.sub || '',
        degree: degreeOf(node.id, edges)
      }
    }
  })
  const rankMap = new Map(nodes.map((node) => [node.id, nodeRank(node)]))
  const dataEdges = edges.map((edge) => {
    const isMeteorEdge = edge.type === 'ORBITS' && (rankMap.get(edge.source) === 4 || rankMap.get(edge.target) === 4)
    return {
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: 'cubic',
      style: baseEdgeStyle(edge, offsets.get(edge.id) || 0, isMeteorEdge),
      data: {
        type: edge.type,
        source: edge.source,
        target: edge.target,
        derived: Boolean(edge.derived),
        count: edge.count,
        label: edge.label,
        planned: Boolean(edge.planned),
        isMeteorEdge
      }
    }
  })
  return { nodes: dataNodes, edges: dataEdges, combos: comboPlan.combos }
}

function attachCombos(data: any): void {
  if (!data || !Array.isArray(data.combos) || data.combos.length === 0) return
  const comboIds = new Set(data.combos.map((combo: any) => combo.id))
  for (const node of data.nodes) {
    // G6 只允许节点挂在已存在的 combo 下（仅 Combo 布局使用）
    const comboId = activeComboAssignments.get(String(node.id))
    if (comboId && comboIds.has(comboId)) node.combo = comboId
  }
}

/* ---------------- 布局 / 行为 ---------------- */

function canvasSize(): { width: number; height: number } {
  const element = canvasRef.value
  return {
    width: element ? Math.max(320, element.clientWidth) : 960,
    height: element ? Math.max(320, element.clientHeight) : 640
  }
}

/** 总览可用区域：避开顶部工具栏、底部提示与右侧抽屉把手。 */
function overviewSafePadding(): [number, number, number, number] {
  const { width } = canvasSize()
  const toolbar = canvasRef.value?.querySelector('.canvas-toolbar') as HTMLElement | null
  const toolbarHeight = toolbar && toolbar.offsetHeight > 0 ? toolbar.offsetHeight : 54
  const compact = width < 760
  const top = Math.min(220, Math.max(96, toolbarHeight + 30))
  const right = compact ? 12 : 40
  const bottom = compact ? 54 : 74
  const left = compact ? 10 : 26
  return [top, right, bottom, left]
}

/** 聚焦图安全区：顶部按工具栏实际高度让位（手机工具栏会折成多行，固定 76px 会被盖住）。 */
function focusSafePadding(): [number, number, number, number] {
  const { width } = canvasSize()
  const toolbar = canvasRef.value?.querySelector('.canvas-toolbar') as HTMLElement | null
  const toolbarHeight = toolbar && toolbar.offsetHeight > 0 ? toolbar.offsetHeight : 54
  const compact = width < 700
  return [
    Math.min(240, toolbarHeight + (compact ? 18 : 26)),
    compact ? 20 : 46,
    compact ? 40 : 56,
    compact ? 20 : 46
  ]
}

/* ---------------- #2/#4 自研确定性布局 ---------------- */

/**
 * 窄屏总览：与桌面共用同一套确定性极坐标引擎，仅缩小基准画布坐标；
 * 标签/节点疏密交给 fitOverview 的缩放与 LOD 处理，不再做书架式物理推挤。
 */
function buildCompactOverviewPositions(nodes: GNode[], edges: GEdge[]): Map<string, LayoutPoint> {
  if (nodes.length === 0) return new Map()
  const { width, height } = canvasSize()
  const center: LayoutPoint = { x: width / 2, y: Math.max(140, height / 2) }
  const coreNode = nodes.find((node) => node.label === 'Core' || nodeRank(node) === 0)
  const rootId = coreNode ? coreNode.id : pickFallbackRoot(nodes, edges)
  const tree = buildOrbitGalaxyTree(nodes, edges, rootId)
  const result = layoutGalaxyTree(tree, edges, { center, respectPins: true, isOverview: true })
  activeOrbitRings = result.rings
  return result.positions
}

/** 最新一次布局生成的轨道圈（图坐标系），仅在布局更新时写入 */
let activeOrbitRings: OrbitRing[] = []

function buildCelestialOverviewPositions(nodes: GNode[], edges: GEdge[]): Map<string, LayoutPoint> {
  if (nodes.length === 0) {
    activeOrbitRings = []
    return new Map()
  }
  const size = canvasSize()
  if (size.width < 640 || size.height < 480) {
    activeOrbitRings = []
    return buildCompactOverviewPositions(nodes, edges)
  }

  const [top, right, bottom, left] = overviewSafePadding()
  const center: LayoutPoint = {
    x: left + Math.max(260, size.width - left - right) / 2,
    y: top + Math.max(220, size.height - top - bottom) / 2
  }

  const coreNode = nodes.find((node) => node.label === 'Core' || nodeRank(node) === 0)
  const rootId = coreNode ? coreNode.id : pickFallbackRoot(nodes, edges)
  const tree = buildOrbitGalaxyTree(nodes, edges, rootId)
  const result = layoutGalaxyTree(tree, edges, { center, respectPins: true, isOverview: true })
  activeOrbitRings = result.rings
  return result.positions
}

function buildSectorPositions(nodes: GNode[], edges: GEdge[]): Map<string, LayoutPoint> {
  if (nodes.length === 0) {
    activeOrbitRings = []
    return new Map()
  }
  const { width, height } = canvasSize()
  const [top, , bottom] = overviewSafePadding()
  const center: LayoutPoint = {
    x: width / 2,
    y: top + Math.max(220, height - top - bottom) / 2
  }

  const nodeMap = new Map(nodes.map((n) => [n.id, n]))
  const rootId = state.focusId && nodeMap.has(state.focusId) ? state.focusId : pickFallbackRoot(nodes, edges)
  const tree = buildFocusGalaxyTree(nodes, edges, rootId)
  const result = layoutGalaxyTree(tree, edges, { center, respectPins: false, isOverview: false })
  activeOrbitRings = result.rings
  return result.positions
}

function buildLayout(): any {
  return undefined
}

/**
 * 只保留节点拖拽；画布平移/缩放改由组件自研的 pointer / wheel 手势统一处理。
 * 理由：G6 5.1.1 的 zoom-canvas 默认会绑 wheel，但 pinch 需要额外的 trigger 配置，且原生
 * PinchHandler 的 scale 语义很弱（两指距离翻倍净放大约 1.05 倍），无法跟手；自研手势能保证
 * 「单指平移 + 双指缩放（以双指中点为中心）+ 滚轮缩放」一致可用。
 * 标签常显，不启用 auto-adapt-label（它会在缩放/碰撞时隐藏节点名）；仅在屏幕字号过小时做 LOD。
 */
function buildBehaviors(): any[] {
  // 拖拽：力导向 / Combo 用原生 drag-element，松手停留；0级奇点（Core）固定不动，禁止拖动
  return [
    {
      type: 'drag-element',
      enable: (event: any) => {
        const id = String(event?.target?.id || event?.target?.parent?.id || '')
        if (!id) return true
        const node = state.nodes.find((item) => item.id === id)
        return !node || nodeRank(node) !== 0
      }
    }
  ]
}

/* ---------------- 状态 / 聚焦淡化 ---------------- */

/**
 * 聚焦态链路：从当前悬停/选中节点回溯到聚焦 root 的最短路径，
 * 并合并该节点的直接 1 跳邻居。总览/无 root/不连通时只保留 1 跳。
 */
function traceHighlight(targetId: string): { nodes: Set<string>; edges: Set<string> } {
  const nodes = new Set<string>([targetId])
  const edges = new Set<string>()
  const adjacency = new Map<string, Array<{ id: string; edge: string }>>()
  for (const edge of state.edges) {
    if (!adjacency.has(edge.source)) adjacency.set(edge.source, [])
    if (!adjacency.has(edge.target)) adjacency.set(edge.target, [])
    adjacency.get(edge.source)!.push({ id: edge.target, edge: edge.id })
    adjacency.get(edge.target)!.push({ id: edge.source, edge: edge.id })
    if (edge.source === targetId || edge.target === targetId) {
      edges.add(edge.id)
      nodes.add(edge.source === targetId ? edge.target : edge.source)
    }
  }
  // #4 总览：Schema 4.0 全库是单根 ORBITS 树，若按无向 BFS 高亮整簇会导致「hover 任意节点全图变亮」。
  // 新语义：Core → 自身 + 直连 1 跳子节点；非 Core → 归属祖先链 + 直属下辖子节点 + 1 跳横向关系。
  if (state.mode === 'overview') {
    const coreNode = state.nodes.find((node) => node.label === 'Core')
    const orbitsEdges = state.edges.filter((edge) => edge.type === 'ORBITS')
    const lateralTypes = new Set(['DEPENDS_ON', 'AFFECTS'])
    if (!coreNode) return { nodes, edges }
    if (targetId === coreNode.id) {
      for (const edge of orbitsEdges) {
        if (edge.source === coreNode.id || edge.target === coreNode.id) {
          edges.add(edge.id)
          nodes.add(edge.source === coreNode.id ? edge.target : edge.source)
        }
      }
      return { nodes, edges }
    }
    // 1) 沿 ORBITS 出边向上一路回溯到 Core，点亮整条归属祖先链
    let cursor = targetId
    const visitedUp = new Set<string>()
    while (cursor && !visitedUp.has(cursor)) {
      visitedUp.add(cursor)
      nodes.add(cursor)
      const up = orbitsEdges.find((edge) => edge.source === cursor)
      if (!up) break
      edges.add(up.id)
      nodes.add(up.target)
      cursor = up.target
    }
    // 2) 直属下辖子节点（ORBITS 入边）
    for (const edge of orbitsEdges) {
      if (edge.target !== targetId) continue
      edges.add(edge.id)
      nodes.add(edge.source)
    }
    // 3) 与目标直连的 1 跳横向关系（DEPENDS_ON / AFFECTS）
    for (const edge of state.edges) {
      if (!lateralTypes.has(edge.type)) continue
      if (edge.source !== targetId && edge.target !== targetId) continue
      edges.add(edge.id)
      nodes.add(edge.source === targetId ? edge.target : edge.source)
    }
    return { nodes, edges }
  }
  const root = state.focusId
  if (state.mode !== 'graph' || !root || root === targetId) return { nodes, edges }
  const parent = new Map<string, { from: string; edge: string }>()
  const visited = new Set<string>([root])
  const queue: string[] = [root]
  while (queue.length > 0) {
    const current = queue.shift()!
    for (const next of adjacency.get(current) || []) {
      if (visited.has(next.id)) continue
      visited.add(next.id)
      parent.set(next.id, { from: current, edge: next.edge })
      if (next.id === targetId) {
        let cursor = targetId
        while (parent.has(cursor)) {
          const step = parent.get(cursor)!
          nodes.add(step.from)
          nodes.add(cursor)
          edges.add(step.edge)
          cursor = step.from
        }
        return { nodes, edges }
      }
      queue.push(next.id)
    }
  }
  return { nodes, edges }
}

/**
 * 聚焦高亮直接写回元素 style，避免 G6 state 叠加/异步导致“链路线深、节点字浅”的残留。
 * A 默认：节点字深墨、连线 .42 且无标签；
 * B 聚焦：点击/悬停节点到 root 最短路径 + 1 跳邻居全部 opacity 1，其余 0.22；
 * C 重置：无 focus 时全部恢复默认。
 */
function applyElementStyles(force = false): void {
  const instance = graphRef.value
  // 数据重建/拍摄窗口内忽略事件驱动的样式重绘：clear/setData 进行中 updateEdgeData 会和 G6 标签重建撞车
  if (!instance || !elementStateReady || (syncRunning && !force)) return
  // #A 拖拽期间冻结一切 hover 驱动的样式重绘：G6 拖拽时 pointerenter/leave 会随节点移动反复触发，
  // 反复在 hover 高亮与默认样式间切换正是「字体粗细/大小来回闪烁、其它元素 dim 抖动」的根因。
  if (dragging && !force) return
  const focusId = hoverFocusId.value || state.selectedId
  const trace = focusId ? traceHighlight(focusId) : null
  const incidentNodes = trace ? trace.nodes : new Set<string>()
  const incidentEdges = trace ? trace.edges : new Set<string>()
  const nodeMap = new Map(state.nodes.map((node) => [node.id, node]))
  const edgeMap = new Map(state.edges.map((edge) => [edge.id, edge]))
  let currentZoom = 1
  try {
    const z = instance.getZoom()
    if (typeof z === 'number' && z > 0.05) currentZoom = z
  } catch {
    currentZoom = 1
  }
  const labelKeep = new Set<string>()
  for (const id of [state.selectedId, hoverFocusId.value, state.focusId, focusId]) {
    if (id) labelKeep.add(id)
  }
  const nodeUpdates: Array<{ id: string; style: Record<string, unknown> }> = []
  for (const nodeData of instance.getNodeData()) {
    const id = String(nodeData.id)
    const node = nodeMap.get(id)
    if (!node) continue
    const style: Record<string, unknown> = nodeStyle(node, state.edges)
    style.opacity = 1
    style.labelOpacity = 1
    // 按天体层级分段 LOD：缩远只留奇点/恒星，拉近逐级浮现行星→卫星→陨石
    style.label = shouldShowNodeLabel(id, nodeRank(node), currentZoom, labelKeep)
    if (focusId) {
      if (id === focusId || incidentNodes.has(id)) {
        style.opacity = 1
        style.labelOpacity = 1
        style.labelFill = graphTheme.label
        // #A 字重恒定 500（不随 hover/聚焦变化）：字体度量一变就会触发标签重排/重绘，
        // 拖拽时 hover 抖动会放大成明显闪烁；聚焦改用 halo/线宽/颜色/背景表达。
        style.labelBackgroundFill = graphTheme.labelBgStrong
        style.lineWidth = Number(style.lineWidth || 1.5) + (id === focusId ? 1.2 : 0.5)
        if (id === focusId) {
          style.halo = true
          style.haloStroke = graphTheme.accent
          style.haloLineWidth = 9
          style.haloStrokeOpacity = 0.35
        }
      } else {
        style.opacity = 0.22
        style.labelOpacity = 0.22
      }
    }
    nodeUpdates.push({ id, style })
  }
  const edgeUpdates: Array<{ id: string; style: Record<string, unknown> }> = []
  for (const edgeData of instance.getEdgeData()) {
    const id = String(edgeData.id)
    const edge = edgeMap.get(id)
    if (!edge) continue
    const isFocused = Boolean(focusId && incidentEdges.has(id))
    const isSelected = Boolean(selectedEdge.value && selectedEdge.value.id === id)
    const isHovered = hoverEdgeId.value === id
    let style: Record<string, unknown>
    // #1 只有「被悬停的那一条边 / 被选中的那一条边」才浮现文字；
    // 聚焦节点的入射边一律只高亮线（加粗/深色/箭头），彻底消除十几条同类标签互压。
    if (isHovered || isSelected) {
      style = labeledEdgeStyle(edgeData)
    } else if (isFocused) {
      style = highlightEdgeStyle(edgeData)
    } else {
      const isMeteorEdge =
        edge.type === 'ORBITS' &&
        (nodeMap.get(edge.source) ? nodeRank(nodeMap.get(edge.source)!) : -1) === 4 ||
        (edge.type === 'ORBITS' &&
          (nodeMap.get(edge.target) ? nodeRank(nodeMap.get(edge.target)!) : -1) === 4)
      style = baseEdgeStyle(edge, 0, isMeteorEdge)
      if (focusId && !isMeteorEdge) {
        style.opacity = 0.18
        style.label = false
        style.labelText = ''
      }
    }
    edgeUpdates.push({ id, style })
  }
  try {
    if (nodeUpdates.length > 0) instance.updateNodeData(nodeUpdates)
    if (edgeUpdates.length > 0) instance.updateEdgeData(edgeUpdates)
    // 高亮走无动画元素绘制：即时生效，且不会留下会被 setData 打断的标签补间
    void drawWithoutAnimation(instance)
  } catch {
    // 初始化早期 viewport 尚未就绪时忽略
  }
}

const applyElementStates = applyElementStyles

let elementStyleRaf: number | null = null

/** 合并同一动画帧内的多次悬停/选中状态变化，避免鼠标快扫节点时重复全图重绘。 */
function scheduleElementStates(): void {
  if (elementStyleRaf !== null) return
  elementStyleRaf = window.requestAnimationFrame(() => {
    elementStyleRaf = null
    applyElementStyles()
  })
}

/**
 * 元素层无动画绘制：样式高亮/拖拽重绘都走这里。
 * 默认 state.draw() 会创建 280ms 标签补间（实测单次约 1s），
 * 若此时 setData 重建元素，旧动画帧会访问已销毁标签 → getLocalBounds 异常。
 */
function drawWithoutAnimation(instance: any): Promise<void> {
  try {
    const controller = instance && instance.context ? instance.context.element : null
    if (controller && typeof controller.draw === 'function') {
      const result = controller.draw({ animation: false })
      const finished = result && result.finished
      if (finished && typeof finished.then === 'function') {
        return Promise.resolve(finished).then(() => undefined).catch(() => undefined)
      }
      return Promise.resolve()
    }
    const drawing = instance.draw()
    if (drawing && typeof drawing.then === 'function') return drawing.then(() => undefined).catch(() => undefined)
    return Promise.resolve()
  } catch {
    return Promise.resolve()
  }
}

/** 上次 render 的节点数：用于判断这次同步是否发生了「大跨度」变化（切深度/首次聚焦）需要自动适配。 */
let lastRenderedNodeCount = 0
/** #C 大图低缩放标签 LOD 状态（仅 >150 节点的大图在 zoom<0.5 时隐藏节点名）。 */
const labelLodHidden = ref(false)

/** 是否需要自动 fit：聚焦图、节点数 >24 且本次数量相对上次变化超过 12%（覆盖切深度/首屏，且不影响小增量展开）。 */
function shouldAutoFit(): boolean {
  if (state.mode !== 'graph') return false
  const count = state.nodes.length
  if (count <= 24) return false
  if (lastRenderedNodeCount === 0) return true
  return Math.abs(count - lastRenderedNodeCount) / Math.max(1, lastRenderedNodeCount) > 0.12
}

/**
 * 按天体层级分段显示节点名（风格 B）：
 * - 奇点恒显；恒星 zoom>=0.46；行星 >=0.78；卫星 >=1.06；陨石 >=1.28
 * - 选中 / 悬停 / 聚焦 root 永远显示（即便缩得很远）
 */
function shouldShowNodeLabel(id: string, rank: number, zoom: number, keep: Set<string>): boolean {
  if (keep.has(id)) return true
  if (rank === 0) return true
  if (rank === 1) return zoom >= 0.18
  if (rank === 2) return zoom >= 0.42
  if (rank === 3) return zoom >= 0.72
  // 深度放大到单颗行星附近时，自动浮现 9.5px 精简陨石名
  return zoom >= 1.55
}

/**
 * 标签分级 LOD：缩远只显奇点/恒星，拉近逐级浮现行星→卫星→陨石，彻底避免文字糊成一团。
 * 同时顺带重绘静态轨道背景层（只改 label，不触发 G6 元素重绘以外的任何布局）。
 */
function applyLabelLod(_force = false): void {
  const instance = graphRef.value
  if (!instance || !elementStateReady) return
  let zoom = 1
  try {
    const z = instance.getZoom()
    if (typeof z === 'number' && z > 0.05) zoom = z
  } catch {
    return
  }
  // 兼容旧逻辑：zoom<0.46 视为「节点名大规模隐藏」，用于 hint 与部分性能分支
  labelLodHidden.value = zoom < 0.46
  try {
    const keep = new Set<string>()
    for (const id of [state.selectedId, hoverFocusId.value, state.focusId]) {
      if (id) keep.add(id)
    }
    const updates: Array<{ id: string; style: { label: boolean } }> = []
    for (const nodeData of instance.getNodeData()) {
      const id = String(nodeData.id)
      const rank = typeof nodeData.data?.rank === 'number' ? nodeData.data.rank : 2
      const nextShow = shouldShowNodeLabel(id, rank, zoom, keep)
      const prevShow = nodeData.style?.label
      if (_force || prevShow !== nextShow) {
        updates.push({ id, style: { label: nextShow } })
      }
    }
    if (updates.length > 0) {
      instance.updateNodeData(updates)
      void drawWithoutAnimation(instance)
    }
    drawOrbitRings()
  } catch {
    // 视图未就绪时忽略，下一次同步/缩放再补
  }
}

const ORBIT_CANVAS_MAX_DPR = 2
/** 在独立静态 Canvas 上绘制风格 B 的极淡虚线引力轨道圈（不触发 G6 重绘，不进入任何动画帧循环） */
function drawOrbitRings(): void {
  const canvas = orbitCanvasRef.value
  const instance = graphRef.value
  if (!canvas) return
  const { width, height } = canvasSize()
  if (width <= 0 || height <= 0) return

  const dpr = Math.min(ORBIT_CANVAS_MAX_DPR, window.devicePixelRatio || 1)
  const targetW = Math.round(width * dpr)
  const targetH = Math.round(height * dpr)
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW
    canvas.height = targetH
  }
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, width, height)
  if (!instance || activeOrbitRings.length === 0) return

  let zoom = 1
  try {
    const z = instance.getZoom()
    if (typeof z === 'number' && z > 0.05) zoom = z
  } catch {
    return
  }
  ctx.save()
  for (const ring of activeOrbitRings) {
    // 缩远时自动隐去行星级细环，保持星图呼吸感
    if (ring.tier === 'planet' && zoom < 0.55) continue
    const screenR = ring.r * zoom
    if (screenR < 10 || screenR > Math.max(width, height) * 3.5) continue
    const center = toPoint(instance.getViewportByCanvas([ring.cx, ring.cy]))
    ctx.beginPath()
    if (ring.tier === 'core') {
      ctx.setLineDash([5, 7])
      ctx.lineWidth = 1
      ctx.strokeStyle = withAlpha(graphTheme.text2, 0.14)
    } else if (ring.tier === 'star') {
      ctx.setLineDash([3, 5])
      ctx.lineWidth = 0.9
      ctx.strokeStyle = withAlpha(graphTheme.text2, 0.18)
    } else {
      ctx.setLineDash([2, 4])
      ctx.lineWidth = 0.75
      ctx.strokeStyle = withAlpha(graphTheme.text2, 0.13)
    }
    ctx.arc(center[0], center[1], screenR, 0, Math.PI * 2)
    ctx.stroke()
  }
  ctx.restore()
}

let orbitRedrawRaf: number | null = null

/** 合并同一帧内的多次平移/缩放，仅在下一帧重画一次静态轨道层，画完即停 */
function scheduleOrbitRedraw(): void {
  if (orbitRedrawRaf !== null) return
  orbitRedrawRaf = window.requestAnimationFrame(() => {
    orbitRedrawRaf = null
    drawOrbitRings()
  })
}

/** 给 G6 的异步绘制加超时兜底：后台标签页 rAF 被浏览器暂停时，render/draw 可能长时间不 resolve。 */
function withDrawTimeout<T>(task: Promise<T>, timeoutMs: number): Promise<T | void> {
  return Promise.race([
    task,
    new Promise<void>((resolve) => window.setTimeout(resolve, timeoutMs))
  ])
}

/* ---------------- 拖拽：只保留防误触与防闪烁 ---------------- */

let dragId = ''
/** #A 拖拽中标记：true 时冻结 hover 高亮与元素重绘，杜绝拖拽闪烁。 */
let dragging = false

function handleNodeDragStart(event: any): void {
  const id = eventId(event)
  const instance = graphRef.value
  if (!id || !instance) return
  const draggedNode = state.nodes.find((item) => item.id === id)
  if (draggedNode && nodeRank(draggedNode) === 0) return

  dragId = id
  dragging = true
  // 单指先按在节点上再拖动：节点拖拽优先，撤销手势已经带出的画布平移
  if (panGesture && (Math.abs(panGesture.dx) > 0.5 || Math.abs(panGesture.dy) > 0.5)) {
    void instance.translateBy([-panGesture.dx, -panGesture.dy], false)
    scheduleOrbitRedraw()
  }
  panGesture = null
  // 拖拽期间清空 hover 态，杜绝样式闪烁
  hoverFocusId.value = ''
  hoverEdgeId.value = ''
  hoverTip.value = null
  applyElementStyles(true)
}

function handleNodeDragEnd(): void {
  if (!dragId) return
  dragId = ''
  dragging = false
  applyElementStyles(true)
}

/* ---------------- 相机锚定 / 适配 ---------------- */

function captureAnchor(): { id: string; x: number; y: number } | null {
  const instance = graphRef.value
  if (!instance) return null
  const id = state.focusId || state.selectedId
  if (!id) return null
  try {
    instance.getElementData(id)
    const position = instance.getElementPosition(id)
    if (!position) return null
    const client = toPoint(instance.getClientByCanvas(toPoint(position)))
    return { id, x: client[0], y: client[1] }
  } catch {
    return null
  }
}

async function applyAnchor(anchor: { id: string; x: number; y: number } | null): Promise<void> {
  const instance = graphRef.value
  if (!instance || !canvasRef.value) return
  if (state.mode === 'overview') {
    scheduleOverviewFit(false)
    return
  }
  const id = state.focusId || state.selectedId
  if (!id) return
  let newPos: [number, number] | null = null
  try {
    const raw = instance.getElementPosition(id)
    newPos = raw ? toPoint(raw) : null
  } catch {
    return
  }
  if (!newPos) return
  const newClient = toPoint(instance.getClientByCanvas(newPos))
  const rect = canvasRef.value.getBoundingClientRect()
  let targetX = rect.left + rect.width / 2
  let targetY = rect.top + rect.height / 2
  if (anchor) {
    const marginX = Math.max(180, rect.width * 0.24)
    const marginY = Math.max(150, rect.height * 0.2)
    const inView =
      anchor.x > rect.left + marginX &&
      anchor.x < rect.right - marginX &&
      anchor.y > rect.top + marginY &&
      anchor.y < rect.bottom - marginY
    if (inView) {
      targetX = anchor.x
      targetY = anchor.y
    }
  }
  const delta = { x: targetX - newClient[0], y: targetY - newClient[1] }
  if (Math.abs(delta.x) > 1 || Math.abs(delta.y) > 1) {
    await instance.translateBy([delta.x, delta.y])
    scheduleOrbitRedraw()
  }
}

function setupInitialCamera(): void {
  window.setTimeout(() => {
    void applyAnchor(anchorSnapshot)
    anchorSnapshot = null
  }, 60)
}

async function fitOverview(): Promise<void> {
  const instance = graphRef.value
  if (!instance || state.mode !== 'overview' || state.nodes.length === 0) return
  const box = instanceContentBBox(true)
  if (!box) return
  const { width, height } = canvasSize()
  const [top, right, bottom, left] = overviewSafePadding()
  const availW = Math.max(120, width - left - right)
  const availH = Math.max(120, height - top - bottom)
  const rawZoom = Math.min(availW / Math.max(1, box.width), availH / Math.max(1, box.height))
  // 手机上限 1：26 个节点已能占满一屏，不必再放大；桌面允许轻微放大
  const maxZoom = width < 700 ? 1 : 1.25
  const zoom = Math.max(0.12, Math.min(maxZoom, rawZoom))
  try {
    // 与聚焦图一样自算包围盒，避免 G6 fitView 在 resize/重排后按旧 bounds 算错镜头
    await instance.zoomTo(zoom, false)
    const targetX = left + availW / 2
    const targetY = top + availH / 2
    const current = toPoint(instance.getViewportByCanvas([box.cx, box.cy]))
    const dx = targetX - current[0]
    const dy = targetY - current[1]
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) await instance.translateBy([dx, dy], false)
    applyLabelLod(true)
  } catch {
    // viewport 尚未就绪时下次同步/ resize 再 fit
  }
}

let overviewFitTimer: number | null = null
function scheduleOverviewFit(_animated = false, generation = syncGeneration): void {
  if (overviewFitTimer !== null) window.clearTimeout(overviewFitTimer)
  overviewFitTimer = null
  window.requestAnimationFrame(() => {
    if (generation !== syncGeneration || state.mode !== 'overview') return
    void fitOverview()
  })
}

/** 根据本次渲染数据里节点坐标 + 标签占位计算内容包围盒（画布坐标系）。 */
function focusContentBBox(data: any, includeLabels = true): { cx: number; cy: number; width: number; height: number } | null {
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (const nodeData of data?.nodes || []) {
    const x = Number(nodeData?.style?.x)
    const y = Number(nodeData?.style?.y)
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue
    const source = state.nodes.find((node) => node.id === String(nodeData.id))
    const nodeHalf = (Number(nodeData?.style?.size) || 24) / 2
    const half = includeLabels && source ? labelHalfSize(source, state.edges) : { halfW: nodeHalf, halfH: nodeHalf }
    minX = Math.min(minX, x - Math.max(half.halfW, nodeHalf))
    maxX = Math.max(maxX, x + Math.max(half.halfW, nodeHalf))
    minY = Math.min(minY, y - nodeHalf)
    maxY = Math.max(maxY, y + Math.max(half.halfH, nodeHalf))
  }
  if (!Number.isFinite(minX) || !Number.isFinite(minY)) return null
  return { cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, width: maxX - minX, height: maxY - minY }
}

/** 字号低于 LOD 阈值时节点名会被隐藏，此时 fit 应按「圆」而不是「标签」包围盒算，避免图被无谓缩小。 */
const LABEL_LOD_ZOOM = 6.2 / LABEL_FONT_SIZE

/**
 * #C 聚焦图确定性适配：直接按「本次布局写入的节点坐标 + 标签占位」算包围盒并设置 zoom / 平移，
 * 不再依赖 G6 fitView（元素补间未结束时 fitView 会按旧包围盒算成 zoom=1，实测不稳定）。
 * 失败时返回 false，由调用方回退到 scheduleFocusFit()。
 */
async function fitFocusLayout(data: any, generation = syncGeneration): Promise<boolean> {
  const instance = graphRef.value
  let box = focusContentBBox(data)
  if (!instance || !box) return false
  if (generation !== syncGeneration) return false
  const { width, height } = canvasSize()
  const [padTop, padRight, padBottom, padLeft] = focusSafePadding()
  const availW = Math.max(120, width - padLeft - padRight)
  const availH = Math.max(120, height - padTop - padBottom)
  const zoomFor = (target: { width: number; height: number }): number =>
    Math.max(0.12, Math.min(2.8, Math.min(availW / Math.max(1, target.width), availH / Math.max(1, target.height)) * 0.98))
  // 先保证整图完整进入视口；字号过小时由 applyLabelLod 隐藏节点名（而不是裁切画面或缩成 5px 糊字）
  let zoom = zoomFor(box)
  if (zoom < LABEL_LOD_ZOOM) {
    const plain = focusContentBBox(data, false)
    if (plain) {
      box = plain
      zoom = zoomFor(plain)
    }
  }
  try {
    await instance.zoomTo(zoom, false)
    const targetX = padLeft + availW / 2
    const targetY = padTop + availH / 2
    const current = toPoint(instance.getViewportByCanvas([box.cx, box.cy]))
    const dx = targetX - current[0]
    const dy = targetY - current[1]
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) await instance.translateBy([dx, dy], false)
    applyLabelLod(true)
    return true
  } catch {
    return false
  }
}

let focusFitTimer: number | null = null
function scheduleFocusFit(generation = syncGeneration): void {
  if (focusFitTimer !== null) {
    window.clearTimeout(focusFitTimer)
    focusFitTimer = null
  }
  window.requestAnimationFrame(() => {
    if (generation !== syncGeneration) return
    void fitCanvas()
  })
}

/** 从 G6 当前元素位置 + 标签占位算真实内容包围盒（图坐标），用于确定性 fit。 */
function instanceContentBBox(includeLabels = true): { cx: number; cy: number; width: number; height: number } | null {
  const instance = graphRef.value
  if (!instance) return null
  const nodeMap = new Map(state.nodes.map((node) => [node.id, node]))
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  try {
    for (const nodeData of instance.getNodeData()) {
      const id = String(nodeData.id)
      const position = instance.getElementPosition(id)
      if (!position) continue
      const x = Number((position as any)[0]) || 0
      const y = Number((position as any)[1]) || 0
      const node = nodeMap.get(id)
      const nodeHalf = (Number(nodeData.style?.size) || 24) / 2
      const half = includeLabels && node ? labelHalfSize(node, state.edges) : { halfW: nodeHalf, halfH: nodeHalf }
      minX = Math.min(minX, x - Math.max(half.halfW, nodeHalf))
      maxX = Math.max(maxX, x + Math.max(half.halfW, nodeHalf))
      minY = Math.min(minY, y - nodeHalf)
      maxY = Math.max(maxY, y + Math.max(half.halfH, nodeHalf))
    }
  } catch {
    return null
  }
  if (!Number.isFinite(minX) || !Number.isFinite(minY)) return null
  return { cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, width: maxX - minX, height: maxY - minY }
}

/**
 * 聚焦图确定性 fit：按 G6 当前元素坐标 + 标签占位直接算 zoom/平移。
 * 不用 G6 fitView —— 实测它在「内置布局 + 标签 LOD + 动画」组合下会按错误包围盒算出偏移镜头
 * （同心布局曾把内容整体推到画布左侧），这里完全自算，稳定可预期。
 */
async function fitGraphDeterministic(): Promise<boolean> {
  const instance = graphRef.value
  let box = instanceContentBBox(true)
  if (!instance || !box) return false
  const { width, height } = canvasSize()
  const [padTop, padRight, padBottom, padLeft] = focusSafePadding()
  const availW = Math.max(120, width - padLeft - padRight)
  const availH = Math.max(120, height - padTop - padBottom)
  const zoomFor = (target: { width: number; height: number }): number =>
    Math.max(0.12, Math.min(2.8, Math.min(availW / Math.max(1, target.width), availH / Math.max(1, target.height)) * 0.98))
  let zoom = zoomFor(box)
  if (zoom < LABEL_LOD_ZOOM) {
    // 标签会被 LOD 隐藏，按圆包围盒重新 fit，避免图被无谓缩小
    const plain = instanceContentBBox(false)
    if (plain) {
      box = plain
      zoom = zoomFor(plain)
    }
  }
  try {
    await instance.zoomTo(zoom, false)
    const targetX = padLeft + availW / 2
    const targetY = padTop + availH / 2
    const current = toPoint(instance.getViewportByCanvas([box.cx, box.cy]))
    const dx = targetX - current[0]
    const dy = targetY - current[1]
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) await instance.translateBy([dx, dy], false)
    applyLabelLod(true)
    return true
  } catch {
    return false
  }
}

async function fitCanvas(): Promise<void> {
  const instance = graphRef.value
  if (!instance) return
  if (state.mode === 'overview') {
    await fitOverview()
    return
  }
  const fitted = await fitGraphDeterministic()
  if (fitted) return
  // 兜底：元素位置尚未就绪时才退回 G6 fitView（无补间）
  const [fitTop, fitRight, fitBottom, fitLeft] = focusSafePadding()
  await instance.setOptions({ padding: [fitTop, fitRight, fitBottom, fitLeft] })
  await instance.fitView({ when: 'always' }, false)
  applyLabelLod(true)
}

/* ---------------- G6 内置布局（同心/Dagre）标签防重叠收口 ---------------- */

/* ---------------- 数据同步 ---------------- */

function scheduleSync(): void {
  if (orbitRedrawRaf !== null) {
    window.cancelAnimationFrame(orbitRedrawRaf)
    orbitRedrawRaf = null
  }
  if (elementStyleRaf !== null) {
    window.cancelAnimationFrame(elementStyleRaf)
    elementStyleRaf = null
  }
  if (wheelZoomRaf !== null) {
    window.cancelAnimationFrame(wheelZoomRaf)
    wheelZoomRaf = null
  }
  if (overviewFitTimer !== null) {
    window.clearTimeout(overviewFitTimer)
    overviewFitTimer = null
  }
  if (syncTimer !== null) window.clearTimeout(syncTimer)
  syncTimer = window.setTimeout(() => {
    syncTimer = null
    void syncGraph()
  }, 40)
}

let lastRenderKey = ''

let syncRunning = false
let syncQueued = false
let syncRunCount = 0
let syncPhase = 'idle'

/**
 * 串行化数据同步：resize/横竖屏/面板切换会连续触发 scheduleSync，
 * 若两次 syncGraph 并发，setData/render/fit 会互相穿插，出现「数据是新布局、镜头是旧布局」的错位。
 * 运行中再触发只排队一次，结束后补跑。
 */
async function syncGraph(): Promise<void> {
  if (syncRunning) {
    syncQueued = true
    return
  }
  syncRunning = true
  syncRunCount += 1
  try {
    await performSync()
  } finally {
    syncRunning = false
    if (syncQueued) {
      syncQueued = false
      scheduleSync()
    }
  }
}

async function performSync(): Promise<void> {
  const instance = graphRef.value
  if (!instance) return
  // 同步代次：旧一轮的异步 fit 不得覆盖新一轮
  const generation = ++syncGeneration
  syncPhase = 'start'
  anchorSnapshot = captureAnchor()
  const nextRenderKey = state.mode + ':' + (state.focusId || '')
  const modeChanged = Boolean(lastRenderKey) && lastRenderKey !== nextRenderKey
  lastRenderKey = nextRenderKey
  try {
    const data = buildGraphData()
    attachCombos(data)
    // 切换 overview/focus 时 G6 的 setData 可能残留上一张图的旧节点，先 clear 再重建
    if (modeChanged) await withDrawTimeout(instance.clear(), 1500)
    instance.setData(data)
    const nextLayout = buildLayout()
    instance.setOptions(nextLayout ? { layout: nextLayout, behaviors: buildBehaviors() } : { layout: undefined, behaviors: buildBehaviors() })
    syncPhase = 'render'
    // 后台标签页/省电模式下 rAF 会被暂停，render 可能挂很久；超时后继续走完同步，避免整条队列卡死
    await withDrawTimeout(instance.render(), 2500)
    if (generation !== syncGeneration) return
    syncPhase = 'styles'
    // 布局重排后指针下的节点已变，清掉悬停态，避免 tooltip 悬浮在空白处/高亮错位
    hoverTip.value = null
    hoverFocusId.value = ''
    hoverEdgeId.value = ''
    applyElementStyles(true)

    syncPhase = 'camera'
    if (state.mode === 'overview') {
      firstRender = false
      await fitOverview()
    } else if (firstRender) {
      firstRender = false
      if (shouldAutoFit()) {
        const fitted = await fitFocusLayout(data, generation)
        if (!fitted) scheduleFocusFit(generation)
      } else {
        setupInitialCamera()
        scheduleOrbitRedraw()
      }
    } else if (shouldAutoFit()) {
      const fitted = await fitFocusLayout(data, generation)
      if (!fitted) scheduleFocusFit(generation)
      anchorSnapshot = null
    } else {
      await applyAnchor(anchorSnapshot)
      anchorSnapshot = null
      scheduleOrbitRedraw()
    }
    renderError.value = ''
    syncPhase = 'done'
  } catch (error) {
    renderError.value = errorMessage(error)
    console.error('G6 render failed', error)
  } finally {
    lastRenderedNodeCount = state.nodes.length
    syncPhase = 'idle'
  }
}

/* ---------------- G6 事件 ---------------- */

function eventId(event: any): string {
  return String(event?.target?.id || event?.target?.parent?.id || '')
}

function eventMenuPoint(event: any): { x: number; y: number } {
  return {
    x: Number(event?.clientX ?? event?.canvas?.x ?? 0) || 0,
    y: Number(event?.clientY ?? event?.canvas?.y ?? 0) || 0
  }
}

/** 浏览器原生 contextmenu 兜底：G6 的 canvas 事件在部分环境下不触发，按屏幕距离找最近节点。 */
function onDomContextMenu(event: MouseEvent): void {
  event.preventDefault()
  const instance = graphRef.value
  if (!instance || !elementStateReady) return
  const point = { x: event.clientX, y: event.clientY }
  let nearest: { id: string; name: string; distance: number } | null = null
  let nearestEdge: { id: string; distance: number } | null = null
  try {
    for (const node of instance.getNodeData()) {
      const client = toPoint(instance.getClientByCanvas(instance.getElementPosition(node.id)))
      const distance = Math.hypot(client[0] - point.x, client[1] - point.y)
      if (!nearest || distance < nearest.distance) {
        nearest = { id: String(node.id), name: String(node.data?.name || ''), distance }
      }
    }
    // 空白处右键时再按「点到边线段距离」命中最近边：让派生边的「聚合关系」菜单可达
    for (const edge of instance.getEdgeData()) {
      let start: [number, number]
      let end: [number, number]
      try {
        start = toPoint(instance.getClientByCanvas(instance.getElementPosition(edge.source)))
        end = toPoint(instance.getClientByCanvas(instance.getElementPosition(edge.target)))
      } catch {
        continue
      }
      const vx = end[0] - start[0]
      const vy = end[1] - start[1]
      const lengthSq = vx * vx + vy * vy
      if (lengthSq < 1) continue
      const t = Math.max(0, Math.min(1, ((point.x - start[0]) * vx + (point.y - start[1]) * vy) / lengthSq))
      const px = start[0] + vx * t
      const py = start[1] + vy * t
      const distance = Math.hypot(px - point.x, py - point.y)
      if (!nearestEdge || distance < nearestEdge.distance) {
        nearestEdge = { id: String(edge.id), distance }
      }
    }
  } catch {
    return
  }
  if (nearest && nearest.distance <= 26) {
    onNodeContextMenu({ clientX: point.x, clientY: point.y, target: { id: nearest.id } })
  } else if (nearestEdge && nearestEdge.distance <= 9) {
    onEdgeContextMenu({ clientX: point.x, clientY: point.y, target: { id: nearestEdge.id } })
  } else {
    onPaneContextMenu({ clientX: point.x, clientY: point.y })
  }
}

function nodeLabelOf(id: string): Label | undefined {
  return state.nodes.find((item) => item.id === id)?.label
}

/** 档案页 URL（v3：URL 直接使用节点 id；旧 key/别名由页面 replace 到规范 id）。 */
function entityPath(id: string): string {
  const label = nodeLabelOf(id)
  return label ? '/e/' + label + '/' + encodeURIComponent(id) : '/e/Server/' + encodeURIComponent(id)
}

function openEntityPage(id: string): void {
  emit('node-open', id)
  void router.push(entityPath(id))
}

function openEntityEdit(id: string): void {
  void router.push(entityPath(id) + '?edit=1')
}

/** 主题切换：重读 CSS 变量并刷新元素样式（updateNodeData/updateEdgeData + draw，不重排布局）。 */
function applyThemeRefresh(): void {
  refreshGraphTheme()
  applyElementStyles(true)
  drawOrbitRings()
}

function handleNodeClick(event: any): void {
  const id = eventId(event)
  if (!id) return
  if (props.mode === 'embedded') {
    openEntityPage(id)
    return
  }
  if (state.mode === 'overview') {
    // 总览单击只选中（高亮归属链 + 弹出预览卡），不切走总览；进入聚焦用双击 / 预览卡 / 右键。
    void state.selectNode(id)
    return
  }
  void state.selectNode(id)
  void state.expandNode(id, state.expandDepth)
}

function handleNodeDoubleClick(event: any): void {
  const id = eventId(event)
  if (!id) return
  if (props.mode === 'embedded') {
    openEntityPage(id)
    return
  }
  if (state.mode === 'overview') {
    lastAppliedFocus = id
    lastAppliedDepth = 2
    emit('focus-change', { focus: id, depth: 2 })
    void state.focusNode(id, 2).then(() => state.selectNode(id))
    return
  }
  void state.selectNode(id)
  void state.expandNode(id, 2)
}

/** 按 props.focus/depth 加载画布数据（embedded 必传 focus）。 */
async function loadInitialGraph(): Promise<void> {
  if (props.focus) {
    state.setExpandDepth(props.depth)
    await state.focusNode(props.focus, props.depth)
    return
  }
  if (props.mode === 'embedded') {
    renderError.value = '嵌入式图谱缺少 focus 参数'
    return
  }
  await state.loadOverview()
}

/** 悬停提示文案：名称 + 星级 + 未解决故障 + 已固定位置标记（轻量，不喧宾夺主）。 */
function hoverTipText(node: GNode): string {
  const rank = nodeRank(node)
  const parts = [rank === 0 ? '✦ ' + node.name : node.name, rankLabel(rank, node.label)]
  if ((node.issue_open || 0) > 0) parts.push('⚠ ' + node.issue_open + ' 未解决')
  if (isPinnedNode(node)) parts.push('📌')
  return parts.join(' · ')
}

function showHoverTip(event: any, name: string): void {
  const rect = canvasRef.value?.getBoundingClientRect()
  if (!rect) return
  const raw = event?.originalEvent || event
  const clientX = Number(raw?.clientX ?? raw?.x ?? rect.left + rect.width / 2)
  const clientY = Number(raw?.clientY ?? raw?.y ?? rect.top + rect.height / 2)
  hoverTip.value = { x: clientX - rect.left + 14, y: clientY - rect.top + 14, name }
}

function handleCanvasClick(): void {
  // 平移/双指手势结束后的 click 不是「点空白」，不应清掉选中与抽屉
  if (suppressCanvasClick) {
    suppressCanvasClick = false
    return
  }
  selectedEdge.value = null
  hoverFocusId.value = ''
  hoverEdgeId.value = ''
  hoverTip.value = null
  state.clearSelection()
  applyElementStates()
  window.setTimeout(() => applyElementStates(), 60)
}

function handleNodeHover(event: any): void {
  if (dragging) return
  const id = eventId(event)
  if (!id) return
  if (hoverFocusId.value === id) return
  hoverFocusId.value = id
  const node = state.nodes.find((item) => item.id === id)
  if (node) showHoverTip(event, hoverTipText(node))
  scheduleElementStates()
}

function handleNodeUnhover(): void {
  // #A 拖拽期间 pointerleave 会随节点重绘误触发，冻结悬停态避免高亮来回闪
  if (dragging) return
  hoverTip.value = null
  if (!hoverFocusId.value) return
  hoverFocusId.value = ''
  scheduleElementStates()
}

async function handleComboDoubleClick(event: any): Promise<void> {
  const instance = graphRef.value
  const id = eventId(event)
  if (!instance || !id) return
  try {
    const data = instance.getComboData(id)
    if (!data) return
    if (isCollapsed(data)) {
      await instance.expandElement(id)
      window.setTimeout(() => scheduleSync(), 360)
    } else {
      await instance.collapseElement(id)
    }
  } catch {
    // combo 折叠失败时忽略，保持画布可用
  }
}

function edgeRefOf(edge: EdgeLike): EdgeRef {
  return {
    id: edge.id,
    type: edge.type,
    source: edge.source,
    target: edge.target,
    derived: Boolean(edge.derived),
    count: edge.count,
    label: edge.label
  }
}

/** #1 单边悬停：只有这一条边浮现低对比文字，线本身也加深为聚焦态。 */
function handleEdgeHover(event: any): void {
  if (dragging) return
  const id = eventId(event)
  if (!id || hoverEdgeId.value === id) return
  hoverEdgeId.value = id
  applyElementStates()
}

function handleEdgeUnhover(): void {
  if (dragging || !hoverEdgeId.value) return
  hoverEdgeId.value = ''
  applyElementStates()
}

function handleEdgeClick(event: any): void {
  const id = eventId(event)
  const edge = state.edges.find((item) => item.id === id)
  if (!edge) return
  selectedEdge.value = edgeRefOf(edge as EdgeLike)
  applyElementStates()
}

function findEdge(id: string): EdgeRef | null {
  const edge = state.edges.find((item) => item.id === id)
  return edge ? edgeRefOf(edge as EdgeLike) : null
}

/* ---------------- 右键菜单（复用 M3 闭环） ---------------- */

function openContextMenu(event: any, items: MenuItem[], context: typeof menuContext.value): void {
  const point = eventMenuPoint(event)
  menuContext.value = context
  contextMenu.items = items
  contextMenu.x = point.x
  contextMenu.y = point.y
  contextMenu.show = true
}

function graphNodeById(id: string): GNode | undefined {
  return state.nodes.find((item) => item.id === id)
}

/** 钉住/取消钉住：以 0级奇点当前坐标为原点记录相对偏移（buildCelestialOverviewPositions 直接消费）。 */
async function togglePinNode(id: string): Promise<void> {
  const node = graphNodeById(id)
  const instance = graphRef.value
  if (!node || !instance) return
  const pinned = isPinnedNode(node)
  try {
    if (pinned) {
      await entityApi.update(id, { properties: { pin_x: null, pin_y: null } })
      state.updateNodeLocal(id, { pin_x: null, pin_y: null })
      toast.success('已取消固定位置，恢复自动轨道')
    } else {
      const coreNode = state.nodes.find((item) => item.label === 'Core' || nodeRank(item) === 0)
      const corePos = coreNode ? instance.getElementPosition(coreNode.id) as [number, number] : [0, 0]
      const pos = instance.getElementPosition(id) as [number, number]
      const pin_x = Math.round(Number(pos[0]) - Number(corePos[0]))
      const pin_y = Math.round(Number(pos[1]) - Number(corePos[1]))
      await entityApi.update(id, { properties: { pin_x, pin_y } })
      state.updateNodeLocal(id, { pin_x, pin_y })
      toast.success('已固定位置，刷新后保持')
    }
    applyElementStates()
    scheduleSync()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

/** 动态解析当前图谱的 0 级奇点（Core）id，避免硬编码特定 key。 */
async function resolveCoreNodeId(): Promise<string | undefined> {
  const local = state.nodes.find((item) => item.label === 'Core')
  if (local?.id) return local.id
  try {
    const res = await entityApi.list({ label: 'Core', limit: 1 })
    return res.items?.[0]?.id
  } catch {
    return undefined
  }
}

/**
 * 快捷调整星级：升 1级恒星时同事务改挂 0级奇点（避免原上级星级更高触发 409 rank_conflict）。
 * 2/3 级只改 rank；后端 409（如下级更高）原样 toast.error 告知用户，绝不静默失败。
 */
async function setNodeRank(id: string, rank: number): Promise<void> {
  const node = graphNodeById(id)
  if (!node) return
  try {
    const payload: { properties: Record<string, unknown>; parent?: string } = { properties: { rank } }
    if (rank === 1) {
      const coreId = await resolveCoreNodeId()
      if (coreId) payload.parent = coreId
    }
    await entityApi.update(id, payload)
    state.updateNodeLocal(id, { rank })
    if (state.mode === 'overview') {
      await state.loadOverview(true)
    } else if (state.focusId) {
      await state.focusNode(state.focusId, state.expandDepth)
    }
    toast.success('已调整为 ' + rankLabel(rank, node.label))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function focusNodeFromCanvas(id: string): void {
  lastAppliedFocus = id
  lastAppliedDepth = state.expandDepth
  emit('focus-change', { focus: id, depth: state.expandDepth })
  void state.focusNode(id, state.expandDepth).then(() => state.selectNode(id))
}

function expandNodeIssues(id: string): void {
  void state.expandNode(id, 1, true).then(() => state.selectNode(id))
}

function onNodeContextMenu(event: any): void {
  const id = eventId(event)
  if (!id) return
  const items: MenuItem[] =
    props.mode === 'embedded'
      ? [
          { key: 'open-page', label: '打开档案页' },
          { key: 'edit', label: '编辑' },
          { key: 'copy-id', label: '复制节点 ID' }
        ]
      : [
          { key: 'open-page', label: '打开档案页' },
          { key: 'edit', label: '编辑节点' },
          { key: 'copy-id', label: '复制节点 ID' },
          { key: 'expand-1', label: '展开 1 跳' },
          { key: 'expand-2', label: '展开 2 跳' },
          { key: 'focus', label: '聚焦子图' }
        ]
  const node = graphNodeById(id)
  if (props.mode === 'full' && node && node.label !== 'Core') {
    items.push(
      isPinnedNode(node)
        ? { key: 'unpin', label: '取消固定位置' }
        : { key: 'pin', label: '钉住当前位置' }
    )
    const issueTotal = Number(node.issue_total || 0)
    const issueOpen = Number(node.issue_open || 0)
    if (issueTotal > 0) {
      items.push({
        key: 'expand-issues',
        label: issueOpen > 0
          ? '展开故障（未解决 ' + issueOpen + ' / 共 ' + issueTotal + '）'
          : '展开历史故障（' + issueTotal + '）'
      })
    }
    const currentRank = nodeRank(node)
    const rankChoices: Array<[number, string]> = [
      [1, '升为 1级恒星'],
      [2, '设为 2级行星'],
      [3, '设为 3级卫星']
    ]
    for (const [rank, label] of rankChoices) {
      if (rank !== currentRank) items.push({ key: 'rank-' + rank, label })
    }
  }
  openContextMenu(event, items, { type: 'node', id })
}

function onEdgeContextMenu(event: any): void {
  const id = eventId(event)
  const edge = findEdge(id)
  const items: MenuItem[] = [
    { key: 'edge-info', label: edge ? edgeLabelText(edge) : '关系', disabled: true },
    { key: 'copy-edge-id', label: '复制关系 ID' }
  ]
  openContextMenu(event, items, { type: 'edge', edge })
}

function onPaneContextMenu(event: any): void {
  const items: MenuItem[] = [{ key: 'fit', label: '适配视图' }]
  if (props.mode === 'full') items.push({ key: 'overview', label: '回到总览' })
  openContextMenu(event, items, { type: 'pane' })
}

async function onContextSelect(key: string): Promise<void> {
  const context = menuContext.value
  if (key === 'fit') {
    void fitCanvas()
    return
  }
  if (key === 'overview') {
    backToOverview()
    return
  }
  if (key === 'copy-edge-id' && context.edge) {
    if (await copyText(context.edge.id)) toast.success('已复制关系 ID')
    return
  }
  if (context.type !== 'node' || !context.id) return
  const id = context.id
  if (key === 'open-page') {
    openEntityPage(id)
    return
  }
  if (key === 'edit') {
    openEntityEdit(id)
    return
  }
  if (key === 'copy-id') {
    if (await copyText(id)) toast.success('已复制节点 ID')
    return
  }
  if (key === 'expand-1') {
    void state.selectNode(id)
    void state.expandNode(id, 1)
    return
  }
  if (key === 'expand-2') {
    void state.selectNode(id)
    void state.expandNode(id, 2)
    return
  }
  if (key === 'focus') {
    focusNodeFromCanvas(id)
    return
  }
  if (key === 'pin' || key === 'unpin') {
    void togglePinNode(id)
    return
  }
  if (key === 'expand-issues') {
    expandNodeIssues(id)
    return
  }
  if (key.startsWith('rank-')) {
    const rank = Number(key.slice('rank-'.length))
    if (Number.isInteger(rank)) void setNodeRank(id, rank)
  }
}

function backToOverview(): void {
  lastAppliedFocus = ''
  emit('focus-change', { focus: '' })
  // 回到总览时保留用户选中的滤镜 tab（筛选状态在 store 里，刷新才重置为「现役」）
  void state.loadOverview(true)
}

/** 切换时空滤镜：active 与 all/archived 后端口径不同，await 重新拉取后清空悬停/选中并适配视图。 */
async function setOverviewFilter(filter: OverviewFilter): Promise<void> {
  if (state.mode !== 'overview') return
  if (state.overviewFilter === filter) return
  await state.setOverviewFilter(filter)
  hoverTip.value = null
  hoverFocusId.value = ''
  hoverEdgeId.value = ''
  state.clearSelection()
  // 交给 performSync 内部的 scheduleOverviewFit 收敛镜头：这里再手动 fit 会与渲染补间竞争，
  // 大图（+卫星/+陨石）实测可能按旧包围盒把画布推成空白。
  scheduleSync()
}

/** 星级展开切换（仅总览启用）：行星骨架 → +卫星 → +陨石。 */
async function setMaxRank(rank: OverviewMaxRank): Promise<void> {
  if (props.mode !== 'full' || state.mode !== 'overview') return
  if (state.maxRank === rank) return
  hoverTip.value = null
  hoverFocusId.value = ''
  hoverEdgeId.value = ''
  state.clearSelection()
  await state.setMaxRank(rank)
  scheduleSync()
}

/** 预览卡数据源：优先用画布节点（带 issue_open/issue_total/pin），缺失时回退详情节点。 */
const previewNode = computed(() => state.selectedNode || state.detail?.node || null)
const previewRank = computed(() => {
  const node = previewNode.value
  if (!node) return 0
  return nodeRank(node as GNode)
})
const previewPinned = computed(() => Boolean(previewNode.value && isPinnedNode(previewNode.value as GNode)))
const previewIssueOpen = computed(() => Number((previewNode.value as GNode | null)?.issue_open || 0))
const previewIssueTotal = computed(() => Number((previewNode.value as GNode | null)?.issue_total || 0))
const previewChildCount = computed(() => Number((previewNode.value as GNode | null)?.child_count || 0))

function focusSelectedNode(): void {
  const node = previewNode.value
  if (!node) return
  focusNodeFromCanvas(node.id)
}

function expandSelectedIssues(): void {
  const node = previewNode.value
  if (!node) return
  expandNodeIssues(node.id)
}

function retry(): void {
  if (state.mode === 'overview') {
    void state.loadOverview(true)
  } else if (state.focusId) {
    void state.focusNode(state.focusId)
  } else {
    void state.loadOverview(true)
  }
}

function setLayout(mode: LayoutMode): void {
  if (layoutMode.value === mode) return
  hoverTip.value = null
  layoutMode.value = mode
  scheduleSync()
  window.setTimeout(() => applyElementStates(), 450)
  if (mode === 'combo') {
    // 分组坐标由数据层给出；combo 框/标签异步渲染，延迟两次 fit 收敛，避免大分组出屏
    window.setTimeout(() => { if (layoutMode.value === 'combo') void fitCanvas() }, 2600)
    window.setTimeout(() => { if (layoutMode.value === 'combo') void fitCanvas() }, 3400)
  }
}

/** #C 展开深度：1/2/3 跳或全部（后端 /api/v2/graph?depth=all 已支持，节点上限 300 超出显示「已截断」）。 */
function setExpandDepth(depth: ExpandDepth): void {
  state.setExpandDepth(depth)
  lastAppliedDepth = depth
  if (state.mode === 'graph' && state.focusId) {
    lastAppliedFocus = state.focusId
    emit('focus-change', { focus: state.focusId, depth })
    void state.focusNode(state.focusId, depth)
  }
}

/* ---------------- G6 初始化 ---------------- */

function bindGraphEvents(instance: any): void {
  instance.on('node:click', handleNodeClick)
  instance.on('node:dblclick', handleNodeDoubleClick)
  instance.on('node:pointerenter', handleNodeHover)
  instance.on('node:pointerleave', handleNodeUnhover)
  instance.on('node:contextmenu', onNodeContextMenu)
  instance.on('combo:dblclick', handleComboDoubleClick)
  instance.on('node:dragstart', handleNodeDragStart)
  instance.on('node:dragend', handleNodeDragEnd)
  instance.on('edge:click', handleEdgeClick)
  instance.on('edge:pointerenter', handleEdgeHover)
  instance.on('edge:pointerleave', handleEdgeUnhover)
  instance.on('edge:contextmenu', onEdgeContextMenu)
  instance.on('canvas:click', handleCanvasClick)
  instance.on('canvas:contextmenu', onPaneContextMenu)
  instance.on('afterlayout', () => {
    if (state.mode === 'overview') scheduleOverviewFit(false)
    applyElementStates()
    window.setTimeout(() => applyElementStates(), 40)
  })
}

async function createGraph(): Promise<void> {
  if (!g6Stage.value) return
  const { width, height } = canvasSize()
  viewportWidth = width
  viewportHeight = height
  const plugins: any[] = []
  const instance = new Graph({
    container: g6Stage.value,
    width,
    height,
    // 尺寸变化统一走 ResizeObserver + state.resize()，并在 resize 前后自行恢复相机
    autoResize: false,
    background: 'transparent',
    animation: false,
    zoomRange: [0.12, 2.8],
    padding: 30,
    node: {
      type: 'circle',
      style: {},
      state: {
        selected: {
          lineWidth: 3,
          opacity: 1,
          labelOpacity: 1,
          labelFill: graphTheme.label,
          halo: true,
          haloStroke: graphTheme.accent,
          haloLineWidth: 9,
          haloStrokeOpacity: 0.35
        },
        chain: {
          lineWidth: 2.2,
          opacity: 1,
          labelOpacity: 1,
          labelFill: graphTheme.label
        },
        dimmed: { opacity: 0.22, labelOpacity: 0.22 }
      }
    },
    edge: {
      type: 'cubic',
      style: {},
      state: {
        focus: (edge: any) => highlightEdgeStyle(edge),
        dimmed: (edge: any) => ({
          opacity: edge?.data?.isMeteorEdge ? 0.06 : edge?.data?.type === 'ORBITS' ? 0.16 : 0.04,
          label: false,
          labelText: ''
        }),
        selected: (edge: any) => labeledEdgeStyle(edge)
      }
    },
    combo: {
      type: 'rect',
      style: {
        fill: graphTheme.comboFill,
        stroke: graphTheme.comboStroke,
        lineWidth: 1.2,
        lineDash: [6, 4],
        radius: 12,
        padding: 26,
        labelFill: graphTheme.text2,
        labelFontSize: 10,
        labelFontWeight: 600,
        labelPlacement: 'top'
      },
      state: {
        collapsed: {
          fill: withAlpha(graphTheme.surface2, 0.35),
          stroke: graphTheme.borderStrong
        }
      }
    },
    behaviors: buildBehaviors(),
    transforms: [{ type: 'process-parallel-edges', mode: 'bundle', distance: 24 }],
    plugins,
    layout: buildLayout()
  } as any)
  graphRef.value = instance
  bindGraphEvents(instance)
  await instance.render()
  // G6 运行时创建的 canvas 不受 scoped CSS 约束：显式再设一次，保证 iOS Safari 也接管双指手势
  try {
    const canvasElement = g6Stage.value?.querySelector('canvas')
    if (canvasElement instanceof HTMLElement) canvasElement.style.touchAction = 'none'
  } catch {
    // 拿不到 canvas 时由 .g6-stage 的 touch-action 兜底
  }
  canvasReady.value = true
  firstRender = true
  elementStateReady = false
  await syncGraph()
  elementStateReady = true
  window.setTimeout(() => {
    applyElementStates()
    applyLabelLod(true)
  }, 220)
}

/** 调试入口（仅 URL 带 ?kgdebug=1 时暴露）：便于用 CDP 量布局/重叠，不参与生产逻辑。 */
function exposeDebugApi(): void {
  try {
    if (!new URLSearchParams(window.location.search).has('kgdebug')) return
    ;(window as any).__kgDebug = {
      snapshot: () => {
        const instance = graphRef.value
        if (!instance) return null
        const nodes = (instance.getNodeData() || []).map((node: any) => ({
          id: String(node.id),
          name: String(node.data?.name || ''),
          label: String(node.data?.label || ''),
          x: Number(node.style?.x) || 0,
          y: Number(node.style?.y) || 0,
          size: Number(node.style?.size) || 0
        }))
        let center: [number, number] = [0, 0]
        try {
          center = toPoint(instance.getCanvasByViewport([viewportWidth / 2, viewportHeight / 2]))
        } catch {
          center = [0, 0]
        }
        return {
          mode: state.mode,
          layoutMode: layoutMode.value,
          zoom: instance.getZoom(),
          lodHidden: labelLodHidden.value,
          generation: syncGeneration,
          syncRunning,
          syncQueued,
          syncRunCount,
          syncPhase,
          center,
          width: viewportWidth,
          height: viewportHeight,
          nodes
        }
      },
      fit: () => fitCanvas(),
      zoomTo: (zoom: number) => graphRef.value?.zoomTo(zoom, false)
    }
  } catch {
    // 调试接口失败不影响画布
  }
}

/* ---------------- 画布尺寸 / 相机保持 ---------------- */

interface CameraSnapshot {
  zoom: number
  center: [number, number]
}

/** resize 前记录缩放倍率 + 视口中心对应的图坐标。 */
function captureCamera(): CameraSnapshot | null {
  const instance = graphRef.value
  if (!instance || viewportWidth <= 0 || viewportHeight <= 0) return null
  try {
    const zoom = instance.getZoom()
    if (typeof zoom !== 'number' || !(zoom > 0)) return null
    const center = toPoint(instance.getCanvasByViewport([viewportWidth / 2, viewportHeight / 2]))
    return { zoom, center }
  } catch {
    return null
  }
}

/** resize 后恢复相机：倍率不变，原视口中心图坐标落回新视口中心。 */
async function restoreCamera(camera: CameraSnapshot, width: number, height: number): Promise<void> {
  const instance = graphRef.value
  if (!instance) return
  try {
    if (Math.abs(instance.getZoom() - camera.zoom) > 0.001) {
      await instance.zoomTo(camera.zoom, false)
    }
    const current = toPoint(instance.getViewportByCanvas(camera.center))
    const dx = width / 2 - current[0]
    const dy = height / 2 - current[1]
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) {
      await instance.translateBy([dx, dy], false)
    }
  } catch {
    // 视口尚未就绪时保持现状，由下一次 resize 收敛
  }
}

let lastWindowWidth = typeof window === 'undefined' ? 0 : window.innerWidth
let lastWindowHeight = typeof window === 'undefined' ? 0 : window.innerHeight
let reflowFitTimer: number | null = null

/** 横竖屏/窗口尺寸变化后的收敛 fit：等重排与动画稳定，再补两次 fit（防止在布局中间态 fit 错）。 */
function scheduleReflowFit(): void {
  if (reflowFitTimer !== null) window.clearTimeout(reflowFitTimer)
  reflowFitTimer = window.setTimeout(() => {
    reflowFitTimer = null
    if (state.mode === 'overview') void fitOverview()
    else void fitCanvas()
    reflowFitTimer = window.setTimeout(() => {
      reflowFitTimer = null
      if (state.mode === 'overview') void fitOverview()
      else void fitCanvas()
    }, 1200)
  }, 1600)
}

function applyCanvasResize(): void {
  if (deactivated) return
  const instance = graphRef.value
  const element = canvasRef.value
  if (!instance || !element) return
  // 隐藏或离屏时容器宽高为 0，直接忽略，避免 clamp 到 320x320 破坏视口与相机坐标
  if (element.clientWidth <= 0 || element.clientHeight <= 0) return
  const width = Math.max(320, element.clientWidth)
  const height = Math.max(320, element.clientHeight)
  // 窗口级变化（手机横竖屏、浏览器缩放）：需要重排布局；面板折叠只恢复相机
  const windowWidth = typeof window === 'undefined' ? width : window.innerWidth
  const windowHeight = typeof window === 'undefined' ? height : window.innerHeight
  const compactChanged = (windowWidth < 700) !== (lastWindowWidth < 700)
  const windowChanged = Math.abs(windowWidth - lastWindowWidth) > 80 || Math.abs(windowHeight - lastWindowHeight) > 80
  lastWindowWidth = windowWidth
  lastWindowHeight = windowHeight
  if (width === viewportWidth && height === viewportHeight) return
  const camera = captureCamera()
  try {
    instance.resize(width, height)
  } catch {
    return
  }
  viewportWidth = width
  viewportHeight = height
  scheduleOrbitRedraw()
  // 横竖屏/窗口尺寸跨过 700px 紧凑阈值或大幅变化时，布局与 fit 假设已经失效：重排并重新 fit
  const needsReflow = (compactChanged || windowChanged) && state.nodes.length > 0
  // 普通面板折叠只恢复相机（不 fitView / 不重排布局），缩放倍率与观察中心不变；
  // 需要重排时不恢复旧相机，避免 restoreCamera 的异步平移和随后的 fit 互相覆盖
  if (camera && !needsReflow) void restoreCamera(camera, width, height)
  if (needsReflow) {
    scheduleSync()
    scheduleReflowFit()
  }
}

let resizeFrame: number | null = null
let resizeSettleTimer: number | null = null

/**
 * 面板折叠/窗口 resize 时 ResizeObserver 会连续触发：
 * rAF 合并为每帧最多一次，跟随 CSS 过渡平滑扩缩；
 * 尾部 120ms 再补一次，保证过渡结束后的最终尺寸生效。
 */
function scheduleCanvasResize(): void {
  if (deactivated) return
  if (resizeSettleTimer !== null) window.clearTimeout(resizeSettleTimer)
  resizeSettleTimer = window.setTimeout(() => {
    resizeSettleTimer = null
    applyCanvasResize()
  }, 120)
  if (resizeFrame !== null) return
  resizeFrame = window.requestAnimationFrame(() => {
    resizeFrame = null
    applyCanvasResize()
  })
}

/* ---------------- 画布手势：单指平移 / 双指缩放 / 滚轮缩放 ---------------- */

interface PanGestureState {
  pointerId: number
  lastX: number
  lastY: number
  dx: number
  dy: number
}

interface PinchGestureState {
  startDistance: number
  startZoom: number
  /** 双指中点对应的图坐标：缩放时让这块内容始终跟着手指走 */
  anchor: [number, number]
}

const activePointers = new Map<number, { x: number; y: number }>()
let panGesture: PanGestureState | null = null
let pinchGesture: PinchGestureState | null = null
let pinchMoved = false
let suppressCanvasClick = false
let suppressCanvasClickTimer: number | null = null

/** 画布缩放范围（与 createGraph 的 zoomRange 保持一致）。 */
function zoomRange(): [number, number] {
  try {
    const range = graphRef.value?.getZoomRange?.()
    if (Array.isArray(range) && range.length === 2) {
      return [Number(range[0]) || 0.12, Number(range[1]) || 2.8]
    }
  } catch {
    // 视口未就绪时回退默认范围
  }
  return [0.12, 2.8]
}

function clampZoomValue(value: number): number {
  const [min, max] = zoomRange()
  return Math.min(max, Math.max(min, value))
}



/** 缩放后延迟重估标签 LOD（大图缩小时隐藏节点名，放大恢复）。 */
function scheduleLabelLodAfterZoom(): void {
  if (lodWheelTimer !== null) window.clearTimeout(lodWheelTimer)
  lodWheelTimer = window.setTimeout(() => {
    lodWheelTimer = null
    applyLabelLod()
  }, 180)
}

function markCanvasClickSuppressed(): void {
  suppressCanvasClick = true
  if (suppressCanvasClickTimer !== null) window.clearTimeout(suppressCanvasClickTimer)
  suppressCanvasClickTimer = window.setTimeout(() => {
    suppressCanvasClick = false
    suppressCanvasClickTimer = null
  }, 500)
}

/** 以视口坐标为中心按比例缩放；origin 为相对画布左上角的 CSS 像素。 */
function zoomAtViewport(factor: number, viewportX: number, viewportY: number): void {
  const instance = graphRef.value
  if (!instance || !Number.isFinite(factor) || factor <= 0) return
  let current = 1
  try {
    current = instance.getZoom()
  } catch {
    return
  }
  const next = clampZoomValue(current * factor)
  if (Math.abs(next - current) < 0.0008) return
  try {
    void instance.zoomTo(next, false, [viewportX, viewportY])
    scheduleLabelLodAfterZoom()
    scheduleOrbitRedraw()
  } catch {
    // 视口尚未就绪时忽略，下一次手势再补
  }
}

/** 工具栏/悬浮按钮的步进缩放（手机没有滚轮时的兜底）。 */
function zoomByStep(factor: number): void {
  const { width, height } = canvasSize()
  zoomAtViewport(factor, width / 2, height / 2)
}

let wheelZoomRaf: number | null = null
let pendingWheelFactor = 1
let pendingWheelX = 0
let pendingWheelY = 0

function onStageWheel(event: WheelEvent): void {
  if (!graphRef.value) return
  // embedded 默认不接管普通滚轮（把滚动交还页面）；Ctrl/⌘ 或显式 wheelZoom 才缩放。
  const allowZoom =
    props.wheelZoom === true ||
    (props.wheelZoom !== false && props.mode === 'full') ||
    event.ctrlKey ||
    event.metaKey
  if (!allowZoom) return
  event.preventDefault()
  const rect = g6Stage.value?.getBoundingClientRect()
  if (!rect) return
  const unit = event.deltaMode === 1 ? 0.05 : event.deltaMode === 2 ? 1 : 0.0015
  pendingWheelFactor *= Math.exp(-event.deltaY * unit)
  pendingWheelX = event.clientX - rect.left
  pendingWheelY = event.clientY - rect.top
  if (wheelZoomRaf !== null) return
  wheelZoomRaf = window.requestAnimationFrame(() => {
    wheelZoomRaf = null
    const factor = pendingWheelFactor
    pendingWheelFactor = 1
    zoomAtViewport(factor, pendingWheelX, pendingWheelY)
  })
}

function stageLocalPoint(event: PointerEvent): { x: number; y: number } | null {
  const rect = g6Stage.value?.getBoundingClientRect()
  if (!rect) return null
  return { x: event.clientX - rect.left, y: event.clientY - rect.top }
}

let corePointerGuard: { id: string; x: number; y: number; moved: boolean } | null = null

/** 屏幕坐标命中 0级奇点（Core）？用于在捕获阶段拦掉拖拽/平移，保证奇点绝对不动。 */
function hitCoreAt(clientX: number, clientY: number): string | null {
  const instance = graphRef.value
  const core = state.nodes.find((node) => node.label === 'Core' || nodeRank(node) === 0)
  if (!instance || !core) return null
  try {
    const position = instance.getElementPosition(core.id)
    if (!position) return null
    const client = toPoint(instance.getClientByCanvas(position))
    const zoom = Number(instance.getZoom()) || 1
    const radius = (nodeRadius(core, state.edges) + 12) * zoom + 8
    return Math.hypot(client[0] - clientX, client[1] - clientY) <= radius ? core.id : null
  } catch {
    return null
  }
}

function onCorePointerDownCapture(event: PointerEvent): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const id = hitCoreAt(event.clientX, event.clientY)
  if (!id) return
  corePointerGuard = { id, x: event.clientX, y: event.clientY, moved: false }
  // 捕获阶段拦下：G6 drag-element、画布平移、节点点击都不会收到这次 pointerdown
  event.stopImmediatePropagation()
  event.preventDefault()
}

function onCorePointerMoveCapture(event: PointerEvent): void {
  if (!corePointerGuard) return
  if (Math.hypot(event.clientX - corePointerGuard.x, event.clientY - corePointerGuard.y) > 3) {
    corePointerGuard.moved = true
  }
}

function onCorePointerUpCapture(event: PointerEvent): void {
  const guard = corePointerGuard
  if (!guard) return
  corePointerGuard = null
  event.stopImmediatePropagation()
  event.preventDefault()
  // 只是点一下奇点：补一次选中，仍可弹出预览卡
  if (!guard.moved) void state.selectNode(guard.id)
}

function startPinchGesture(): void {
  const instance = graphRef.value
  if (!instance || activePointers.size < 2) return
  const [first, second] = [...activePointers.values()]
  const distance = Math.hypot(first.x - second.x, first.y - second.y)
  if (distance < 8) return
  const midX = (first.x + second.x) / 2
  const midY = (first.y + second.y) / 2
  try {
    pinchGesture = {
      startDistance: distance,
      startZoom: instance.getZoom(),
      anchor: toPoint(instance.getCanvasByViewport([midX, midY]))
    }
    pinchMoved = false
    panGesture = null
  } catch {
    pinchGesture = null
  }
}

function onStagePointerDown(event: PointerEvent): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const point = stageLocalPoint(event)
  if (!point) return
  activePointers.set(event.pointerId, point)
  if (activePointers.size === 1) {
    panGesture = { pointerId: event.pointerId, lastX: event.clientX, lastY: event.clientY, dx: 0, dy: 0 }
    pinchGesture = null
  } else if (activePointers.size === 2) {
    startPinchGesture()
  }
}

function onWindowPointerMove(event: PointerEvent): void {
  if (!activePointers.has(event.pointerId)) return
  const point = stageLocalPoint(event)
  if (!point) return
  activePointers.set(event.pointerId, point)
  if (pinchGesture && activePointers.size >= 2) {
    const instance = graphRef.value
    if (!instance) return
    const [first, second] = [...activePointers.values()]
    const distance = Math.hypot(first.x - second.x, first.y - second.y)
    if (distance < 1) return
    const midX = (first.x + second.x) / 2
    const midY = (first.y + second.y) / 2
    const targetZoom = clampZoomValue(pinchGesture.startZoom * (distance / pinchGesture.startDistance))
    try {
      const currentZoom = instance.getZoom()
      const anchorViewport = toPoint(instance.getViewportByCanvas(pinchGesture.anchor))
      if (Math.abs(targetZoom - currentZoom) < 0.0005) {
        // 只挪双指中点（不缩放）：内容跟着手指平移
        const dx = midX - anchorViewport[0]
        const dy = midY - anchorViewport[1]
        if (Math.abs(dx) > 0.4 || Math.abs(dy) > 0.4) void instance.translateBy([dx, dy], false)
      } else {
        // 一次 transform 完成「缩放 + 让 anchor 落在双指中点」，避免 zoomTo/translateBy 两次异步调用互相穿插抖动。
        // 解 origin + (anchorViewport - origin) * ratio = mid，得 origin = (anchorViewport * ratio - mid) / (ratio - 1)
        const ratio = targetZoom / currentZoom
        const originX = (anchorViewport[0] * ratio - midX) / (ratio - 1)
        const originY = (anchorViewport[1] * ratio - midY) / (ratio - 1)
        void instance.zoomTo(targetZoom, false, [originX, originY])
      }
      pinchMoved = true
      scheduleLabelLodAfterZoom()
      scheduleOrbitRedraw()
    } catch {
      // 手势过程中视口抖动忽略
    }
    return
  }
  const pan = panGesture
  // 节点拖拽/建关系优先，避免「拖节点时画布同时平移」
  if (!pan || pan.pointerId !== event.pointerId || dragging || state.pendingRelationFrom) return
  const dx = event.clientX - pan.lastX
  const dy = event.clientY - pan.lastY
  if (dx === 0 && dy === 0) return
  pan.lastX = event.clientX
  pan.lastY = event.clientY
  pan.dx += dx
  pan.dy += dy
  const instance = graphRef.value
  if (!instance) return
  void instance.translateBy([dx, dy], false)
  scheduleOrbitRedraw()
}

function endPointerGesture(event: PointerEvent): void {
  activePointers.delete(event.pointerId)
  if (activePointers.size < 2) {
    if (pinchGesture && pinchMoved) markCanvasClickSuppressed()
    pinchGesture = null
    pinchMoved = false
  }
  if (activePointers.size === 1) {
    // 双指变单指：剩余手指继续可以平移
    const [pointerId, point] = [...activePointers.entries()][0]
    const rect = g6Stage.value?.getBoundingClientRect()
    panGesture = rect
      ? { pointerId, lastX: rect.left + point.x, lastY: rect.top + point.y, dx: 0, dy: 0 }
      : null
  } else if (activePointers.size === 0) {
    if (panGesture && (Math.abs(panGesture.dx) > 5 || Math.abs(panGesture.dy) > 5)) markCanvasClickSuppressed()
    panGesture = null
  }
}

let gestureStage: HTMLElement | null = null

function bindGestureListeners(): void {
  gestureStage = g6Stage.value
  if (gestureStage) {
    // passive:false 才能 preventDefault 掉浏览器默认的触控板/滚轮滚动与页面缩放
    gestureStage.addEventListener('wheel', onStageWheel, { passive: false })
    // 捕获阶段先拦 0级奇点：命中后不再触发 G6 拖拽与画布平移
    gestureStage.addEventListener('pointerdown', onCorePointerDownCapture, { capture: true })
    gestureStage.addEventListener('pointerdown', onStagePointerDown)
  }
  window.addEventListener('pointermove', onWindowPointerMove, { passive: true })
  window.addEventListener('pointermove', onCorePointerMoveCapture, { capture: true, passive: true })
  window.addEventListener('pointerup', onCorePointerUpCapture, { capture: true })
  window.addEventListener('pointercancel', onCorePointerUpCapture, { capture: true })
  window.addEventListener('pointerup', endPointerGesture)
  window.addEventListener('pointercancel', endPointerGesture)
}

function unbindGestureListeners(): void {
  if (gestureStage) {
    gestureStage.removeEventListener('wheel', onStageWheel)
    gestureStage.removeEventListener('pointerdown', onCorePointerDownCapture, { capture: true } as EventListenerOptions)
    gestureStage.removeEventListener('pointerdown', onStagePointerDown)
    gestureStage = null
  }
  window.removeEventListener('pointermove', onWindowPointerMove)
  window.removeEventListener('pointermove', onCorePointerMoveCapture, { capture: true } as EventListenerOptions)
  window.removeEventListener('pointerup', onCorePointerUpCapture, { capture: true } as EventListenerOptions)
  window.removeEventListener('pointercancel', onCorePointerUpCapture, { capture: true } as EventListenerOptions)
  window.removeEventListener('pointerup', endPointerGesture)
  window.removeEventListener('pointercancel', endPointerGesture)
  if (suppressCanvasClickTimer !== null) {
    window.clearTimeout(suppressCanvasClickTimer)
    suppressCanvasClickTimer = null
  }
  suppressCanvasClick = false
  activePointers.clear()
  panGesture = null
  pinchGesture = null
}

/* ---------------- 生命周期 / 监听 ---------------- */

let resizeObserver: ResizeObserver | null = null

let lodWheelTimer: number | null = null

onMounted(async () => {
  await nextTick()
  refreshGraphTheme()
  await loadInitialGraph()
  await createGraph()
  exposeDebugApi()
  if (canvasRef.value) {
    resizeObserver = new ResizeObserver(() => {
      if (deactivated) return
      scheduleCanvasResize()
    })
    resizeObserver.observe(canvasRef.value)
  }
  bindGestureListeners()
})

onDeactivated(() => {
  deactivated = true
  hoverTip.value = null
  contextMenu.show = false
  activePointers.clear()
  panGesture = null
  pinchGesture = null
  if (resizeFrame !== null) {
    window.cancelAnimationFrame(resizeFrame)
    resizeFrame = null
  }
  if (resizeSettleTimer !== null) {
    window.clearTimeout(resizeSettleTimer)
    resizeSettleTimer = null
  }
})

onActivated(() => {
  deactivated = false
  void nextTick().then(() => {
    if (deactivated) return
    window.requestAnimationFrame(() => {
      if (deactivated) return
      if (pendingThemeRefresh) {
        pendingThemeRefresh = false
        applyThemeRefresh()
      }
      const element = canvasRef.value
      if (!element) return
      const rawWidth = element.clientWidth
      const rawHeight = element.clientHeight
      if (rawWidth <= 0 || rawHeight <= 0) return
      const nextWidth = Math.max(320, rawWidth)
      const nextHeight = Math.max(320, rawHeight)
      if (nextWidth !== viewportWidth || nextHeight !== viewportHeight) {
        scheduleCanvasResize()
      }
    })
  })
})

onBeforeUnmount(() => {
  if (lodWheelTimer !== null) {
    window.clearTimeout(lodWheelTimer)
    lodWheelTimer = null
  }
  unbindGestureListeners()
  if (focusFitTimer !== null) {
    window.clearTimeout(focusFitTimer)
    focusFitTimer = null
  }
  if (orbitRedrawRaf !== null) {
    window.cancelAnimationFrame(orbitRedrawRaf)
    orbitRedrawRaf = null
  }
  if (elementStyleRaf !== null) {
    window.cancelAnimationFrame(elementStyleRaf)
    elementStyleRaf = null
  }
  if (wheelZoomRaf !== null) {
    window.cancelAnimationFrame(wheelZoomRaf)
    wheelZoomRaf = null
  }
  if (overviewFitTimer !== null) {
    window.clearTimeout(overviewFitTimer)
    overviewFitTimer = null
  }
  if (syncTimer !== null) window.clearTimeout(syncTimer)
  if (resizeFrame !== null) {
    window.cancelAnimationFrame(resizeFrame)
    resizeFrame = null
  }
  if (resizeSettleTimer !== null) {
    window.clearTimeout(resizeSettleTimer)
    resizeSettleTimer = null
  }
  if (resizeObserver) {
    resizeObserver.disconnect()
    resizeObserver = null
  }
  if (graphRef.value) {
    graphRef.value.destroy()
    graphRef.value = null
  }
})

watch(
  [
    () => state.nodes,
    () => state.edges,
    () => state.mode,
    () => state.focusId,
    () => layoutMode.value,
    () => state.visibleLabels.slice(),
    () => (props.labels || []).join(',')
  ],
  () => scheduleSync()
)

watch(
  () => state.selectedId,
  () => {
    scheduleElementStates()
  }
)

watch(
  () => prefs.resolvedTheme,
  () => {
    if (deactivated) {
      pendingThemeRefresh = true
      return
    }
    applyThemeRefresh()
  }
)

watch(
  [() => props.focus, () => props.depth],
  async ([focus, depth]) => {
    const nextFocus = focus || ''
    if (nextFocus === lastAppliedFocus && depth === lastAppliedDepth) return
    lastAppliedFocus = nextFocus
    lastAppliedDepth = depth
    refreshGraphTheme()
    if (!nextFocus) {
      if (props.mode === 'full') await state.loadOverview(true)
      return
    }
    state.setExpandDepth(depth)
    await state.focusNode(nextFocus, depth)
  }
)

watch(
  () => [state.status, state.nodes.length] as const,
  ([status, count]) => {
    if (status === 'ready') emit('loaded', count)
  }
)

watch(
  () => state.status,
  () => {
    if (state.status === 'error') renderError.value = state.error
  }
)

/** 类型色（模板图例点 / 预览卡色条；随主题切换）。 */
function labelColor(label: Label): string {
  return graphTheme.type[label]
}
</script>

<template>
  <main
    ref="canvasRef"
    class="graph-canvas g6-canvas"
    :class="'graph-canvas--' + props.mode"
    :style="{ height: props.height }"
    aria-label="知识图谱画布"
    @contextmenu.prevent="onDomContextMenu"
  >
    <canvas ref="orbitCanvasRef" class="orbit-bg-canvas" aria-hidden="true" />
    <div ref="g6Stage" class="g6-stage" />
    <div v-if="hoverTip" class="node-hover-tip" :style="{ left: hoverTip.x + 'px', top: hoverTip.y + 'px' }">
      {{ hoverTip.name }}
    </div>

    <div v-if="props.showToolbar !== false" class="canvas-toolbar-wrap">
      <div class="canvas-toolbar">
        <button
          v-if="props.mode === 'full' && state.mode === 'graph'"
          type="button"
          class="toolbar-btn"
          title="回到总览"
          @click="backToOverview"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true">
            <path d="M3 8a5 5 0 1 0 1.6-3.7M3 3v3h3" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          总览
        </button>

        <template v-if="props.mode === 'full' && state.mode === 'overview'">
          <span class="toolbar-sep" aria-hidden="true" />
          <div class="filter-toggle" role="group" aria-label="时空滤镜（仅总览）">
            <button
              type="button"
              class="filter-btn"
              :class="{ 'is-active': state.overviewFilter === 'active' }"
              :disabled="state.mode !== 'overview'"
              title="只看现役（默认）：隐藏已归档，离线故障设备仍显示并带警示环"
              @click="setOverviewFilter('active')"
            >现役</button>
            <button
              type="button"
              class="filter-btn"
              :class="{ 'is-active': state.overviewFilter === 'all' }"
              :disabled="state.mode !== 'overview'"
              title="全量：现役 + 归档同屏，归档节点用虚线外圈与「归档」徽标区分"
              @click="setOverviewFilter('all')"
            >全量</button>
            <button
              type="button"
              class="filter-btn"
              :class="{ 'is-active': state.overviewFilter === 'archived' }"
              :disabled="state.mode !== 'overview'"
              title="已归档：只展示退役设备与归档项目"
              @click="setOverviewFilter('archived')"
            >已归档</button>
          </div>

          <span class="toolbar-sep" aria-hidden="true" />
          <div class="rank-toggle" role="group" aria-label="星级展开（仅总览）">
            <button
              type="button"
              class="rank-btn"
              :class="{ 'is-active': state.maxRank === 2 }"
              :disabled="state.mode !== 'overview'"
              title="行星骨架（默认）：0级奇点 + 1级恒星 + 2级行星，约 25 个节点"
              @click="setMaxRank(2)"
            >行星</button>
            <button
              type="button"
              class="rank-btn"
              :class="{ 'is-active': state.maxRank === 3 }"
              :disabled="state.mode !== 'overview'"
              title="展开所有 3级卫星服务"
              @click="setMaxRank(3)"
            >+卫星</button>
            <button
              type="button"
              class="rank-btn"
              :class="{ 'is-active': state.maxRank === 4 }"
              :disabled="state.mode !== 'overview'"
              title="展开所有 4级陨石故障"
              @click="setMaxRank(4)"
            >+陨石</button>
          </div>
        </template>

        <template v-if="state.mode === 'graph'">
          <span class="toolbar-sep" aria-hidden="true" />
          <div class="depth-toggle" role="group" aria-label="展开深度">
          <button type="button" class="depth-btn" :class="{ 'is-active': state.expandDepth === 1 }" title="展开 1 跳（直接邻居）" @click="setExpandDepth(1)">1 跳</button>
          <button type="button" class="depth-btn" :class="{ 'is-active': state.expandDepth === 2 }" title="展开 2 跳" @click="setExpandDepth(2)">2 跳</button>
          <button v-if="props.mode === 'full'" type="button" class="depth-btn" :class="{ 'is-active': state.expandDepth === 3 }" title="展开 3 跳" @click="setExpandDepth(3)">3 跳</button>
          <button v-if="props.mode === 'full'" type="button" class="depth-btn" :class="{ 'is-active': state.expandDepth === 'all' }" title="展开全部关联子图（节点上限 300，超出自动截断）" @click="setExpandDepth('all')">全部</button>
          </div>
        </template>

        <template v-if="props.mode === 'full'">
          <template v-if="state.mode === 'graph'">
            <span class="toolbar-sep" aria-hidden="true" />
            <div class="layout-toggle" role="group" aria-label="布局">
              <button type="button" class="layout-btn" :class="{ 'is-active': layoutMode === 'force' }" title="力导向星系（默认）" @click="setLayout('force')">力导向</button>
              <button type="button" class="layout-btn" :class="{ 'is-active': layoutMode === 'combo' }" title="按 Server 分组（双击折叠/展开）" @click="setLayout('combo')">Combo</button>
            </div>
          </template>

          <span class="toolbar-sep" aria-hidden="true" />
          <div class="label-filters" role="group" aria-label="类型筛选">
            <button
              v-for="label in NAV_LABELS"
              :key="label"
              type="button"
              class="filter-chip"
              :class="{ 'is-off': !state.visibleLabels.includes(label) }"
              :title="'显示/隐藏 ' + label"
              @click="state.toggleLabel(label)"
            >
              <span class="filter-dot" :style="{ background: labelColor(label) }" aria-hidden="true" />
              <span class="filter-label">{{ label }}</span>
            </button>
          </div>
          <span class="toolbar-sep" aria-hidden="true" />
        </template>

        <button type="button" class="toolbar-btn" title="适配视图（全图 fitView）" @click="fitCanvas()">适配</button>
        <button type="button" class="toolbar-btn toolbar-btn--icon" title="缩小（也可滚轮 / 双指）" @click="zoomByStep(0.8)">−</button>
        <button type="button" class="toolbar-btn toolbar-btn--icon" title="放大（也可滚轮 / 双指）" @click="zoomByStep(1.25)">＋</button>

        <span class="toolbar-sep" aria-hidden="true" />
        <span class="toolbar-status" :title="'当前画布：' + nodeCountText">
          {{ nodeCountText }}
          <em
            v-if="state.truncated"
            class="status-truncated"
            :title="omittedSummary ? '因节点上限省略：' + omittedSummary : '节点数量超过后端上限'"
          >
            · 已截断{{ omittedSummary ? '（' + omittedSummary + '）' : '' }}
          </em>
        </span>
      </div>
    </div>

    <div v-if="state.status === 'loading' && state.nodes.length === 0" class="canvas-state">
      <span class="ink-spinner" aria-hidden="true" />
      <p>正在读取图谱…</p>
    </div>
    <div v-else-if="state.status === 'error' || renderError" class="canvas-state canvas-state--error">
      <p>{{ renderError || state.error }}</p>
      <button type="button" class="state-retry" @click="retry">重试</button>
    </div>
    <p class="canvas-hint">
      <template v-if="props.mode === 'embedded'">单击节点打开档案页 · 拖拽调整 · 缩放见工具栏</template>
      <template v-else-if="state.mode === 'overview'">五级天体总览 · 单击看预览与展开 / 双击聚焦 2 跳 / 右键可调星级或钉住位置</template>
      <template v-else>
        点击节点看预览 · 拖拽调整 · 悬停聚焦 1 跳 · 深度 1/2/3 跳或全部 · 右键节点/空白 · 滚轮/双指缩放
        <span v-if="labelLodHidden" class="hint-lod">· 节点名已隐藏，放大查看</span>
      </template>
    </p>
    <p class="canvas-ver">v4.0 · G6 5.1</p>

    <div v-if="selectedEdge" class="edge-bar" role="status">
      <span class="edge-bar-type">{{ edgeLabelText(selectedEdge) }}</span>
      <span v-if="selectedEdge.derived" class="edge-bar-badge">聚合</span>
      <span class="edge-bar-nodes">{{ selectedEdge.source }} → {{ selectedEdge.target }}</span>
      <span v-if="selectedEdge.derived" class="edge-bar-note">推导关系 · 仅展示</span>
      <CopyButton v-else :value="selectedEdge.id" label="复制 ID" size="tiny" />
      <button type="button" class="edge-bar-close" title="取消选中" @click="selectedEdge = null; applyElementStates()">×</button>
    </div>

    <!-- full 模式：单击节点后的预览卡（embedded 单击直接跳档案页，不显示） -->
    <div
      v-if="props.mode === 'full' && state.selectedId && state.detailStatus === 'ready' && state.detail"
      class="preview-card"
    >
      <header class="preview-head">
        <span class="preview-type" :style="{ background: labelColor(state.detail.node.label) }" aria-hidden="true" />
        <strong class="preview-name">{{ state.detail.node.name }}</strong>
        <StatusBadge v-if="state.detail.node.status" :status="state.detail.node.status" size="sm" />
        <button type="button" class="preview-close" title="关闭预览" @click="state.clearSelection(); applyElementStates()">×</button>
      </header>
      <p v-if="state.detail.node.key" class="preview-key">{{ state.detail.node.key }}</p>
      <p class="preview-sub">
      {{ LABEL_ZH[state.detail.node.label] }} · {{ rankLabel(previewRank, state.detail.node.label) }}
        <span v-if="previewPinned" class="preview-pin">📌 已固定位置</span>
      </p>
      <p class="preview-sub preview-sub--meta">
        {{ state.detail.relations.length }} 条关系
        <span v-if="previewChildCount > 0"> · {{ previewChildCount }} 个直属下级</span>
      </p>
      <div
        v-if="previewIssueTotal > 0"
        class="preview-issue"
        :class="{ 'is-open': previewIssueOpen > 0 }"
      >
        <span class="preview-issue-text">
          <template v-if="previewIssueOpen > 0">⚠ {{ previewIssueOpen }} 个未解决故障（共 {{ previewIssueTotal }}）</template>
          <template v-else>{{ previewIssueTotal }} 条历史已解决故障</template>
        </span>
        <button type="button" class="preview-issue-btn" @click="expandSelectedIssues">展开故障</button>
      </div>
      <div class="preview-actions">
        <button type="button" class="preview-btn preview-btn--primary" @click="focusSelectedNode">聚焦子图</button>
        <button type="button" class="preview-btn" @click="openEntityPage(state.detail.node.id)">打开档案</button>
        <button type="button" class="preview-btn" @click="openEntityEdit(state.detail.node.id)">编辑</button>
        <CopyButton :value="state.detail.node.id" label="复制 ID" size="tiny" />
      </div>
    </div>

    <ContextMenu
      :show="contextMenu.show"
      :x="contextMenu.x"
      :y="contextMenu.y"
      :items="contextMenu.items"
      @select="onContextSelect"
      @close="contextMenu.show = false"
    />
  </main>
</template>

<style scoped>
/* ===== 旧画布/工具栏视觉（保留牛皮纸风格） ===== */

.graph-canvas {
  /* 工具栏最大宽度 = 画布可视宽 - 面板边距（折叠时 --wb-rail-w/--wb-drawer-w 会变为 0） */
  /* 左侧为画布左上角折叠把手预留 46px（把手 left:12px），右侧保留 64px 避让右把手 */
  --toolbar-max: calc(100vw - var(--wb-rail-w, var(--rail-w)) - var(--wb-drawer-w, var(--drawer-w)) - 110px);
  position: relative;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: radial-gradient(
      120% 90% at 30% 6%,
      color-mix(in srgb, var(--surface) 95%, transparent),
      color-mix(in srgb, var(--surface-2) 0%, transparent) 62%
    ),
    var(--paper);
}

/* 画布四周暖暗角：只压边缘，不牺牲中心阅读清晰度 */
.graph-canvas::after {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 3;
  pointer-events: none;
  background: var(--paper-vignette);
  box-shadow: inset 0 0 90px color-mix(in srgb, var(--accent-deep) 10%, transparent);
}

.kg-flow {
  width: 100%;
  height: 100%;
}

/* ---------------- 工具栏 ---------------- */
.canvas-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  row-gap: 3px;
  max-width: var(--toolbar-max);
  padding: 5px 7px;
  background: color-mix(in srgb, var(--surface) 96%, transparent);
  border: 1.5px solid color-mix(in srgb, var(--text) 42%, transparent);
  border-radius: 12px;
  box-shadow: var(--shadow-hard-sm);
  backdrop-filter: blur(2px);
}

.toolbar-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
  height: 26px;
  padding: 0 8px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--ink-2);
  font-size: 11.5px;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition: background var(--dur) var(--ease-out), color var(--dur) var(--ease-out);
}

.toolbar-btn svg {
  width: 13px;
  height: 13px;
}

.toolbar-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--text) 6%, transparent);
  color: var(--ink);
}

.toolbar-btn.is-on {
  border-color: color-mix(in srgb, var(--accent-deep) 55%, transparent);
  background: color-mix(in srgb, var(--accent) 18%, transparent);
  color: var(--ink);
  font-weight: 600;
}

.toolbar-btn--accent {
  border-color: color-mix(in srgb, var(--accent-deep) 45%, transparent);
  background: color-mix(in srgb, var(--accent) 16%, transparent);
  color: var(--ink);
  font-weight: 600;
}

.toolbar-btn:disabled {
  color: var(--ink-3);
  cursor: default;
  opacity: 0.6;
}

.toolbar-sep {
  width: 1px;
  height: 16px;
  flex: 0 0 auto;
  background: var(--line-soft);
}

.depth-toggle {
  display: inline-flex;
  flex: 0 0 auto;
  padding: 1px;
  border: 1px solid var(--line-soft);
  border-radius: 7px;
  background: color-mix(in srgb, var(--surface-2) 60%, transparent);
}

.depth-btn {
  height: 22px;
  padding: 0 7px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  cursor: pointer;
}

.depth-btn.is-active {
  background: var(--card);
  color: var(--ink);
  box-shadow: 0 1px 0 color-mix(in srgb, var(--text) 12%, transparent);
}

.filter-toggle {
  display: inline-flex;
  flex: 0 0 auto;
  padding: 1px;
  border: 1px solid var(--line-soft);
  border-radius: 7px;
  background: color-mix(in srgb, var(--surface-2) 60%, transparent);
}

.filter-btn {
  height: 22px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  cursor: pointer;
}

.filter-btn.is-active {
  background: var(--card);
  color: var(--ink);
  box-shadow: 0 1px 0 color-mix(in srgb, var(--text) 12%, transparent);
}

.filter-btn:disabled {
  opacity: 0.4;
  cursor: default;
}

.rank-toggle {
  display: inline-flex;
  flex: 0 0 auto;
  padding: 1px;
  border: 1px solid var(--line-soft);
  border-radius: 7px;
  background: color-mix(in srgb, var(--surface-2) 60%, transparent);
}

.rank-btn {
  height: 22px;
  padding: 0 7px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  cursor: pointer;
}

.rank-btn.is-active {
  background: var(--card);
  color: var(--ink);
  box-shadow: 0 1px 0 color-mix(in srgb, var(--text) 12%, transparent);
}

.rank-btn:disabled {
  opacity: 0.4;
  cursor: default;
}

.layout-toggle {
  display: inline-flex;
  flex: 0 0 auto;
  padding: 1px;
  border: 1px solid var(--line-soft);
  border-radius: 7px;
  background: color-mix(in srgb, var(--surface-2) 60%, transparent);
}

.layout-btn {
  height: 22px;
  padding: 0 7px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  cursor: pointer;
}

.layout-btn.is-active {
  background: var(--card);
  color: var(--ink);
  box-shadow: 0 1px 0 color-mix(in srgb, var(--text) 14%, transparent);
}

.layout-btn:disabled {
  opacity: 0.4;
  cursor: default;
}

.label-filters {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex: 0 0 auto;
}

.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 6px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font-size: 10.5px;
  cursor: pointer;
  transition: opacity var(--dur) var(--ease-out), background var(--dur) var(--ease-out);
}

.filter-chip:hover {
  background: color-mix(in srgb, var(--text) 6%, transparent);
}

.filter-chip.is-off {
  opacity: 0.38;
  text-decoration: line-through;
}

.filter-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

/* ---------------- 状态 / 提示 ---------------- */
.toolbar-status {
  flex: 0 0 auto;
  padding: 0 4px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.02em;
  color: var(--ink-3);
  white-space: nowrap;
}

.status-truncated {
  margin-left: 2px;
  font-style: normal;
  color: var(--c-issue);
}

.canvas-ver {
  display: none;
  position: absolute;
  right: 12px;
  bottom: calc(12px + env(safe-area-inset-bottom, 0px));
  z-index: 4;
  padding: 2px 7px;
  border: 1px solid var(--line-soft);
  border-radius: 999px;
  background: color-mix(in srgb, var(--surface) 85%, transparent);
  font-family: var(--font-mono);
  font-size: 9px;
  letter-spacing: 0.04em;
  color: var(--ink-3);
  pointer-events: none;
}

.edge-bar {
  position: absolute;
  left: 50%;
  bottom: 54px;
  z-index: 6;
  display: flex;
  align-items: center;
  gap: 9px;
  max-width: calc(100% - 32px);
  padding: 7px 10px;
  transform: translateX(-50%);
  border: 1.5px solid var(--line);
  border-radius: 10px;
  background: var(--card);
  box-shadow: var(--shadow-hard-sm);
  font-size: 11.5px;
  color: var(--ink-2);
}

.edge-bar-type {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--ink);
}

.edge-bar-nodes {
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 9px;
  color: var(--ink-3);
}

.edge-bar-badge {
  padding: 1px 5px;
  border: 1px solid color-mix(in srgb, var(--rel-deployed-on) 55%, transparent);
  border-radius: 999px;
  background: color-mix(in srgb, var(--rel-deployed-on) 12%, transparent);
  color: var(--rel-label-deployed-on);
  font-size: 9.5px;
}

.edge-bar-note {
  font-size: 10px;
  color: var(--ink-3);
}

.edge-bar-btn {
  height: 25px;
  padding: 0 9px;
  border: 1px solid color-mix(in srgb, var(--danger) 55%, transparent);
  border-radius: 6px;
  background: color-mix(in srgb, var(--danger) 12%, transparent);
  color: var(--danger);
  font-size: 11px;
  cursor: pointer;
}

.edge-bar-close {
  width: 20px;
  height: 20px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--ink-3);
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
}

.hint-lod {
  color: var(--amber-deep);
}

.canvas-hint {
  padding: 3px 10px;
  border: 1px solid var(--line-soft);
  border-radius: 999px;
  background: color-mix(in srgb, var(--surface) 82%, transparent);
  font-size: 10.5px;
  letter-spacing: 0.03em;
  color: var(--ink-3);
  white-space: nowrap;
}

/* ---------------- 加载/错误态 ---------------- */
.canvas-state {
  position: absolute;
  inset: 0;
  z-index: 6;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 24px;
  text-align: center;
  background: color-mix(in srgb, var(--surface-2) 74%, transparent);
  backdrop-filter: blur(1px);
}

.canvas-state p {
  font-size: 12.5px;
  color: var(--ink-2);
}

.canvas-state--error .state-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--c-issue);
}

.state-msg {
  max-width: 360px;
  color: var(--ink-3) !important;
}

.state-retry {
  height: 30px;
  padding: 0 14px;
  border: 1px solid var(--line-mid);
  border-radius: 8px;
  background: var(--card);
  color: var(--ink);
  font-size: 12px;
  cursor: pointer;
}

.state-retry:hover {
  border-color: var(--amber-deep);
}

.ink-spinner {
  width: 22px;
  height: 22px;
  border: 2px solid color-mix(in srgb, var(--text) 18%, transparent);
  border-top-color: var(--amber-deep);
  border-radius: 50%;
  animation: ink-spin 0.9s linear infinite;
}

@keyframes ink-spin {
  to {
    transform: rotate(360deg);
  }
}

.canvas-toast {
  position: absolute;
  top: 64px;
  left: 50%;
  z-index: 7;
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: min(560px, calc(100% - 32px));
  padding: 8px 12px;
  transform: translateX(-50%);
  border: 1px dashed color-mix(in srgb, var(--danger) 50%, transparent);
  border-radius: 8px;
  background: color-mix(in srgb, var(--surface) 97%, transparent);
  box-shadow: var(--shadow-paper);
  font-size: 12px;
  color: var(--danger);
}

.toast-close {
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
}

.only-mobile {
  display: none;
}

:deep(.vue-flow__edge.kg-edge--selected .vue-flow__edge-path) {
  stroke: var(--amber-deep) !important;
  stroke-width: 2.6px !important;
  opacity: 1 !important;
}

/* Vue Flow 控件面板层级低于覆盖层 */
:deep(.vue-flow__panel) {
  z-index: 5;
}

:deep(.vue-flow__controls) {
  display: flex;
  gap: 2px;
  padding: 4px;
  border: 1.5px solid color-mix(in srgb, var(--text) 38%, transparent);
  border-radius: 9px;
  background: color-mix(in srgb, var(--surface) 94%, transparent);
  box-shadow: var(--shadow-hard-sm);
}

:deep(.vue-flow__controls-button) {
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  fill: var(--ink-2);
}

:deep(.vue-flow__controls-button:hover) {
  background: color-mix(in srgb, var(--text) 8%, transparent);
}

@media (max-width: 1023.98px) {
  .graph-canvas {
    --toolbar-max: calc(100vw - 56px);
  }

  .only-mobile {
    display: inline-flex;
  }

  .label-filters {
    max-width: 100%;
  }

  .canvas-hint {
    display: none;
  }

  .canvas-ver {
    display: block;
  }

  .canvas-toast {
    top: auto;
    bottom: calc(48px + env(safe-area-inset-bottom, 0px));
  }
}

@media (max-width: 599.98px) {
  .canvas-toolbar {
    gap: 3px;
    padding: 4px 5px;
  }

  .toolbar-sep {
    display: none;
  }

  .filter-chip {
    padding: 0 5px;
    font-size: 10px;
  }

  .filter-label {
    display: none;
  }
}

/* ===== M4 G6 画布 ===== */
.g6-canvas.graph-canvas {
  position: relative;
  overflow: hidden;
}

.orbit-bg-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  z-index: 0;
  pointer-events: none;
}

.g6-stage {
  position: absolute;
  inset: 0;
  z-index: 1;
  /* 关键：接管触控手势。否则浏览器会把双指当成页面缩放/滚动，pointermove 被取消，
     画布既收不到 pinch 也拖不动（手机端「没法双指缩放」的直接原因）。 */
  touch-action: none;
  overscroll-behavior: contain;
  -webkit-user-select: none;
  user-select: none;
  -webkit-tap-highlight-color: transparent;
}

.g6-stage :deep(canvas) {
  display: block;
  outline: none;
  /* canvas 由 G6 运行时创建、没有 scoped data-v 属性，必须用 :deep 才能命中 */
  touch-action: none;
}

/* 工具栏里的步进缩放按钮（手机没有滚轮时的兜底；滚轮/双指仍是主路径） */
.toolbar-btn--icon {
  padding: 0 7px;
  font-size: 14px;
  font-weight: 700;
  line-height: 1;
  touch-action: manipulation;
}

.canvas-toolbar-wrap {
  position: absolute;
  top: 12px;
  /* #D 让出画布顶部左右角的小方形折叠把手：
     左把手占画布 left 12~39px → 工具栏 left 46px；右把手占画布 right 12~39px → 工具栏 right 64px。
     两侧各留 ≥7px/25px 间隙，任意面板展开/收起态都不相交。 */
  left: 46px;
  right: 64px;
  z-index: 5;
  display: flex;
  pointer-events: none;
}

.canvas-toolbar-wrap .canvas-toolbar {
  pointer-events: auto;
  max-width: 100%;
}

.canvas-state {
  position: absolute;
  inset: 0;
  z-index: 3;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  background: color-mix(in srgb, var(--surface-2) 55%, transparent);
  color: var(--ink-2);
  font-size: 12px;
  pointer-events: none;
}

.canvas-state--error {
  pointer-events: auto;
}

.canvas-state--error p {
  max-width: 380px;
  padding: 8px 12px;
  border: 1px dashed color-mix(in srgb, var(--danger) 55%, transparent);
  border-radius: 8px;
  background: color-mix(in srgb, var(--surface) 90%, transparent);
  color: var(--danger);
  line-height: 1.6;
}

.state-retry {
  height: 28px;
  padding: 0 12px;
  border: 1px solid var(--line-mid);
  border-radius: 7px;
  background: var(--card);
  color: var(--ink);
  font-size: 11.5px;
  cursor: pointer;
}

.overview-tip {
  position: absolute;
  left: 18px;
  bottom: 46px;
  z-index: 2;
  max-width: 300px;
  padding: 7px 11px;
  border: 1px dashed var(--line-mid);
  border-radius: 8px;
  background: color-mix(in srgb, var(--surface) 70%, transparent);
  pointer-events: none;
}

.overview-tip-title {
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.overview-tip-sub {
  margin-top: 2px;
  font-size: 10px;
  color: var(--ink-3);
  line-height: 1.5;
}

.ink-spinner {
  width: 16px;
  height: 16px;
  border: 2px solid color-mix(in srgb, var(--text) 18%, transparent);
  border-top-color: var(--amber-deep);
  border-radius: 50%;
  animation: ink-spin 0.9s linear infinite;
}

@keyframes ink-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 1023.98px) {
  /* #D 移动端 <1024 无顶部角落把手（把手 display:none），保持原有 8px/12px 边距 */
  .canvas-toolbar-wrap {
    left: 8px;
    right: 12px;
  }

  .graph-canvas {
    --toolbar-max: calc(100vw - 56px);
  }
}

@media (max-width: 768px) {
  .canvas-toolbar-wrap {
    top: 8px;
    left: 8px;
    right: 8px;
  }

  .overview-tip {
    display: none;
  }
}
.node-hover-tip {
  position: absolute;
  z-index: 22;
  max-width: 320px;
  padding: 4px 8px;
  border: 1px solid color-mix(in srgb, var(--text-2) 28%, transparent);
  border-radius: 5px;
  background: color-mix(in srgb, var(--surface) 97%, transparent);
  box-shadow: 0 4px 14px color-mix(in srgb, var(--text) 14%, transparent);
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.45;
  pointer-events: none;
  white-space: normal;
  word-break: break-all;
}



/* ===== v3：预览卡（full 模式）与 embedded 适配 ===== */
.preview-card {
  position: absolute;
  bottom: 36px;
  left: 14px;
  z-index: 20;
  width: min(320px, calc(100% - 28px));
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: var(--r-card);
  background: var(--graph-surface-glass-strong);
  box-shadow: var(--shadow-lift);
  backdrop-filter: blur(3px);
}

.preview-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.preview-type {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: 0 0 8px;
}

.preview-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--text);
  font-family: var(--font-serif);
  font-size: 14px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preview-close {
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}

.preview-key {
  margin-top: 4px;
  overflow: hidden;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preview-sub {
  margin-top: 4px;
  color: var(--text-3);
  font-size: 11.5px;
}

.preview-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
}

.preview-btn {
  padding: 4px 12px;
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--text);
  font-size: 12px;
  cursor: pointer;
}

.preview-btn:hover {
  background: var(--surface-2);
}

.preview-btn--primary {
  border-color: var(--accent-deep);
  background: var(--accent);
  color: var(--accent-contrast);
  font-weight: 600;
}

.preview-pin {
  margin-left: 4px;
  color: var(--text-3);
  font-size: 10.5px;
}

.preview-sub--meta {
  color: var(--text-3);
  font-size: 10.5px;
}

.preview-issue {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  padding: 4px 8px;
  border: 1px dashed var(--border-soft);
  border-radius: var(--r-sm);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 11px;
  line-height: 1.5;
}

.preview-issue.is-open {
  border-color: color-mix(in srgb, var(--danger) 45%, transparent);
  background: color-mix(in srgb, var(--danger) 8%, transparent);
  color: var(--danger);
}

.preview-issue-btn {
  flex: 0 0 auto;
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 11px;
  text-decoration: underline;
  cursor: pointer;
}

.graph-canvas--embedded {
  border: 0;
  border-radius: var(--r-card);
  overflow: hidden;
}

.graph-canvas--embedded .canvas-hint {
  opacity: 0.75;
}

.graph-canvas--embedded .canvas-ver {
  display: none;
}
</style>
