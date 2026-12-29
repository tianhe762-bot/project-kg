import { markDataMutated } from '@/utils/freshness'
import { toast } from '@/utils/toast'

import type { ConflictPayload } from './types'

/**
 * 统一 API 客户端（v3，基于 fetch）。
 *
 * 契约：
 * - 同源 /api（生产 FastAPI 静态托管；开发 vite 代理）
 * - credentials: 'include'（Cookie 会话）；可选 Bearer（脚本/调试场景）
 * - 所有写请求自动带 X-Requested-With: kg-web（CSRF 契约）
 * - 401 统一回调（router 守卫跳登录，/auth/me、/auth/login 自身静默）
 * - 错误统一翻译成中文并默认 toast；调用方可用 silentToast 关闭
 */

export type ApiErrorKind =
  | 'unauthorized'
  | 'forbidden'
  | 'rate-limited'
  | 'not-found'
  | 'conflict'
  | 'invalid'
  | 'too-large'
  | 'network'
  | 'server'
  | 'unknown'

export class ApiError extends Error {
  readonly kind: ApiErrorKind
  readonly status?: number
  /** 后端结构化错误码（如 file_managed / sync_conflict / ambiguous_ref） */
  readonly code?: string
  readonly payload?: unknown

  constructor(message: string, kind: ApiErrorKind, status?: number, code?: string, payload?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.status = status
    this.code = code
    this.payload = payload
  }
}

type UnauthorizedHandler = () => void

let unauthorizedHandler: UnauthorizedHandler | null = null
let bearerToken: string | null = null

/** 由 main.ts 注入：会话失效统一跳登录。 */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler
}

/** 可选 Bearer（只读脚本 / 联调；网页端默认走 Cookie）。 */
export function setBearerToken(token: string | null): void {
  bearerToken = token
}

export function getBearerToken(): string | null {
  return bearerToken
}

/** 这些请求自身处理 401（登录失败 / 启动探测），不触发全局回登录。 */
const SILENT_401_PATHS = ['/auth/login', '/auth/me']

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  query?: Record<string, unknown>
  headers?: Record<string, string>
  signal?: AbortSignal
  timeoutMs?: number
  /** 不自动 toast（调用方自己提示） */
  silentToast?: boolean
  /** 401 不触发全局跳转（登录/探测接口） */
  silent401?: boolean
}

const API_BASE = '/api'

/** 路径参数编码：保留 /（文档 path 型 ref），逐段编码。 */
export function encodeRef(ref: string): string {
  return ref
    .split('/')
    .map((segment) => encodeURIComponent(segment))
    .join('/')
}

function buildUrl(path: string, query?: Record<string, unknown>): string {
  const url = API_BASE + path
  if (!query) return url
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue
    if (Array.isArray(value)) {
      if (value.length === 0) continue
      params.set(key, value.join(','))
      continue
    }
    if (typeof value === 'boolean') {
      params.set(key, value ? '1' : '0')
      continue
    }
    params.set(key, String(value))
  }
  const qs = params.toString()
  return qs ? url + '?' + qs : url
}

function pickServerMessage(data: unknown): string {
  if (typeof data === 'string') return data
  if (!data || typeof data !== 'object') return ''
  const payload = data as Record<string, unknown>
  const detail = payload.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') {
    const inner = detail as Record<string, unknown>
    if (typeof inner.message === 'string') return inner.message
    if (typeof inner.detail === 'string') return inner.detail
    if (typeof inner.code === 'string') return inner.code
  }
  if (typeof payload.message === 'string') return payload.message
  if (typeof payload.error === 'string') return payload.error
  return ''
}

function pickErrorCode(data: unknown): string | undefined {
  if (!data || typeof data !== 'object') return undefined
  const payload = data as Record<string, unknown>
  if (typeof payload.code === 'string') return payload.code
  const detail = payload.detail
  if (detail && typeof detail === 'object' && typeof (detail as Record<string, unknown>).code === 'string') {
    return String((detail as Record<string, unknown>).code)
  }
  return undefined
}

