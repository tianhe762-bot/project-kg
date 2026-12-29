/**
 * 页面缓存新鲜度跟踪（配合 KeepAlive 避免切回列表/仪表盘时重复发请求）：
 * - 任何非 GET 写请求成功后递增 mutationSeq；
 * - 页面切回（onActivated）时，若期间无写操作且未超过冷却时间，则直接复用内存数据。
 */
let mutationSeq = 0

export function currentMutationSeq(): number {
  return mutationSeq
}

export function markDataMutated(): void {
  mutationSeq += 1
}

export function shouldRefreshOnActivate(
  lastLoadedAt: number,
  lastMutationSeq: number,
  staleMs = 20_000
): boolean {
  if (lastLoadedAt <= 0) return true
  if (lastMutationSeq !== mutationSeq) return true
  return Date.now() - lastLoadedAt >= staleMs
}
