import { inject, provide, reactive } from 'vue'
import type { InjectionKey } from 'vue'

import { errorMessage } from '@/api/client'
import { ALL_LABELS } from '@/registry'
import { graphApi } from '@/api/graph'
import type { GraphDataSource } from '@/api/graph'
import { entityApi } from '@/api/entities'
import type {
  AssetItem,
  EntityDetailResponse,
  GEdge,
  GNode,
  Label,
  OverviewCounts,
  RelationItem
} from '@/api/types'

export type LoadStatus = 'idle' | 'loading' | 'ready' | 'error'
export type GraphMode = 'overview' | 'graph'
/** 总览时空滤镜：active=只看现役（默认）/ all=全量 / archived=归档博物馆 */
export type OverviewFilter = 'active' | 'all' | 'archived'
/** 总览最大星级：2=行星骨架（默认，~25节点）/ 3=展开卫星服务 / 4=展开全部陨石故障 */
export type OverviewMaxRank = 2 | 3 | 4
/** 展开深度：1/2/3 跳，或 'all' = 当前节点相关的全部连通子图（后端有节点上限）。 */
export type ExpandDepth = 1 | 2 | 3 | 'all'

export interface NormalizedDetail extends EntityDetailResponse {
  relations: RelationItem[]
  assets: AssetItem[]
}


function normalizeDetail(data: EntityDetailResponse): NormalizedDetail {
  return {
    node: data.node,
    relations: Array.isArray(data.relations) ? data.relations : [],
    assets: Array.isArray(data.assets) ? data.assets : []
  }
}

/**
 * 总览边去重兜底（唯一真源原则的护栏）：
 * 若同一 (source, target) 同时存在 derived（由服务推导的部署边）与 direct（库内直连），
 * 只保留 derived —— 部署事实以服务推导为准，绝不叠画双线。
 * 正常情况下 H6 体检已保证不会出现这种数据；这里是防御性兜底。
 */
function dedupeOverviewEdges(edges: GEdge[]): GEdge[] {
  const derivedPairs = new Set<string>()
  for (const edge of edges) {
    if (edge.derived) derivedPairs.add(edge.source + '|' + edge.target)
  }
  if (derivedPairs.size === 0) return edges
  return edges.filter((edge) => {
    if (edge.derived) return true
    return !derivedPairs.has(edge.source + '|' + edge.target)
  })
}

function mergeUnique<T>(current: T[], incoming: T[] | undefined, keyOf: (item: T) => string): T[] {
  if (!incoming || incoming.length === 0) return current
  const map = new Map(current.map((item) => [keyOf(item), item]))
  for (const item of incoming) {
    if (!map.has(keyOf(item))) map.set(keyOf(item), item)
  }
  return Array.from(map.values())
}

function mergeOmittedByType(current: Record<string, number>, incoming?: Record<string, number>) {
  const out: Record<string, number> = { ...current }
  for (const [label, count] of Object.entries(incoming || {})) {
    out[label] = (out[label] || 0) + Number(count || 0)
  }
  return out
}

/**
 * M2 读图状态（免 pinia，与 session store 同风格）。
 * 三栏组件共享：左轨列表点击 / 搜索 / 画布展开 / 右抽屉详情。
 */
