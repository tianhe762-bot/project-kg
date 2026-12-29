import { http } from './client'
import type { HealthResponse, MeResponse } from './types'

export interface ChangePasswordPayload {
  old_password: string
  new_password: string
}

export const authApi = {
  /** GET /api/auth/me：200 已登录；401 未登录（静默，不弹 toast）。 */
  me: () => http.get<MeResponse>('/auth/me', { silent401: true, silentToast: true }),
  /** POST /api/auth/login {username,password} → 204 + Set-Cookie */
  login: (username: string, password: string) =>
    http.post<void>('/auth/login', { username, password }, { silent401: true, silentToast: true }),
  /** POST /api/auth/logout → 204 */
  logout: () => http.post<void>('/auth/logout', undefined, { silentToast: true }),
  /** POST /api/auth/password → 204，成功后后端换发新 Cookie */
  changePassword: (payload: ChangePasswordPayload) => http.post<void>('/auth/password', payload)
}

export const healthApi = {
  check: () => http.get<HealthResponse>('/health', { silentToast: true })
}
