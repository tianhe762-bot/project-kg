import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

export type ThemeMode = 'light' | 'dark' | 'auto'

const STORAGE_KEY = 'kg-theme-mode'

function readStored(): ThemeMode {
  if (typeof localStorage === 'undefined') return 'auto'
  const value = localStorage.getItem(STORAGE_KEY)
  return value === 'light' || value === 'dark' || value === 'auto' ? value : 'auto'
}

/**
 * 持久化偏好（localStorage）：主题模式等。
 * 默认 auto = 跟随 prefers-color-scheme；显式切换后记住用户选择。
 */
export const usePrefsStore = defineStore('prefs', () => {
  const themeMode = ref<ThemeMode>(readStored())
  const systemDark = ref(false)

  const resolvedTheme = computed<'light' | 'dark'>(() => {
    if (themeMode.value === 'auto') return systemDark.value ? 'dark' : 'light'
    return themeMode.value
  })
  const isDark = computed(() => resolvedTheme.value === 'dark')

  function applyTheme(): void {
    if (typeof document === 'undefined') return
    document.documentElement.dataset.theme = resolvedTheme.value
    document.documentElement.style.colorScheme = resolvedTheme.value
  }

  function setThemeMode(mode: ThemeMode): void {
    themeMode.value = mode
    if (typeof localStorage !== 'undefined') localStorage.setItem(STORAGE_KEY, mode)
    applyTheme()
  }

  /** 主题按钮：在浅/暗之间切换（auto 时按当前解析结果切到相反值）。 */
  function toggleTheme(): void {
    setThemeMode(isDark.value ? 'light' : 'dark')
  }

  function init(): void {
    if (typeof window === 'undefined') return
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    systemDark.value = media.matches
    media.addEventListener('change', (event) => {
      systemDark.value = event.matches
      if (themeMode.value === 'auto') applyTheme()
    })
    applyTheme()
  }

  return { themeMode, systemDark, resolvedTheme, isDark, setThemeMode, toggleTheme, init, applyTheme }
})