export function createGraphState(api: GraphDataSource) {
  /** 请求序号（实例内闭包，避免两个画布互相覆盖状态） */
  let graphSeq = 0
  let detailSeq = 0

  return reactive({
  // ---- 画布数据 ----
  /** 数据版本：归档/恢复后递增，供左轨等缓存组件失效重载 */
  dataVersion: 0,
  nodes: [] as GNode[],
  edges: [] as GEdge[],
  counts: null as OverviewCounts | null,
  /** 现役口径计数（不含 archived） */
  countsActive: null as OverviewCounts | null,
  /** 总览时空滤镜：现役 / 全量 / 已归档（只在 overview 模式生效，刷新回到 active） */
  overviewFilter: 'active' as OverviewFilter,
  /** 总览展开星级：默认 2（0级奇点+1级恒星+2级行星），可切 3（含卫星）/ 4（含陨石） */
  maxRank: 2 as OverviewMaxRank,
  status: 'idle' as LoadStatus,
  error: '',
  mode: 'overview' as GraphMode,
  focusId: '',
  /** id -> 已展开的最大深度（数字=已展开跳数，'all'=已全部展开；避免重复请求 /api/v2/graph） */
  expandedDepth: {} as Record<string, number | 'all'>,
  truncated: false,
  omittedByType: {} as Record<string, number>,

  // ---- 画布筛选/展开设置 ----
  visibleLabels: [...ALL_LABELS] as Label[],
  expandDepth: 1 as ExpandDepth,

  // ---- 选中与详情 ----
  selectedId: '',
  detail: null as NormalizedDetail | null,
  detailStatus: 'idle' as LoadStatus,
  detailError: '',

  get selectedNode(): GNode | null {
    return this.nodes.find((node) => node.id === this.selectedId) || null
  },

  /** 首屏：按 maxRank 与时空滤镜直出真实天体星图（零假推导边）。 */
  async loadOverview(force = false): Promise<void> {
    if (this.status === 'loading' && !force) return
    if (!force && this.mode === 'overview' && this.nodes.length > 0) return
    const seq = ++graphSeq
    this.status = 'loading'
    this.error = ''
    const includeArchived = this.overviewFilter !== 'active'
    try {
      const data = await api.overview({
        maxRank: this.maxRank,
        includeArchived
      })
      if (seq !== graphSeq) return
      this.nodes = data.nodes || []
      this.edges = dedupeOverviewEdges(data.edges || [])
      this.counts = data.counts || null
      this.countsActive = data.countsActive || null
      this.mode = 'overview'
      this.focusId = ''
      this.expandedDepth = {}
      this.truncated = false
      this.omittedByType = {}
      this.status = 'ready'
      this.clearSelection()
    } catch (error) {
      if (seq !== graphSeq) return
      this.status = 'error'
      this.error = errorMessage(error)
    }
  },

  /** 聚焦某节点：用 /api/v2/graph 替换当前画布（左轨/搜索/关系跳转）。 */
  async focusNode(id: string, depth?: ExpandDepth, labels?: Label[]): Promise<void> {
    if (!id) return
    const targetDepth: ExpandDepth = depth === undefined ? this.expandDepth : depth
    const seq = ++graphSeq
    this.status = 'loading'
    this.error = ''
    try {
      // 聚焦子图始终把 4级 Issue 一并取回；「是否显示」统一交给工具栏 Issue 类型筛选（客户端过滤），
      // 这样去掉「隐故障」开关后，Issue 芯片开关仍然即时生效、不需要重新请求。
      const data = await api.focus(id, targetDepth, { labels, includeIssues: true })
      if (seq !== graphSeq) return
      this.nodes = data.nodes || []
      this.edges = data.edges || []
      this.mode = 'graph'
      this.focusId = data.focus || id
      this.expandedDepth = { [this.focusId]: targetDepth }
      this.truncated = Boolean(data.truncated)
      this.omittedByType = { ...(data.omitted_by_type || {}) }
      this.status = 'ready'
    } catch (error) {
      if (seq !== graphSeq) return
      this.status = 'error'
      this.error = errorMessage(error)
    }
  },

  /** 画布上展开：合并去重（点击 1 跳 / 双击 2 跳）；支持 forceIssues 展开该节点的陨石故障。 */
  async expandNode(id: string, depth: ExpandDepth, forceIssues = false): Promise<void> {
    const reached = this.expandedDepth[id]
    const already =
      !forceIssues &&
      (reached === 'all' ||
        (typeof reached === 'number' && (depth === 'all' ? false : reached >= depth)))
    if (already) {
      // 已展开：仍然更新 focus，让轨道树以它为中心重排（不请求后端）
      this.focusId = id
      return
    }
    const seq = ++graphSeq
    this.status = this.nodes.length > 0 ? 'ready' : 'loading'
    this.error = ''
    try {
      const data = await api.focus(id, depth, { includeIssues: true })
      if (seq !== graphSeq) return
      this.nodes = mergeUnique(this.nodes, data.nodes, (node) => node.id)
      this.edges = mergeUnique(this.edges, data.edges, (edge) => edge.id)
      this.mode = 'graph'
      this.focusId = id
      this.expandedDepth = { ...this.expandedDepth, [id]: depth }
      this.truncated = this.truncated || Boolean(data.truncated)
      this.omittedByType = mergeOmittedByType(this.omittedByType, data.omitted_by_type)
      this.status = 'ready'
    } catch (error) {
      if (seq !== graphSeq) return
      this.status = 'ready'
      this.error = errorMessage(error)
    }
  },

  /** 点选节点 → 拉只读详情（属性 / 关系 / Section）。 */
  async selectNode(id: string): Promise<void> {
    if (!id) return
    if (this.selectedId === id && this.detailStatus === 'ready' && this.detail) return
    this.selectedId = id
    const seq = ++detailSeq
    this.detailStatus = 'loading'
    this.detailError = ''
    this.detail = null
    try {
      const data = await entityApi.detail(id)
      if (seq !== detailSeq || this.selectedId !== id) return
      this.detail = normalizeDetail(data)
      this.detailStatus = 'ready'
    } catch (error) {
      if (seq !== detailSeq || this.selectedId !== id) return
      this.detailStatus = 'error'
      this.detailError = errorMessage(error)
    }
  },

  retryDetail(): void {
    if (!this.selectedId) return
    this.detailStatus = 'idle'
    this.detail = null
    void this.selectNode(this.selectedId)
  },

  clearSelection(): void {
    if (this.detailStatus === 'loading') detailSeq += 1
    this.selectedId = ''
    this.detail = null
    this.detailStatus = 'idle'
    this.detailError = ''
  },

  /** 左轨 / 搜索 / 关系列表统一入口：聚焦画布 + 打开详情。 */
  async openNode(id: string): Promise<void> {
    const onCanvas = this.nodes.some((node) => node.id === id)
    // 总览骨架没有关系边，点树/搜索结果时进入该节点上下文；已在展开图中的节点只高亮
    if (this.mode === 'overview' || !onCanvas) {
      await this.focusNode(id)
    }
    // 已在展开图中：只选中/高亮，不改变当前中心 root（保留完整溯源链路）
    await this.selectNode(id)
  },

  toggleLabel(label: Label): void {
    const has = this.visibleLabels.includes(label)
    if (has && this.visibleLabels.length <= 1) return
    this.visibleLabels = has
      ? this.visibleLabels.filter((item) => item !== label)
      : [...this.visibleLabels, label]
  },

  showAllLabels(): void {
    this.visibleLabels = [...ALL_LABELS]
  },

  setExpandDepth(depth: ExpandDepth): void {
    this.expandDepth = depth
  },

  /** 切换总览最大星级（2=行星骨架 / 3=+卫星 / 4=+陨石）；自动拉取对应深度的真实天体图。 */
  async setMaxRank(rank: OverviewMaxRank): Promise<void> {
    if (this.maxRank === rank && this.mode === 'overview') return
    this.maxRank = rank
    if (this.mode === 'overview') {
      await this.loadOverview(true)
    }
  },

  /** 切换总览时空滤镜；active 与 all/archived 后端 include_archived 口径不同，需重新拉取。 */
  async setOverviewFilter(filter: OverviewFilter): Promise<void> {
    if (this.overviewFilter === filter) return
    const prevArchived = this.overviewFilter !== 'active'
    const nextArchived = filter !== 'active'
    this.overviewFilter = filter
    if (this.mode === 'overview' && prevArchived !== nextArchived) {
      await this.loadOverview(true)
    }
  },

  /** 节点是否属于当前滤镜下的可见集合（仅供总览使用；0级奇点 Core 永远作为中心锚点保留）。 */
  isNodeVisibleInOverview(status?: string, label?: Label): boolean {
    if (label === 'Core') return true
    const archived = String(status || '').toLowerCase() === 'archived'
    if (this.overviewFilter === 'archived') return archived
    if (this.overviewFilter === 'all') return true
    return !archived
  },

  clearError(): void {
    this.error = ''
  },

  /* ---------------- M3 写操作后的本地同步 ---------------- */
  /** 关系拖拽/新建的目标源（等待用户点击目标节点） */
  pendingRelationFrom: '' as string,

  startRelation(id: string): void {
    this.pendingRelationFrom = id
  },

  cancelRelation(): void {
    this.pendingRelationFrom = ''
  },

  /** 属性保存成功后同步画布节点与详情。 */
  updateNodeLocal(
    id: string,
    patch: {
      name?: string
      sub?: string
      rank?: number
      pin_x?: number | null
      pin_y?: number | null
      props?: Record<string, unknown>
    }
  ): void {
    const node = this.nodes.find((item) => item.id === id)
    if (node) {
      if (typeof patch.name === 'string' && patch.name) node.name = patch.name
      if (typeof patch.sub === 'string') node.sub = patch.sub
      if (typeof patch.rank === 'number') node.rank = patch.rank
      if ('pin_x' in patch) node.pin_x = patch.pin_x
      if ('pin_y' in patch) node.pin_y = patch.pin_y
      if (patch.props) node.props = { ...(node.props || {}), ...patch.props }
    }
    if (this.detail && this.detail.node.id === id) {
      if (typeof patch.name === 'string' && patch.name) this.detail.node.name = patch.name
      if (patch.props) this.detail.node.props = { ...(this.detail.node.props || {}), ...patch.props }
    }
  },

  bumpDataVersion(): void {
    this.dataVersion += 1
  },

  /** 归档成功后从画布移除节点及其边，并让在途请求/左轨缓存失效。 */
  removeNodeLocal(id: string): void {
    graphSeq += 1
    this.dataVersion += 1
    const removed = this.nodes.find((item) => item.id === id)
    if (removed && this.countsActive) {
      const key = ({
        Core: 'cores',
        Server: 'servers',
        Service: 'services',
        Project: 'projects',
        Issue: 'issues'
      } as const)[removed.label]
      const current = this.countsActive[key]
      if (typeof current === 'number' && current > 0) this.countsActive[key] = current - 1
    }
    this.nodes = this.nodes.filter((item) => item.id !== id)
    this.edges = this.edges.filter((edge) => edge.source !== id && edge.target !== id)
    delete this.expandedDepth[id]
    if (this.focusId === id) this.focusId = ''
    if (this.selectedId === id) {
      this.selectedId = ''
      this.detail = null
      this.detailStatus = 'idle'
      this.detailError = ''
    }
  },

  addEdgeLocal(edge: GEdge): void {
    if (this.edges.some((item) => item.id === edge.id)) return
    this.edges = [...this.edges, edge]
  },

  removeEdgeLocal(id: string): void {
    this.edges = this.edges.filter((edge) => edge.id !== id)
  },

  /** 409 冲突 / 写操作后强制刷新当前详情。 */
  async refreshDetail(): Promise<void> {
    const id = this.selectedId
    if (!id) return
    this.detail = null
    this.detailStatus = 'idle'
    this.detailError = ''
    await this.selectNode(id)
  }
  })
}

export type GraphState = ReturnType<typeof createGraphState>

/** provide/inject 实例隔离 key。 */
export const GRAPH_STATE_KEY: InjectionKey<GraphState> = Symbol('kg-graph-state')

/** 页面 setup 中调用：为嵌入式局部图 / 全局图谱页创建独立实例。 */
export function provideGraphState(api: GraphDataSource = graphApi): GraphState {
  const state = createGraphState(api)
  provide(GRAPH_STATE_KEY, state)
  return state
}

/** GraphCanvas 使用：优先注入页面实例；独立使用时自建（仍互不影响）。 */
export function useGraphState(api: GraphDataSource = graphApi): GraphState {
  return inject(GRAPH_STATE_KEY, null) ?? createGraphState(api)
}
