import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { authApi } from '@/api/auth'
import { errorKind, errorMessage } from '@/api/client'
import type { ApiErrorKind } from '@/api/client'

export type SessionStatus = 'booting' | 'anonymous' | 'authenticated'

export interface LoginResult {
  ok: boolean
  message?: string
  kind?: ApiErrorKind
}

export interface PasswordResult {
  ok: boolean
  message?: string
}

/** 会话 store：登录态 + 启动探测；401 由 client 回调统一清理（见 main.ts）。 */
export const useSessionStore = defineStore('session', () => {
  const status = ref<SessionStatus>('booting')
  const username = ref('')
  const desktopMode = ref(false)
  const booting = computed(() => status.value === 'booting')
  const authenticated = computed(() => status.value === 'authenticated')

  let bootPromise: Promise<void> | null = null

  /** GET /api/auth/me → 200 已登录；401/异常回匿名。多次调用复用同一 Promise。 */
  function bootstrap(force = false): Promise<void> {
    if (!force && bootPromise) return bootPromise
    bootPromise = (async () => {
      try {
        const data = (await authApi.me()) as { username?: string; desktop_mode?: boolean }
        username.value = typeof data?.username === 'string' ? data.username : ''
        desktopMode.value = data?.desktop_mode === true
        status.value = 'authenticated'
      } catch {
        username.value = ''
        desktopMode.value = false
        status.value = 'anonymous'
      }
    })()
    return bootPromise
  }

  async function login(name: string, password: string): Promise<LoginResult> {
    try {
      await authApi.login(name.trim(), password)
      const data = await authApi.me()
      username.value = typeof data?.username === 'string' ? data.username : name.trim()
      status.value = 'authenticated'
      bootPromise = Promise.resolve()
      return { ok: true }
    } catch (error) {
      return { ok: false, message: errorMessage(error), kind: errorKind(error) }
    }
  }

  async function changePassword(oldPassword: string, newPassword: string): Promise<PasswordResult> {
    try {
      await authApi.changePassword({ old_password: oldPassword, new_password: newPassword })
      return { ok: true }
    } catch (error) {
      return { ok: false, message: errorMessage(error) }
    }
  }

  async function logout(): Promise<void> {
    try {
      await authApi.logout()
    } catch {
      // 退出失败也清本地状态，避免卡在 401 的工作台
    } finally {
      clear()
    }
  }

  /** 会话失效（401 回调 / 主动退出）：清状态，由调用方负责跳转。 */
  function clear(): void {
    status.value = 'anonymous'
    username.value = ''
    bootPromise = Promise.resolve()
  }

  return { status, username, desktopMode, booting, authenticated, bootstrap, login, changePassword, logout, clear }
})
