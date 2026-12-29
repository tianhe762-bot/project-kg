import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { Ref } from 'vue'

/**
 * 移动端断点（docs/11 §4.2：<768px 抽屉导航 / 卡片列表 / 隐藏编辑按钮）。
 * 用 matchMedia 监听；初始化时同步读取一次，避免首帧桌面布局闪动。
 */
function initialMatch(query: string): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia(query).matches
}

export function useMobile(query = '(max-width: 767.98px)'): Ref<boolean> {
  const matches = ref(initialMatch(query))
  let media: MediaQueryList | null = null
  const onChange = (event: MediaQueryListEvent): void => {
    matches.value = event.matches
  }
  onMounted(() => {
    if (typeof window === 'undefined') return
    media = window.matchMedia(query)
    matches.value = media.matches
    media.addEventListener('change', onChange)
  })
  onBeforeUnmount(() => {
    media?.removeEventListener('change', onChange)
    media = null
  })
  return matches
}
