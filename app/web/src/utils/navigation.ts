import { nextTick, onActivated, onDeactivated, onMounted } from 'vue'
import type { Ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router'
import type { Router } from 'vue-router'

interface ScrollPosition {
  windowY: number
  containerTop?: number
}

const MAX_SCROLL_ENTRIES = 120
const scrollStore = new Map<string, ScrollPosition>()

function saveEntry(key: string, pos: ScrollPosition): void {
  if (!key) return
  if (scrollStore.has(key)) scrollStore.delete(key)
  scrollStore.set(key, pos)
  if (scrollStore.size > MAX_SCROLL_ENTRIES) {
    const oldest = scrollStore.keys().next().value
    if (typeof oldest === 'string') scrollStore.delete(oldest)
  }
}

/**
 * 检查浏览器历史栈是否存在可安全回退的站内上一页：
 * Vue Router 4 会在 history.state.back 写入上一条路由路径；
 * 若为空或以 /login 开头，则不宜直接 back()，应走 fallback 兜底。
 */
export function canGoBack(): boolean {
  if (typeof window === 'undefined') return false
  const state = window.history.state as { back?: unknown } | null
  const back = state?.back
  return typeof back === 'string' && back.length > 0 && !back.startsWith('/login')
}

/** 智能返回：有有效站内来源时 router.back()，否则兜底跳到 fallback。 */
export function goBackOr(router: Router, fallback: string): void {
  if (canGoBack()) {
    router.back()
    return
  }
  void router.push(fallback)
}

export interface ScrollMemoryOptions {
  /** 可选自定义缓存键；默认使用当前路由的 fullPath（同组件不同路径/查询各自独立记忆）。 */
  getKey?: (fullPath: string) => string
  /** 可选页面内滚动容器 ref；存在时会同步记录与恢复其 scrollTop。 */
  container?: Ref<HTMLElement | null>
}

/**
 * 配合 <KeepAlive> 的滚动位置记忆：
 * - 在 onBeforeRouteLeave / onBeforeRouteUpdate（以及 onDeactivated 兜底）记录当前 window.scrollY（及可选内部滚动容器）；
 * - 在 onActivated（及同组件切换路径后）通过 nextTick + requestAnimationFrame 精准恢复位置；
 * - 首次进入尚未记录过的路径时归零到顶部，避免残留上一页滚动高度。
 */
export function useScrollMemory(options: ScrollMemoryOptions = {}): void {
  const route = useRoute()
  let lastSavedKey = ''
  let savedOnLeave = false
  let restoreToken = 0

  function resolveKey(fullPath = route.fullPath): string {
    return options.getKey ? options.getKey(fullPath) : fullPath
  }

  function capture(fullPath = route.fullPath): void {
    if (typeof window === 'undefined') return
    const key = resolveKey(fullPath)
    const containerEl = options.container?.value
    saveEntry(key, {
      windowY: window.scrollY,
      containerTop: containerEl ? containerEl.scrollTop : undefined
    })
    lastSavedKey = key
  }

  function restore(fullPath = route.fullPath, hash = route.hash): void {
    if (typeof window === 'undefined') return
    if (hash) return
    const key = resolveKey(fullPath)
    const saved = scrollStore.get(key)
    const targetY = saved ? saved.windowY : 0
    const targetContainerTop = saved?.containerTop
    const token = ++restoreToken
    void nextTick().then(() => {
      if (token !== restoreToken) return
      window.requestAnimationFrame(() => {
        if (token !== restoreToken) return
        window.scrollTo(0, targetY)
        const containerEl = options.container?.value
        if (containerEl && typeof targetContainerTop === 'number') {
          containerEl.scrollTop = targetContainerTop
        }
      })
    })
  }

  onMounted(() => {
    restore(route.fullPath, route.hash)
  })

  onBeforeRouteLeave((_to, from) => {
    capture(from.fullPath)
    savedOnLeave = true
  })

  onBeforeRouteUpdate((to, from) => {
    if (to.fullPath === from.fullPath) return
    capture(from.fullPath)
    restore(to.fullPath, to.hash)
  })

  onDeactivated(() => {
    // 路由离开已在 onBeforeRouteLeave 记录过，此时新路由可能已改变文档高度导致 scrollY 归零，避免覆写
    if (!savedOnLeave) {
      capture(lastSavedKey || route.fullPath)
    }
    restoreToken += 1
  })

  onActivated(() => {
    savedOnLeave = false
    restore(route.fullPath, route.hash)
  })
}
