/**
 * 自研确定性「嵌套星系」自然星空布局引擎（纯算法模块，与 Vue/G6 解耦）。
 * - 360° 全向环绕（恒星在行星群正中、行星在卫星群正中），数学保证零碰撞；
 * - 陨石（rank=4）用黄金角螺旋 + 微扰聚成贴身碎石云；
 * - 相同图数据刷新前后坐标完全一致。
 */
import type { GEdge, GNode } from '@/api/types'
import { DEFAULT_RANK_BY_LABEL } from '@/registry'

export const RANK_BASE_RADIUS: Record<number, number> = {
  0: 10,
  1: 21,
  2: 14,
  3: 8.8,
  4: 3.8
}

export function nodeRank(node: GNode): number {
  if (node.label === 'Core') return 0
  if (typeof node.rank === 'number' && Number.isInteger(node.rank) && node.rank >= 0 && node.rank <= 4) {
    return node.rank
  }
  return DEFAULT_RANK_BY_LABEL[node.label] ?? 2
}

export function isPinnedNode(node: GNode): boolean {
  return typeof node.pin_x === 'number' && Number.isFinite(node.pin_x) &&
    typeof node.pin_y === 'number' && Number.isFinite(node.pin_y)
}


export function degreeOf(id: string, edges: GEdge[]): number {
  let degree = 0
  for (const edge of edges) {
    if (edge.source === id || edge.target === id) degree += 1
  }
  return degree
}

export function nodeRadius(node: GNode, edges: GEdge[]): number {
  const rank = nodeRank(node)
  const base = RANK_BASE_RADIUS[rank] ?? 7.5
  // 0级奇点保持小巧精悍，不随连接数膨胀成巨球；1~3级微幅按子树活跃度呼吸，但严守 1 > 2 > 3 > 4 视觉阶梯
  if (rank === 0) return base
  if (rank === 4) return base
  const cap = rank === 1 ? 2.4 : rank === 2 ? 1.5 : 0.8
  return base + Math.min(cap, degreeOf(node.id, edges) * 0.16)
}


export interface LayoutPoint {
  x: number
  y: number
}