function normalizeMessage(status: number, data: unknown): { message: string; kind: ApiErrorKind } {
  const detail = pickServerMessage(data)
  if (status === 401) return { message: detail || '登录状态已失效，请重新登录。', kind: 'unauthorized' }
  if (status === 403) return { message: detail || '没有权限或请求校验失败（请刷新页面后重试）。', kind: 'forbidden' }
  if (status === 404) return { message: detail || '请求的资源不存在。', kind: 'not-found' }
  if (status === 409) return { message: detail || '数据已被修改或存在冲突，请刷新后重试。', kind: 'conflict' }
  if (status === 413) return { message: detail || '内容超过大小限制。', kind: 'too-large' }
  if (status === 400 || status === 422) return { message: detail || '提交的数据不合法。', kind: 'invalid' }
  if (status === 429) return { message: detail || '尝试次数过多，请稍后再试。', kind: 'rate-limited' }
  if (status >= 500) return { message: detail || '服务器开小差了，请稍后重试。', kind: 'server' }
  return { message: detail || '请求失败（HTTP ' + status + '）。', kind: 'unknown' }
}

async function parseBody(response: Response): Promise<unknown> {
  if (response.status === 204 || response.status === 205) return undefined
  const text = await response.text()
  if (!text) return undefined
  const contentType = response.headers.get('content-type') || ''
  if (contentType.includes('application/json')) {
    try {
      return JSON.parse(text)
    } catch {
      return text
    }
  }
  return text
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method || 'GET'
  const url = buildUrl(path, options.query)
  const headers: Record<string, string> = { Accept: 'application/json', ...options.headers }
  const upper = method.toUpperCase()
  if (upper !== 'GET' && upper !== 'HEAD' && upper !== 'OPTIONS') {
    headers['X-Requested-With'] = 'kg-web'
  }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (bearerToken) headers.Authorization = 'Bearer ' + bearerToken

  const controller = new AbortController()
  const timeoutMs = options.timeoutMs ?? 25_000
  const timer = globalThis.setTimeout(() => controller.abort(), timeoutMs)
  const onAbort = () => controller.abort()
  if (options.signal) {
    if (options.signal.aborted) controller.abort()
    else options.signal.addEventListener('abort', onAbort, { once: true })
  }

  let response: Response
  try {
    response = await fetch(url, {
      method: upper,
      credentials: 'include',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal
    })
  } catch {
    const aborted = controller.signal.aborted && !options.signal?.aborted
    const apiError = new ApiError(
      aborted ? '请求超时，服务器响应太慢，请稍后重试。' : '无法连接服务器，请确认后端已启动且网络正常。',
      'network'
    )
    if (!options.silentToast) toast.error(apiError.message)
    throw apiError
  } finally {
    globalThis.clearTimeout(timer)
    options.signal?.removeEventListener('abort', onAbort)
  }

  const data = await parseBody(response)
  if (response.ok) {
    if (upper !== 'GET' && upper !== 'HEAD') markDataMutated()
    return data as T
  }

  const status = response.status
  const normalized = normalizeMessage(status, data)
  const error = new ApiError(normalized.message, normalized.kind, status, pickErrorCode(data), data)
  const silent = options.silent401 === true || SILENT_401_PATHS.some((item) => path.includes(item))
  if (status === 401) {
    if (!silent) unauthorizedHandler?.()
    if (!options.silentToast && !silent) toast.error(error.message)
    throw error
  }
  if (!options.silentToast) toast.error(error.message)
  throw error
}

export const http = {
  get: <T>(path: string, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    request<T>(path, { ...options, method: 'GET' }),
  post: <T>(path: string, body?: unknown, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    request<T>(path, { ...options, method: 'POST', body }),
  put: <T>(path: string, body?: unknown, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    request<T>(path, { ...options, method: 'PUT', body }),
  patch: <T>(path: string, body?: unknown, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    request<T>(path, { ...options, method: 'PATCH', body }),
  del: <T>(path: string, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    request<T>(path, { ...options, method: 'DELETE' })
}

/** 任意异常 → 可直接展示的中文文案。 */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error && error.message) return error.message
  return '发生了未知错误，请稍后重试。'
}

export function errorKind(error: unknown): ApiErrorKind {
  return error instanceof ApiError ? error.kind : 'unknown'
}

/** 409 结构化错误体（file_managed / sync_conflict / ambiguous_ref）。 */
export function conflictPayload(error: unknown): ConflictPayload | null {
  if (error instanceof ApiError && error.payload && typeof error.payload === 'object') {
    const payload = error.payload as Record<string, unknown>
    const detail = payload.detail
    if (detail && typeof detail === 'object') return detail as ConflictPayload
    if (typeof payload.code === 'string') return payload as ConflictPayload
  }
  return null
}
