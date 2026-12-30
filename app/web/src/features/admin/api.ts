/**
 * 管理页 feature API：
 * - 迁移版本列表（GET /api/v2/migrations）
 * - AI MCP 服务配置（GET / PUT /api/v2/mcp/config）
 * - 备份管理（GET /api/v2/backups、PUT /api/v2/backups/config、POST /api/v2/backups/manual、DELETE /api/v2/backups/{bucket}/{name}）
 * 资产巡检复用 api/entities 的 assetApi.health；备份/体检概览复用 stats。
 */
import { http } from '@/api/client'

export interface MigrationItem {
  id: string
  name: string
  checksum?: string
  applied_at?: string
  duration_ms?: number
  snapshot?: string
}

export interface MigrationResponse {
  items: MigrationItem[]
  total: number
  schema_version: string | null
}

export interface McpConfig {
  enabled: boolean
  allow_write: boolean
  endpoint: string
  tool_count: number
  read_tools: string[]
  write_tools: string[]
}

export interface McpConfigPatch {
  enabled?: boolean
  allow_write?: boolean
}

export interface BackupConfig {
  auto_cypher_keep: number
  auto_dump_keep: number
  manual_keep: number
}

export interface BackupConfigPatch extends BackupConfig {
  prune_now?: boolean
}

export interface BackupConfigResponse {
  config: BackupConfig
  pruned: string[]
}

export interface BackupFileItem {
  bucket: 'auto' | 'manual'
  name: string
  kind: 'sqlite' | 'json' | 'cypher' | 'dump'
  size: number
  modified_at: string
}

export interface BackupsResponse {
  config: BackupConfig
  auto: BackupFileItem[]
  manual: BackupFileItem[]
  counts: { auto_cypher: number; auto_dump: number; manual: number }
}

export interface ManualBackupResponse {
  backup: BackupFileItem
  nodes: number
  relationships: number
  pruned: string[]
}

export interface DeleteBackupResponse {
  deleted: boolean
  bucket: string
  name: string
}

export function fetchMigrations(): Promise<MigrationResponse> {
  return http.get<MigrationResponse>('/v2/migrations', { silentToast: true })
}

export function fetchMcpConfig(): Promise<McpConfig> {
  return http.get<McpConfig>('/v2/mcp/config', { silentToast: true })
}

export function updateMcpConfig(payload: McpConfigPatch): Promise<McpConfig> {
  return http.put<McpConfig>('/v2/mcp/config', payload, { silentToast: true })
}

export function fetchBackups(): Promise<BackupsResponse> {
  return http.get<BackupsResponse>('/v2/backups', { silentToast: true })
}

export function updateBackupConfig(payload: BackupConfigPatch): Promise<BackupConfigResponse> {
  return http.put<BackupConfigResponse>('/v2/backups/config', payload, { silentToast: true })
}

export function createManualBackup(payload: { tag?: string } = {}): Promise<ManualBackupResponse> {
  return http.post<ManualBackupResponse>('/v2/backups/manual', payload, {
    silentToast: true,
    timeoutMs: 120_000
  })
}

export function deleteBackupFile(bucket: 'auto' | 'manual', name: string): Promise<DeleteBackupResponse> {
  return http.del<DeleteBackupResponse>(
    '/v2/backups/' + encodeURIComponent(bucket) + '/' + encodeURIComponent(name),
    { silentToast: true }
  )
}