/** 稳定哈希（FNV-1a）：布局微扰/碎石云抖动都靠它，保证同一份数据刷新前后一致。 */
export function hashText(text: string): number {
  let hash = 2166136261
  for (let index = 0; index < text.length; index += 1) {
    hash ^= text.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

export function stableNameKey(node: GNode): string {
  return node.label + '|' + node.name + '|' + node.id
}

/** 标签排版常量：必须与 nodeStyle() 里的 G6 label 配置保持一致，否则布局占位会失真。 */
export const LABEL_FONT_SIZE = 11
const LABEL_MAX_WIDTH = 146
const LABEL_LINE_HEIGHT = 14

/** 估算单行标签文本宽度：CJK 按 11px、ASCII 按 6.4px，比「字符数 × 11」更贴近真实排版。 */
export function estimateLabelTextWidth(name: string): number {
  let width = 0
  for (const char of name) {
    const code = char.codePointAt(0) || 0
    if (code >= 0x2e80) width += LABEL_FONT_SIZE
    else if (char === ' ') width += 3.6
    else width += 6.4
  }
  return width
}

interface NodeLabelMetrics {
  radius: number
  labelWidth: number
  labelHeight: number
  offsetY: number
}

export function labelMetrics(node: GNode, edges: GEdge[]): NodeLabelMetrics {
  const radius = nodeRadius(node, edges)
  const labelWidth = Math.min(LABEL_MAX_WIDTH, estimateLabelTextWidth(node.name))
  const rank = nodeRank(node)
  const offsetY = rank === 0 ? 8 : rank === 1 ? 9 : 7
  return { radius, labelWidth, labelHeight: LABEL_LINE_HEIGHT, offsetY }
}

export function labelHalfSize(node: GNode, edges: GEdge[]): { halfW: number; halfH: number } {
  const metrics = labelMetrics(node, edges)
  return {
    // 标签比圆宽时以标签为准，圆比标签宽时以圆为准，再留 2px 呼吸位
    halfW: Math.max(metrics.radius, metrics.labelWidth / 2) + 2,
    // 下方标签底边 = 圆心 + r + offset + 行高
    halfH: metrics.radius + metrics.offsetY + metrics.labelHeight
  }
}

export function buildAdjacency(nodes: GNode[], edges: GEdge[]): Map<string, string[]> {
  const adjacency = new Map<string, string[]>()
  for (const node of nodes) adjacency.set(node.id, [])
  for (const edge of edges) {
    adjacency.get(edge.source)?.push(edge.target)
    adjacency.get(edge.target)?.push(edge.source)
  }
  return adjacency
}


/* ============================================================================
 * 风格 B：自底向上「嵌套星系」自然星空布局引擎
 * - 360° 全向环绕（恒星在行星群正中、行星在卫星群正中），彻底消灭扫把感
 * - 陨石（rank=4）用黄金角螺旋 + 微扰聚成贴身碎石云
 * - 按各星系真实包围半径错落排布，数学保证零碰撞、绝不乱飞
 * ============================================================================ */

export interface OrbitRing {
  cx: number
  cy: number
  r: number
  tier: 'core' | 'star' | 'planet'
}


export interface GalaxyNodeTree {
  rootId: string
  nodeMap: Map<string, GNode>
  childrenOf: Map<string, string[]>
}

interface SubtreeLayout {
  /** 该子树相对于自身中心 (0,0) 的所有后代坐标 */
  offsets: Map<string, LayoutPoint>
  /** 该子树内部生成的局部轨道圈（相对自身中心） */
  rings: OrbitRing[]
  /** 整个子系统（含卫星与陨石云）的包围圆半径 */
  boundingR: number
}

/** 确定性 0..1 伪随机（复用已有 hashText），保证每次刷新星图位置一致 */
function seededUnit(id: string, salt = 0): number {
  const h = hashText(id + '#' + salt) >>> 0
  return (h % 10000) / 10000
}

function readPinnedPoint(node: GNode, origin: LayoutPoint): LayoutPoint | null {
  if (!isPinnedNode(node)) return null
  const px = Number(node.pin_x)
  const py = Number(node.pin_y)
  if (!Number.isFinite(px) || !Number.isFinite(py)) return null
  return { x: origin.x + px, y: origin.y + py }
}

export function pickFallbackRoot(nodes: GNode[], edges: GEdge[]): string {
  const degree = new Map<string, number>(nodes.map((n) => [n.id, 0]))
  for (const edge of edges) {
    if (degree.has(edge.source)) degree.set(edge.source, (degree.get(edge.source) || 0) + 1)
    if (degree.has(edge.target)) degree.set(edge.target, (degree.get(edge.target) || 0) + 1)
  }
  const sorted = [...nodes].sort(
    (a, b) =>
      nodeRank(a) - nodeRank(b) ||
      (degree.get(b.id) || 0) - (degree.get(a.id) || 0) ||
      stableNameKey(a).localeCompare(stableNameKey(b))
  )
  return sorted[0].id
}

export function buildOrbitGalaxyTree(nodes: GNode[], edges: GEdge[], rootId: string): GalaxyNodeTree {
  const nodeMap = new Map(nodes.map((n) => [n.id, n]))
  const rawParent = new Map<string, string>()
  for (const edge of edges) {
    if (edge.type !== 'ORBITS') continue
    if (!nodeMap.has(edge.source) || !nodeMap.has(edge.target)) continue
    if (edge.source === rootId || edge.source === edge.target) continue
    if (!rawParent.has(edge.source)) rawParent.set(edge.source, edge.target)
  }

  const childrenOf = new Map<string, string[]>(nodes.map((n) => [n.id, []]))
  for (const node of nodes) {
    if (node.id === rootId) continue
    const parent = rawParent.get(node.id)
    const seen = new Set<string>([node.id])
    let cur = parent
    let reachesRoot = false
    while (cur) {
      if (cur === rootId) {
        reachesRoot = true
        break
      }
      if (seen.has(cur)) break
      seen.add(cur)
      cur = rawParent.get(cur)
    }
    childrenOf.get(reachesRoot && parent ? parent : rootId)!.push(node.id)
  }

  for (const [, list] of childrenOf) {
    list.sort((a, b) => {
      const na = nodeMap.get(a)!
      const nb = nodeMap.get(b)!
      return nodeRank(na) - nodeRank(nb) || stableNameKey(na).localeCompare(stableNameKey(nb))
    })
  }
  return { rootId, nodeMap, childrenOf }
}

export function buildFocusGalaxyTree(nodes: GNode[], edges: GEdge[], rootId: string): GalaxyNodeTree {
  const nodeMap = new Map(nodes.map((n) => [n.id, n]))
  const adjacency = buildAdjacency(nodes, edges)
  const childrenOf = new Map<string, string[]>(nodes.map((n) => [n.id, []]))
  const visited = new Set<string>([rootId])
  const queue: string[] = [rootId]

  while (queue.length > 0) {
    const id = queue.shift()!
    const neighbors = [...(adjacency.get(id) || [])]
      .filter((nid) => nodeMap.has(nid))
      .sort((a, b) => stableNameKey(nodeMap.get(a)!).localeCompare(stableNameKey(nodeMap.get(b)!)))
    for (const next of neighbors) {
      if (visited.has(next)) continue
      visited.add(next)
      childrenOf.get(id)!.push(next)
      queue.push(next)
    }
  }
  for (const node of nodes) {
    if (!visited.has(node.id)) {
      visited.add(node.id)
      childrenOf.get(rootId)!.push(node.id)
    }
  }
  return { rootId, nodeMap, childrenOf }
}

/**
 * 黄金角螺旋碎石云：把一组纯陨石（Issue）紧密、自然地聚拢在宿主天体周围
 */
/** 规整同心小环：把一组陨石（Issue）紧贴宿主排成清爽的短须环 */
function packMeteorCloud(
  meteorIds: string[],
  startR: number,
  offsets: Map<string, LayoutPoint>
): number {
  if (meteorIds.length === 0) return startR - 8
  const arcGap = 15
  const ringStep = 13
  let idx = 0
  let ring = 0
  let r = startR
  let maxR = startR

  while (idx < meteorIds.length) {
    const cap = Math.max(6, Math.floor((Math.PI * 2 * r) / arcGap))
    const take = Math.min(cap, meteorIds.length - idx)
    const stagger = ring % 2 === 1 ? Math.PI / take : 0

    for (let k = 0; k < take; k += 1) {
      const id = meteorIds[idx + k]
      const theta = -Math.PI / 2 + (k / take) * Math.PI * 2 + stagger
      offsets.set(id, { x: Math.cos(theta) * r, y: Math.sin(theta) * r })
    }

    maxR = r + 5
    idx += take
    ring += 1
    r += ringStep
  }
  return maxR
}

/**
 * 360° 多环有机轨道打包：
 * 将一组带各自包围半径的子系统，按 1..K 条同心环 360° 摆在宿主周围，
 * 允许轻微半径微扰（风格 B 的自然星团感），同时保证任意两个子系统互不侵入。
 */
function packOrbits360(
  items: Array<{ id: string; sub: SubtreeLayout }>,
  minStartR: number,
  itemGap: number,
  ringGap: number,
  ringTier: 'star' | 'planet',
  offsets: Map<string, LayoutPoint>,
  rings: OrbitRing[]
): number {
  if (items.length === 0) return minStartR

  // 小子系统优先放内环、大子系统放外环（外环周长更大，视觉最舒展）
  const sorted = items.slice().sort((a, b) => a.sub.boundingR - b.sub.boundingR)
  let cursor = 0
  let currentInnerBound = minStartR
  let ringIdx = 0

  while (cursor < sorted.length) {
    // 估算本环基准半径：至少要装下当前这批第一个元素的半径
    const first = sorted[cursor]
    let ringR = Math.max(currentInnerBound + first.sub.boundingR, minStartR + ringIdx * ringGap)

    // 贪心装入本环：累加每个子系统在当前半径下占用的弧角，装不下就开下一圈外环
    const batch: Array<{ id: string; sub: SubtreeLayout; arcNeed: number }> = []
    let usedAngle = 0
    let maxSubR = 0

    while (cursor < sorted.length) {
      const candidate = sorted[cursor]
      const nextMaxSubR = Math.max(maxSubR, candidate.sub.boundingR)
      const effR = Math.max(ringR, currentInnerBound + nextMaxSubR)
      const chordNeed = candidate.sub.boundingR * 2 + itemGap
      const angleNeed = Math.min(Math.PI * 1.15, chordNeed / Math.max(36, effR))

      // 单环至少放 1 个；若总数 <= 6 且能适当放大半径一次放下，就尽量留在同一圈更像星系
      const canFit = usedAngle + angleNeed <= Math.PI * 2 * 0.96
      if (batch.length > 0 && !canFit) break

      batch.push({ id: candidate.id, sub: candidate.sub, arcNeed: chordNeed })
      usedAngle += angleNeed
      maxSubR = nextMaxSubR
      ringR = effR
      cursor += 1

      // 防止单环塞太多元素导致半径无限拉大，内环上限控制在 10 个以内
      if (batch.length >= 10 && cursor < sorted.length) break
    }

    // 反算本环精确安全半径，保证周长 >= 所有子系统直径之和
    const totalChord = batch.reduce((sum, item) => sum + item.arcNeed, 0)
    const minSafeR = batch.length === 1 ? ringR : totalChord / (Math.PI * 2 * 0.92)
    ringR = Math.max(ringR, minSafeR)

    // 大小交错重排本环顺序，避免大行星全挤在一边
    const interleaved: typeof batch = []
    let l = 0
    let rIdx = batch.length - 1
    while (l <= rIdx) {
      interleaved.push(batch[rIdx])
      if (l !== rIdx) interleaved.push(batch[l])
      l += 1
      rIdx -= 1
    }

    // 记录本环的淡虚线轨道圈
    rings.push({ cx: 0, cy: 0, r: ringR, tier: ringTier })

    // 按各自占比分配 360° 角度，并叠加 ±6% 的自然半径微扰（风格 B 核心味道）
    let angleCursor = -Math.PI * 0.62 + ringIdx * 0.55
    let ringOuterBound = ringR
    for (const item of interleaved) {
      const share = (item.arcNeed / Math.max(1, totalChord)) * Math.PI * 2
      const jitterAngle = (seededUnit(item.id, 11) - 0.5) * Math.min(0.16, share * 0.14)
      const theta = angleCursor + share / 2 + jitterAngle
      angleCursor += share

      // 有机半径微扰（不超过 itemGap*0.35，绝不撞环）
      const radialJitter =
        interleaved.length >= 3 ? (seededUnit(item.id, 17) - 0.5) * Math.min(22, itemGap * 0.45) : 0
      const placedR = ringR + radialJitter
      const cx = Math.cos(theta) * placedR
      const cy = Math.sin(theta) * placedR

      offsets.set(item.id, { x: cx, y: cy })
      // 把子系统内部所有后代坐标平移到 (cx, cy)
      for (const [descId, pt] of item.sub.offsets) {
        offsets.set(descId, { x: cx + pt.x, y: cy + pt.y })
      }
      for (const subRing of item.sub.rings) {
        rings.push({ cx: cx + subRing.cx, cy: cy + subRing.cy, r: subRing.r, tier: subRing.tier })
      }

      const outer = placedR + item.sub.boundingR
      if (outer > ringOuterBound) ringOuterBound = outer
    }

    currentInnerBound = ringOuterBound + ringGap
    ringIdx += 1
  }

  return currentInnerBound - ringGap
}

/**
 * 递归自底向上求解任意非根节点（恒星 / 行星 / 卫星）的局部星系布局
 */
function solveSubtree(
  id: string,
  tree: GalaxyNodeTree,
  edges: GEdge[],
  depth: number
): SubtreeLayout {
  const node = tree.nodeMap.get(id)!
  const selfR = nodeRadius(node, edges)
  const kids = tree.childrenOf.get(id) || []
  const offsets = new Map<string, LayoutPoint>()
  const rings: OrbitRing[] = []

  if (kids.length === 0) {
    return { offsets, rings, boundingR: selfR + 10 }
  }

  const meteors: string[] = []
  const orbiters: string[] = []
  for (const cid of kids) {
    const cNode = tree.nodeMap.get(cid)!
    const hasGrandKids = (tree.childrenOf.get(cid) || []).length > 0
    if (nodeRank(cNode) === 4 && !hasGrandKids) meteors.push(cid)
    else orbiters.push(cid)
  }

  const solvedOrbiters = orbiters.map((cid) => ({
    id: cid,
    sub: solveSubtree(cid, tree, edges, depth + 1)
  }))

  let outerR = selfR + 10
  const isStarLevel = depth === 1

  // 1) 恒星直属陨石（或宿主只有陨石）：先贴身排在最内圈，绝不甩到整个星系外围
  if (meteors.length > 0 && (isStarLevel || solvedOrbiters.length === 0)) {
    outerR = Math.max(outerR, packMeteorCloud(meteors, selfR + 18, offsets))
  }

  // 2) 轨道天体（行星 / 卫星）：360° 排布，自动避让内圈直属陨石
  if (solvedOrbiters.length > 0) {
    const minStartR = isStarLevel ? Math.max(76, outerR + 38) : Math.max(48, selfR + 34)
    const itemGap = isStarLevel ? 32 : 24
    const ringGap = isStarLevel ? 36 : 26
    const ringTier: 'star' | 'planet' = isStarLevel ? 'star' : 'planet'

    outerR = packOrbits360(solvedOrbiters, minStartR, itemGap, ringGap, ringTier, offsets, rings)
  }

  // 3) 行星/卫星同时带卫星与陨石时：陨石紧贴卫星外沿形成小碎石环
  if (meteors.length > 0 && !isStarLevel && solvedOrbiters.length > 0) {
    outerR = Math.max(outerR, packMeteorCloud(meteors, outerR + 16, offsets))
  }

  return { offsets, rings, boundingR: outerR + 8 }
}

/**
 * 顶层星系编排（Core + 近核内环 + 错落有致的各大恒星系）
 */
export function layoutGalaxyTree(
  tree: GalaxyNodeTree,
  edges: GEdge[],
  options: { center: LayoutPoint; respectPins: boolean; isOverview: boolean }
): { positions: Map<string, LayoutPoint>; rings: OrbitRing[] } {
  const { rootId, nodeMap, childrenOf } = tree
  const { center, respectPins, isOverview } = options
  const positions = new Map<string, LayoutPoint>()
  const rings: OrbitRing[] = []

  // 最中心的 0级奇点固定不动：永远落在画布中心，忽略 pin，也不参与任何动画
  const rootPos: LayoutPoint = { x: center.x, y: center.y }
  positions.set(rootId, rootPos)

  const directKids = childrenOf.get(rootId) || []
  if (directKids.length === 0) return { positions, rings }

  // 区分：主恒星/大分支 vs 直接挂在奇点下的纯叶子（含已归档孤儿） vs 直属陨石
  const primarySystems: string[] = []
  const nearCoreLeaves: string[] = []
  const nearCoreMeteors: string[] = []

  for (const cid of directKids) {
    const cNode = nodeMap.get(cid)!
    const hasKids = (childrenOf.get(cid) || []).length > 0
    const rank = nodeRank(cNode)
    if (rank === 4 && !hasKids) {
      nearCoreMeteors.push(cid)
    } else if ((isOverview && rank <= 1) || hasKids) {
      primarySystems.push(cid)
    } else {
      nearCoreLeaves.push(cid)
    }
  }

  let coreClearanceR = 54

  // 1) 直属近核叶子（如归档视图里的 40 个无父节点，或个人直属小项目）：360° 有机同心环
  if (nearCoreLeaves.length > 0) {
    const leafItems = nearCoreLeaves.map((cid) => ({
      id: cid,
      sub: { offsets: new Map<string, LayoutPoint>(), rings: [] as OrbitRing[], boundingR: nodeRadius(nodeMap.get(cid)!, edges) + 14 }
    }))
    const localOffsets = new Map<string, LayoutPoint>()
    const localRings: OrbitRing[] = []
    const outer = packOrbits360(leafItems, 86, 26, 30, 'star', localOffsets, localRings)
    for (const [id, pt] of localOffsets) {
      const pinned = respectPins ? readPinnedPoint(nodeMap.get(id)!, rootPos) : null
      positions.set(id, pinned || { x: rootPos.x + pt.x, y: rootPos.y + pt.y })
    }
    for (const r of localRings) {
      rings.push({ cx: rootPos.x + r.cx, cy: rootPos.y + r.cy, r: r.r, tier: 'core' })
    }
    coreClearanceR = Math.max(coreClearanceR, outer + 36)
  }

  // 2) 直属陨石云
  if (nearCoreMeteors.length > 0) {
    const localOffsets = new Map<string, LayoutPoint>()
    const outer = packMeteorCloud(nearCoreMeteors, coreClearanceR + 12, localOffsets)
    for (const [id, pt] of localOffsets) {
      positions.set(id, { x: rootPos.x + pt.x, y: rootPos.y + pt.y })
    }
    coreClearanceR = Math.max(coreClearanceR, outer + 28)
  }

  if (primarySystems.length === 0) return { positions, rings }

  // 3) 自底向上算出每个主恒星系的完整内部布局与真实包围半径
  const solvedStars = primarySystems.map((sid) => ({
    id: sid,
    sub: solveSubtree(sid, tree, edges, 1)
  }))

  // 风格 B 错落编排：大星系离奇点更远、小星系更近，并按各自张角分配 360°，保证星系圆之间绝不重叠
  const starGap = 40
  let baseOrbitGap = Math.max(coreClearanceR + 34, 108)

  // 计算每颗恒星在给定 baseOrbitGap 下的轨道距离与所需角宽，若总角宽 > 2π 则自动外扩 baseOrbitGap
  const computeStarDistances = (gap: number): { dists: number[]; angles: number[]; totalAngle: number } => {
    const dists = solvedStars.map((s) => {
      const organicBoost = (seededUnit(s.id, 29) - 0.5) * 34
      return Math.max(coreClearanceR + s.sub.boundingR + 30, gap + s.sub.boundingR * 1.04 + organicBoost)
    })
    const angles = solvedStars.map((s, idx) => {
      const ratio = Math.min(0.95, (s.sub.boundingR + starGap * 0.5) / Math.max(40, dists[idx]))
      return Math.max(0.32, 2 * Math.asin(ratio))
    })
    const totalAngle = angles.reduce((a, b) => a + b, 0)
    return { dists, angles, totalAngle }
  }

  let layoutMeta = computeStarDistances(baseOrbitGap)
  for (let guard = 0; guard < 18 && layoutMeta.totalAngle > Math.PI * 1.92; guard += 1) {
    baseOrbitGap *= 1.16
    layoutMeta = computeStarDistances(baseOrbitGap)
  }

  // 奇点周围画 2~3 条极淡的错落虚线引力弧（风格 B 中心参考环）
  const uniqueCoreRadii = Array.from(
    new Set(layoutMeta.dists.map((d) => Math.round(d / 35) * 35))
  ).slice(0, 3)
  for (const cr of uniqueCoreRadii) {
    rings.push({ cx: rootPos.x, cy: rootPos.y, r: cr, tier: 'core' })
  }

  // 将各大星系摆放到 360° 空间中
  let angleCursor = -Math.PI * 0.72
  solvedStars.forEach((star, idx) => {
    const share = (layoutMeta.angles[idx] / Math.max(0.01, layoutMeta.totalAngle)) * Math.PI * 2
    const theta = angleCursor + share / 2
    angleCursor += share

    const starNode = nodeMap.get(star.id)!
    const pinned = respectPins ? readPinnedPoint(starNode, rootPos) : null
    const dist = layoutMeta.dists[idx]
    const starPos: LayoutPoint = pinned || {
      x: rootPos.x + Math.cos(theta) * dist,
      y: rootPos.y + Math.sin(theta) * dist
    }

    positions.set(star.id, starPos)
    for (const [descId, pt] of star.sub.offsets) {
      const descNode = nodeMap.get(descId)!
      const descPinned = respectPins ? readPinnedPoint(descNode, rootPos) : null
      positions.set(descId, descPinned || { x: starPos.x + pt.x, y: starPos.y + pt.y })
    }
    for (const subRing of star.sub.rings) {
      rings.push({
        cx: starPos.x + subRing.cx,
        cy: starPos.y + subRing.cy,
        r: subRing.r,
        tier: subRing.tier
      })
    }
  })

  return { positions, rings }
}

