<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { NAlert, NButton, NCheckbox, NInputNumber, NSwitch } from 'naive-ui'

import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CopyButton from '@/components/CopyButton.vue'
import ErrorState from '@/components/ErrorState.vue'
import PageHeader from '@/components/PageHeader.vue'
import { assetApi } from '@/api/entities'
import type { AssetHealth } from '@/api/types'
import { errorMessage } from '@/api/client'
import { fetchDashboardStats, isStale } from '@/features/dashboard/stats'
import type { DashboardStatsView } from '@/features/dashboard/stats'
import {
  createManualBackup,
  deleteBackupFile,
  fetchBackups,
  fetchMcpConfig,
  fetchMigrations,
  updateBackupConfig,
  updateMcpConfig
} from '@/features/admin/api'
import type {
  BackupConfig,
  BackupFileItem,
  BackupsResponse,
  McpConfig,
  MigrationResponse
} from '@/features/admin/api'
import { formatDateTime } from '@/utils/format'
import { toast } from '@/utils/toast'

/**
 * 管理页：
 * AI MCP 服务开关、备份管理（手动备份/保留策略/备份文件清理）、
 * 运行/门禁状态、备份与体检概览、迁移版本、附件资产巡检、文档统计。
 */
const loading = ref(false)
const error = ref('')
const stats = ref<DashboardStatsView | null>(null)
const assets = ref<AssetHealth | null>(null)
const migrations = ref<MigrationResponse | null>(null)
const migrationsError = ref('')
const assetsError = ref('')

// MCP 服务配置状态
const mcpConfig = ref<McpConfig | null>(null)
const mcpError = ref('')
const mcpSaving = ref(false)

// 备份管理状态
const backups = ref<BackupsResponse | null>(null)
const backupsError = ref('')
const creatingBackup = ref(false)
const savingBackupConfig = ref(false)
const autoCypherKeep = ref<number | null>(3)
const autoDumpKeep = ref<number | null>(1)
const manualKeep = ref<number | null>(10)

const pendingDeleteBackup = ref<BackupFileItem | null>(null)
const showDeleteBackup = ref(false)
const deletingBackup = ref(false)

// 附件孤儿清理状态
const selectedOrphans = ref<string[]>([])
const showDeleteOrphans = ref(false)
const deletingOrphans = ref(false)

const degraded = computed(() => stats.value?.degraded === true)
const schema = computed(() => stats.value?.schema || {})
const backupStale = computed(() => isStale(stats.value?.backup_meta))
const healthStale = computed(() => isStale(stats.value?.health_meta))

const backup = computed(() => stats.value?.backup || null)
const health = computed(() => stats.value?.health || null)

const assetStats = computed(() => assets.value?.stats || {})
const deadLinks = computed(() => assets.value?.dead_links || [])
const orphans = computed(() => assets.value?.orphans || [])

const allOrphansSelected = computed(
  () => orphans.value.length > 0 && selectedOrphans.value.length === orphans.value.length
)

const healthStatusText = computed(() => {
  const value = health.value
  if (!value) return '未就绪'
  if (value.status && !['ok', 'pass', 'passed'].includes(value.status)) return '异常'
  return '通过'
})

const mcpEndpointUrl = computed(() => {
  const origin = typeof window !== 'undefined' ? window.location.origin : ''
  const raw = mcpConfig.value?.endpoint?.trim()
  if (raw && /^https?:\/\//i.test(raw)) return raw
  const path = raw && raw.startsWith('/') ? raw : '/mcp/'
  return origin + path
})

const mcpReadCount = computed(() => mcpConfig.value?.read_tools?.length ?? 0)
const mcpWriteCount = computed(() => mcpConfig.value?.write_tools?.length ?? 0)

const autoBackups = computed(() => backups.value?.auto || [])
const manualBackups = computed(() => backups.value?.manual || [])

function syncBackupPolicyForm(config: BackupConfig): void {
  autoCypherKeep.value = config.auto_cypher_keep
  autoDumpKeep.value = config.auto_dump_keep
  manualKeep.value = config.manual_keep
}

function clampInt(value: number | null, min: number, max: number, fallback: number): number {
  const num = typeof value === 'number' && Number.isFinite(value) ? Math.round(value) : fallback
  return Math.min(max, Math.max(min, num))
}

function backupKindLabel(kind: string): string {
  if (kind === 'sqlite') return '.db 热备'
  if (kind === 'json') return '.json 快照'
  if (kind === 'dump') return '.dump 历史'
  return '.cypher 历史'
}

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 KB'
  const mb = 1024 * 1024
  if (bytes >= mb) return (bytes / mb).toFixed(2) + ' MB'
  const kb = bytes / 1024
  return (kb < 10 ? kb.toFixed(1) : Math.round(kb).toString()) + ' KB'
}

async function reloadBackups(): Promise<void> {
  try {
    const data = await fetchBackups()
    backups.value = data
    backupsError.value = ''
    syncBackupPolicyForm(data.config)
  } catch (err) {
    backupsError.value = errorMessage(err)
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  const [statsResult, assetsResult, migrationsResult, mcpResult, backupsResult] = await Promise.allSettled([
    fetchDashboardStats(),
    assetApi.health(),
    fetchMigrations(),
    fetchMcpConfig(),
    fetchBackups()
  ])

  if (statsResult.status === 'fulfilled') stats.value = statsResult.value
  else error.value = errorMessage(statsResult.reason)

  if (assetsResult.status === 'fulfilled') {
    assets.value = assetsResult.value
    assetsError.value = ''
  } else {
    assetsError.value = errorMessage(assetsResult.reason)
  }

  if (migrationsResult.status === 'fulfilled') {
    migrations.value = migrationsResult.value
    migrationsError.value = ''
  } else {
    migrationsError.value = errorMessage(migrationsResult.reason)
  }

  if (mcpResult.status === 'fulfilled') {
    mcpConfig.value = mcpResult.value
    mcpError.value = ''
  } else {
    mcpError.value = errorMessage(mcpResult.reason)
  }

  if (backupsResult.status === 'fulfilled') {
    backups.value = backupsResult.value
    backupsError.value = ''
    syncBackupPolicyForm(backupsResult.value.config)
  } else {
    backupsError.value = errorMessage(backupsResult.reason)
  }

  selectedOrphans.value = []
  loading.value = false
}

async function onToggleMcpEnabled(next: boolean): Promise<void> {
  if (!mcpConfig.value || mcpSaving.value) return
  const prev = { ...mcpConfig.value }
  mcpConfig.value = { ...mcpConfig.value, enabled: next }
  mcpSaving.value = true
  try {
    const updated = await updateMcpConfig({ enabled: next })
    mcpConfig.value = updated
    mcpError.value = ''
    toast.success(updated.enabled ? '已启用 MCP 服务' : '已停用 MCP 服务')
  } catch (err) {
    mcpConfig.value = prev
    toast.error(errorMessage(err))
  } finally {
    mcpSaving.value = false
  }
}

async function onToggleMcpAllowWrite(next: boolean): Promise<void> {
  if (!mcpConfig.value || !mcpConfig.value.enabled || mcpSaving.value) return
  const prev = { ...mcpConfig.value }
  mcpConfig.value = { ...mcpConfig.value, allow_write: next }
  mcpSaving.value = true
  try {
    const updated = await updateMcpConfig({ allow_write: next })
    mcpConfig.value = updated
    mcpError.value = ''
    toast.success(updated.allow_write ? '已开启 AI 写入权限' : '已关闭 AI 写入，仅开放只读')
  } catch (err) {
    mcpConfig.value = prev
    toast.error(errorMessage(err))
  } finally {
    mcpSaving.value = false
  }
}

async function onCreateManualBackup(): Promise<void> {
  if (creatingBackup.value) return
  creatingBackup.value = true
  try {
    const result = await createManualBackup()
    const prunedHint = result.pruned.length > 0 ? '，已清理 ' + result.pruned.length + ' 份超额旧备份' : ''
    toast.success(
      '手动备份完成：' +
        result.backup.name +
        '（' +
        result.nodes +
        ' 节点 / ' +
        result.relationships +
        ' 关系' +
        prunedHint +
        '）'
    )
    await reloadBackups()
    try {
      stats.value = await fetchDashboardStats()
    } catch {
      // 概览统计静默刷新失败不打断主流程
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    creatingBackup.value = false
  }
}

async function onSaveBackupConfig(): Promise<void> {
  if (savingBackupConfig.value) return
  const payload = {
    auto_cypher_keep: clampInt(autoCypherKeep.value, 1, 30, 3),
    auto_dump_keep: clampInt(autoDumpKeep.value, 0, 10, 1),
    manual_keep: clampInt(manualKeep.value, 1, 50, 10),
    prune_now: true
  }
  savingBackupConfig.value = true
  try {
    const result = await updateBackupConfig(payload)
    syncBackupPolicyForm(result.config)
    if (result.pruned.length > 0) {
      toast.success('保留策略已保存，已清理 ' + result.pruned.length + ' 份超额备份')
    } else {
      toast.success('保留策略已保存，当前无需清理超额备份')
    }
    await reloadBackups()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    savingBackupConfig.value = false
  }
}

function askDeleteBackup(item: BackupFileItem): void {
  pendingDeleteBackup.value = item
  showDeleteBackup.value = true
}

function cancelDeleteBackup(): void {
  showDeleteBackup.value = false
  pendingDeleteBackup.value = null
}

async function confirmDeleteBackup(): Promise<void> {
  const target = pendingDeleteBackup.value
  if (!target || deletingBackup.value) return
  deletingBackup.value = true
  try {
    await deleteBackupFile(target.bucket, target.name)
    toast.success('已删除备份文件：' + target.name)
    showDeleteBackup.value = false
    pendingDeleteBackup.value = null
    await reloadBackups()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    deletingBackup.value = false
  }
}

function toggleOrphan(path: string, checked: boolean): void {
  if (checked) {
    if (!selectedOrphans.value.includes(path)) selectedOrphans.value = [...selectedOrphans.value, path]
  } else {
    selectedOrphans.value = selectedOrphans.value.filter((item) => item !== path)
  }
}

function toggleAllOrphans(checked: boolean): void {
  selectedOrphans.value = checked ? orphans.value.map((item) => item.path) : []
}

function askDeleteOrphans(): void {
  if (selectedOrphans.value.length === 0) {
    toast.warning('请先勾选要清理的孤儿文件')
    return
  }
  showDeleteOrphans.value = true
}

async function confirmDeleteOrphans(): Promise<void> {
  deletingOrphans.value = true
  try {
    const result = await assetApi.deleteOrphans(selectedOrphans.value)
    toast.success('已清理 ' + (result.removed?.length ?? selectedOrphans.value.length) + ' 个孤儿文件')
    showDeleteOrphans.value = false
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    deletingOrphans.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <PageHeader title="管理" subtitle="AI MCP 服务 / 备份管理 / 运行与体检 / 迁移版本 / 附件巡检">
      <template #actions>
        <NButton size="small" :loading="loading" @click="load">刷新</NButton>
      </template>
    </PageHeader>

    <NAlert v-if="degraded" type="warning" title="Schema 门禁未就绪" :bordered="false" class="block">
      期望 {{ schema.expected || '4.0' }}，实际 {{ schema.actual || '未知' }}；写接口会被拒绝（503）。
    </NAlert>

    <ErrorState v-if="error" :message="error" @retry="load" compact />

    <div class="admin-grid">
      <section class="card panel panel--wide">
        <div class="panel-head-row">
          <h2 class="panel-title">AI MCP 服务</h2>
          <span v-if="mcpConfig" class="status-pill" :class="mcpConfig.enabled ? 'status-pill--ok' : 'status-pill--muted'">
            {{ mcpConfig.enabled ? (mcpConfig.allow_write ? '已启用 · 读写开放' : '已启用 · 仅只读') : '已停用' }}
          </span>
        </div>

        <p v-if="mcpError" class="danger">{{ mcpError }}</p>
        <div v-else class="mcp-body">
          <div class="mcp-switches">
            <div class="switch-row">
              <div class="switch-info">
                <span class="switch-title">启用 MCP 服务</span>
                <span class="switch-desc">开启后允许局域网 AI 客户端接入知识图谱</span>
              </div>
              <NSwitch
                :value="mcpConfig?.enabled ?? false"
                :loading="mcpSaving"
                :disabled="!mcpConfig || mcpSaving"
                @update:value="onToggleMcpEnabled"
              />
            </div>

            <div class="switch-row">
              <div class="switch-info">
                <span class="switch-title">允许 AI 写入</span>
                <span class="switch-desc">关闭时仅开放只读查询；总开关关闭时自动禁用</span>
              </div>
              <NSwitch
                :value="mcpConfig?.allow_write ?? false"
                :loading="mcpSaving"
                :disabled="!mcpConfig || !mcpConfig.enabled || mcpSaving"
                @update:value="onToggleMcpAllowWrite"
              />
            </div>
          </div>

          <div class="mcp-summary">
            <div class="mcp-endpoint-row">
              <span class="kv-label">接口地址</span>
              <div class="mcp-endpoint-val">
                <span class="mono endpoint-text" :title="mcpEndpointUrl">{{ mcpEndpointUrl }}</span>
                <CopyButton :value="mcpEndpointUrl" label="复制" title="复制 MCP 接口地址" />
              </div>
            </div>
            <div class="kv-row">
              <span class="kv-label">开放工具</span>
              <span class="kv-value">
                <template v-if="mcpConfig && mcpConfig.enabled">
                  共 {{ mcpConfig.tool_count }} 个（只读 {{ mcpReadCount }} · 写入 {{ mcpConfig.allow_write ? mcpWriteCount : 0 }}）
                </template>
                <template v-else-if="mcpConfig">
                  已停用（读 {{ mcpReadCount }} / 写 {{ mcpWriteCount }} 暂不可用）
                </template>
                <template v-else>—</template>
              </span>
            </div>
            <p class="mcp-hint">局域网设备凭访问令牌即可接入</p>
          </div>
        </div>
      </section>

      <section class="card panel panel--wide">
        <div class="backup-top-bar">
          <div class="backup-top-title">
            <h2 class="panel-title">备份管理</h2>
            <span v-if="backups" class="panel-note">
              自动热备 {{ backups.counts.auto_cypher }} · 手动热备 {{ backups.counts.manual }}
              <template v-if="backups.counts.auto_dump > 0"> · 历史归档 {{ backups.counts.auto_dump }}</template>
            </span>
          </div>
          <NButton type="primary" size="small" :loading="creatingBackup" @click="onCreateManualBackup">
            立即手动备份
          </NButton>
        </div>

        <p v-if="backupsError" class="danger block">{{ backupsError }}</p>

        <div class="backup-policy">
          <div class="policy-fields">
            <label class="policy-field">
              <span class="policy-label">自动每日热备最大份数（1–30）</span>
              <NInputNumber
                v-model:value="autoCypherKeep"
                size="small"
                :min="1"
                :max="30"
                :precision="0"
                :disabled="!backups || savingBackupConfig"
              />
            </label>

            <label class="policy-field">
              <span class="policy-label">历史归档保留份数（0–10）</span>
              <NInputNumber
                v-model:value="autoDumpKeep"
                size="small"
                :min="0"
                :max="10"
                :precision="0"
                :disabled="!backups || savingBackupConfig"
              />
            </label>

            <label class="policy-field">
              <span class="policy-label">手动备份最大份数（1–50）</span>
              <NInputNumber
                v-model:value="manualKeep"
                size="small"
                :min="1"
                :max="50"
                :precision="0"
                :disabled="!backups || savingBackupConfig"
              />
            </label>
          </div>

          <NButton
            size="small"
            secondary
            :loading="savingBackupConfig"
            :disabled="!backups"
            @click="onSaveBackupConfig"
          >
            保存策略并清理超额
          </NButton>
        </div>

        <div class="backup-group">
          <div class="backup-group-head">
            <h3 class="backup-group-title">自动备份（backups/auto）</h3>
            <span class="panel-note">共 {{ autoBackups.length }} 份</span>
          </div>
          <p v-if="autoBackups.length === 0" class="muted">暂无自动备份文件。</p>
          <div v-else class="backup-table">
            <div class="backup-row backup-head">
              <span>文件名</span>
              <span>格式</span>
              <span>大小</span>
              <span>备份时间</span>
              <span class="col-action">操作</span>
            </div>
            <div v-for="item in autoBackups" :key="'auto:' + item.name" class="backup-row">
              <span class="mono backup-name" :title="item.name">{{ item.name }}</span>
              <span>
                <span class="kind-tag" :class="item.kind === 'dump' ? 'kind-tag--dump' : 'kind-tag--cypher'">
                  {{ backupKindLabel(item.kind) }}
                </span>
              </span>
              <span class="mono backup-meta">{{ formatFileSize(item.size) }}</span>
              <span class="backup-meta">{{ formatDateTime(item.modified_at) || '—' }}</span>
              <span class="col-action">
                <NButton size="tiny" type="error" ghost @click="askDeleteBackup(item)">删除</NButton>
              </span>
            </div>
          </div>
        </div>

        <div class="backup-group">
          <div class="backup-group-head">
            <h3 class="backup-group-title">手动备份（backups/manual）</h3>
            <span class="panel-note">人或 AI 手动备份统一归在此处 · 共 {{ manualBackups.length }} 份</span>
          </div>
          <p v-if="manualBackups.length === 0" class="muted">暂无手动备份文件。</p>
          <div v-else class="backup-table">
            <div class="backup-row backup-head">
              <span>文件名</span>
              <span>格式</span>
              <span>大小</span>
              <span>备份时间</span>
              <span class="col-action">操作</span>
            </div>
            <div v-for="item in manualBackups" :key="'manual:' + item.name" class="backup-row">
              <span class="mono backup-name" :title="item.name">{{ item.name }}</span>
              <span>
                <span class="kind-tag" :class="item.kind === 'dump' ? 'kind-tag--dump' : 'kind-tag--cypher'">
                  {{ backupKindLabel(item.kind) }}
                </span>
              </span>
              <span class="mono backup-meta">{{ formatFileSize(item.size) }}</span>
              <span class="backup-meta">{{ formatDateTime(item.modified_at) || '—' }}</span>
              <span class="col-action">
                <NButton size="tiny" type="error" ghost @click="askDeleteBackup(item)">删除</NButton>
              </span>
            </div>
          </div>
        </div>
      </section>

      <section class="card panel">
        <h2 class="panel-title">运行与门禁</h2>
        <div class="kv-list">
          <div class="kv-row"><span class="kv-label">Schema 门禁</span><span class="kv-value" :class="degraded ? 'danger' : 'success'">{{ degraded ? '未就绪' : '就绪' }}</span></div>
          <div class="kv-row"><span class="kv-label">期望版本</span><span class="kv-value mono">{{ schema.expected || '—' }}</span></div>
          <div class="kv-row"><span class="kv-label">实际版本</span><span class="kv-value mono">{{ schema.actual || '—' }}</span></div>
          <div class="kv-row"><span class="kv-label">统计生成时间</span><span class="kv-value">{{ formatDateTime(stats?.generated_at) || '—' }}</span></div>
        </div>
      </section>

      <section class="card panel" :class="{ 'is-stale': backupStale }">
        <h2 class="panel-title">备份状态</h2>
        <div class="kv-list">
          <div class="kv-row"><span class="kv-label">状态</span><span class="kv-value">{{ backup?.status || '未就绪' }}</span></div>
          <div class="kv-row"><span class="kv-label">最近完成</span><span class="kv-value">{{ formatDateTime(backup?.finished_at) || '—' }}</span></div>
          <div class="kv-row"><span class="kv-label">快照</span><span class="kv-value mono">{{ backup?.snapshot || '—' }}</span></div>
          <div class="kv-row"><span class="kv-label">文件年龄</span><span class="kv-value">{{ stats?.backup_meta?.age_seconds != null ? Math.round((stats.backup_meta.age_seconds as number) / 3600) + ' 小时' : '—' }}</span></div>
        </div>
        <p v-if="backupStale" class="stale-hint">备份状态超过 36 小时未更新。</p>
        <p v-if="backup?.error" class="danger">{{ backup.error }}</p>
      </section>

      <section class="card panel" :class="{ 'is-stale': healthStale }">
        <h2 class="panel-title">体检结果</h2>
        <div class="kv-list">
          <div class="kv-row"><span class="kv-label">状态</span><span class="kv-value" :class="healthStatusText === '通过' ? 'success' : 'danger'">{{ healthStatusText }}</span></div>
          <div class="kv-row"><span class="kv-label">检查时间</span><span class="kv-value">{{ formatDateTime(health?.checked_at) || '—' }}</span></div>
          <div class="kv-row">
            <span class="kv-label">H 检查</span>
            <span class="kv-value">{{ health?.passed ?? '—' }} / {{ health?.total ?? '—' }}</span>
          </div>
        </div>
        <div v-if="health?.failed && health.failed.length > 0" class="failed-list">
          <p class="failed-title">失败项：</p>
          <span v-for="item in health.failed" :key="item" class="failed-tag">{{ item }}</span>
        </div>
        <p v-if="healthStale" class="stale-hint">体检结果超过 36 小时未更新。</p>
      </section>

      <section class="card panel panel--wide">
        <div class="panel-head-row">
          <h2 class="panel-title">迁移版本</h2>
          <span class="panel-note">
            当前 schema：<span class="mono">{{ migrations?.schema_version || '—' }}</span>
          </span>
        </div>
        <p v-if="migrationsError" class="danger">{{ migrationsError }}</p>
        <p v-else-if="!migrations || migrations.items.length === 0" class="muted">暂无 :Migration 记录（基线 0001 尚未执行或库为空）。</p>
        <div v-else class="migration-table">
          <div class="migration-row migration-head">
            <span>ID</span><span>名称</span><span>执行时间</span><span>耗时</span><span>快照</span>
          </div>
          <div v-for="item in migrations.items" :key="item.id" class="migration-row">
            <span class="mono">{{ item.id }}</span>
            <span>{{ item.name || '—' }}</span>
            <span>{{ formatDateTime(item.applied_at) || '—' }}</span>
            <span class="mono">{{ item.duration_ms != null ? item.duration_ms + ' ms' : '—' }}</span>
            <span class="mono snapshot">{{ item.snapshot || '—' }}</span>
          </div>
        </div>
      </section>

      <section class="card panel panel--wide">
        <div class="panel-head-row">
          <h2 class="panel-title">附件资产巡检</h2>
          <span class="panel-note">
            图片 {{ assetStats.images ?? 0 }} · 视频 {{ assetStats.videos ?? 0 }} · 死链 {{ assetStats.dead ?? 0 }} ·
            孤儿 {{ assetStats.orphan ?? 0 }}
          </span>
        </div>
        <p v-if="assetsError" class="danger">{{ assetsError }}</p>

        <div class="asset-block">
          <h3 class="asset-title">死链（{{ deadLinks.length }}）</h3>
          <p v-if="deadLinks.length === 0" class="muted">没有死链。</p>
          <ul v-else class="asset-list">
            <li v-for="link in deadLinks.slice(0, 60)" :key="link.section_id + link.url" class="asset-item">
              <span class="mono asset-path">{{ link.path }}</span>
              <span class="mono asset-url">{{ link.url }}</span>
            </li>
          </ul>
          <p v-if="deadLinks.length > 60" class="muted">仅展示前 60 条，其余 {{ deadLinks.length - 60 }} 条省略。</p>
        </div>

        <div class="asset-block">
          <div class="orphan-head">
            <h3 class="asset-title">孤儿文件（{{ orphans.length }}）</h3>
            <div class="orphan-tools">
              <NCheckbox :checked="allOrphansSelected" @update:checked="toggleAllOrphans">全选</NCheckbox>
              <NButton size="tiny" type="error" ghost :disabled="selectedOrphans.length === 0" @click="askDeleteOrphans">
                清理选中（{{ selectedOrphans.length }}）
              </NButton>
            </div>
          </div>
          <p v-if="orphans.length === 0" class="muted">没有孤儿文件。</p>
          <ul v-else class="asset-list">
            <li v-for="orphan in orphans" :key="orphan.path" class="asset-item">
              <NCheckbox
                :checked="selectedOrphans.includes(orphan.path)"
                @update:checked="(checked: boolean) => toggleOrphan(orphan.path, checked)"
              />
              <span class="mono asset-path">{{ orphan.path }}</span>
              <span class="muted asset-size">{{ Math.round((orphan.size || 0) / 1024) }} KB</span>
              <span class="muted asset-size">{{ formatDateTime(orphan.mtime) }}</span>
            </li>
          </ul>
        </div>
      </section>

      <section class="card panel panel--wide">
        <h2 class="panel-title">文档与正文</h2>
        <div class="doc-stats">
          <span>文档 {{ stats?.documents?.total ?? 0 }}（web {{ stats?.documents?.web ?? 0 }} / file {{ stats?.documents?.file ?? 0 }}）</span>
          <span>Section {{ stats?.sections?.total ?? 0 }}（活跃 {{ stats?.sections?.active ?? 0 }}）</span>
          <span>回收站 {{ stats?.archived ?? 0 }}</span>
        </div>
      </section>
    </div>

    <ConfirmDialog
      v-model:show="showDeleteBackup"
      title="删除备份文件"
      :message="
        pendingDeleteBackup
          ? '确定永久删除备份文件「backups/' +
            pendingDeleteBackup.bucket +
            '/' +
            pendingDeleteBackup.name +
            '」？删除后不可恢复。'
          : ''
      "
      confirm-text="删除"
      danger
      :loading="deletingBackup"
      @confirm="confirmDeleteBackup"
      @cancel="cancelDeleteBackup"
    />

    <ConfirmDialog
      v-model:show="showDeleteOrphans"
      title="清理孤儿文件"
      :message="'确定删除选中的 ' + selectedOrphans.length + ' 个孤儿文件？该操作仅删除磁盘上的未引用文件，并写入审计，不可恢复。'"
      confirm-text="删除"
      danger
      :loading="deletingOrphans"
      @confirm="confirmDeleteOrphans"
      @cancel="showDeleteOrphans = false"
    />
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 12px;
}

.admin-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.panel {
  padding: 16px 18px;
}

.panel--wide {
  grid-column: span 3;
}

.panel.is-stale {
  border-color: var(--warning);
  background: var(--warning-soft);
}

.panel-title {
  margin-bottom: 10px;
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
}

.panel-head-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.panel-head-row .panel-title {
  margin-bottom: 0;
}

.panel-note {
  color: var(--text-3);
  font-size: 11px;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  font-size: 11px;
  line-height: 1.5;
}

.status-pill--ok {
  border-color: var(--success);
  background: var(--success-soft);
  color: var(--success);
}

.status-pill--muted {
  border-color: var(--border);
  background: var(--surface-2);
  color: var(--text-3);
}

/* ---- AI MCP 服务 ---- */
.mcp-body {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr);
  gap: 14px 20px;
  align-items: start;
}

.mcp-switches {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 10px 12px;
  border: 1px solid var(--border-soft);
  border-radius: var(--r-sm);
  background: var(--surface-2);
}

.switch-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.switch-title {
  color: var(--text);
  font-size: 13px;
  font-weight: 600;
}

.switch-desc {
  color: var(--text-3);
  font-size: 11px;
}

.mcp-summary {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 14px;
  border: 1px dashed var(--border);
  border-radius: var(--r-sm);
  background: var(--surface);
}

.mcp-endpoint-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 12px;
  padding-bottom: 6px;
  border-bottom: 1px dashed var(--border-soft);
}

.mcp-endpoint-val {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  min-width: 0;
}

.endpoint-text {
  overflow: hidden;
  color: var(--text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mcp-hint {
  margin: 2px 0 0;
  color: var(--text-3);
  font-size: 11px;
}

/* ---- 备份管理 ---- */
.backup-top-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}

.backup-top-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 12px;
}

.backup-top-title .panel-title {
  margin-bottom: 0;
}

.backup-policy {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px 16px;
  padding: 12px 14px;
  border: 1px solid var(--border-soft);
  border-radius: var(--r-sm);
  background: var(--surface-2);
}

.policy-fields {
  display: grid;
  flex: 1 1 480px;
  grid-template-columns: repeat(3, minmax(150px, 1fr));
  gap: 10px 14px;
}

.policy-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.policy-label {
  color: var(--text-2);
  font-size: 11.5px;
}

.backup-group {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--border-soft);
}

.backup-group-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px 12px;
  margin-bottom: 8px;
}

.backup-group-title {
  color: var(--text-2);
  font-size: 12.5px;
  font-weight: 600;
}

.backup-table {
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  overflow: hidden;
}

.backup-row {
  display: grid;
  grid-template-columns: minmax(180px, 1fr) 108px 86px 136px 64px;
  align-items: center;
  gap: 10px;
  padding: 7px 12px;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 12px;
}

.backup-row:last-child {
  border-bottom: 0;
}

.backup-head {
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 10.5px;
}

.backup-name {
  overflow: hidden;
  color: var(--text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.backup-meta {
  color: var(--text-2);
  font-size: 11.5px;
}

.col-action {
  text-align: right;
}

.kind-tag {
  display: inline-block;
  padding: 1px 7px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.5;
  white-space: nowrap;
}

.kind-tag--cypher {
  border-color: var(--info);
  background: var(--info-soft);
  color: var(--info);
}

.kind-tag--dump {
  border-color: var(--accent-deep);
  background: var(--accent-soft);
  color: var(--accent-deep);
}

/* ---- 通用键值与旧面板 ---- */
.kv-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.kv-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 5px;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 12.5px;
}

.kv-label {
  color: var(--text-3);
  font-size: 11px;
}

.kv-value {
  overflow-wrap: anywhere;
  text-align: right;
}

.mono {
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.success {
  color: var(--success);
}

.danger {
  color: var(--danger);
}

.muted {
  color: var(--text-3);
  font-size: 12px;
}

.stale-hint {
  margin-top: 8px;
  color: var(--warning);
  font-size: 11.5px;
}

.failed-list {
  margin-top: 8px;
}

.failed-title {
  color: var(--text-3);
  font-size: 11px;
}

.failed-tag {
  display: inline-block;
  margin: 3px 5px 0 0;
  padding: 0 7px;
  border: 1px solid var(--danger);
  border-radius: var(--r-pill);
  color: var(--danger);
  font-family: var(--font-mono);
  font-size: 10px;
}

.migration-table {
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  overflow: hidden;
}

.migration-row {
  display: grid;
  grid-template-columns: 150px minmax(140px, 1fr) 150px 90px minmax(160px, 1.2fr);
  gap: 10px;
  padding: 7px 12px;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 12px;
}

.migration-row:last-child {
  border-bottom: 0;
}

.migration-head {
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 10.5px;
}

.snapshot {
  overflow: hidden;
  color: var(--text-3);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.asset-block {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--border-soft);
}

.asset-title {
  margin-bottom: 5px;
  color: var(--text-2);
  font-size: 12.5px;
  font-weight: 600;
}

.asset-list {
  margin: 0;
  padding: 0;
  max-height: 260px;
  overflow-y: auto;
  list-style: none;
}

.asset-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 2px;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 11px;
}

.asset-path {
  flex: 1;
  overflow: hidden;
  color: var(--text-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.asset-url {
  color: var(--text-3);
  font-size: 10px;
  overflow-wrap: anywhere;
}

.asset-size {
  flex: 0 0 auto;
  color: var(--text-3);
  font-size: 10px;
}

.orphan-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.orphan-tools {
  display: flex;
  align-items: center;
  gap: 12px;
}

.doc-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  color: var(--text-2);
  font-size: 12px;
}

@media (max-width: 1023.98px) {
  .admin-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .panel--wide {
    grid-column: span 1;
  }

  .mcp-body {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 767.98px) {
  .policy-fields {
    grid-template-columns: minmax(0, 1fr);
  }

  .backup-head {
    display: none;
  }

  .backup-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 10px;
    padding: 10px 12px;
  }

  .backup-name {
    flex: 1 0 100%;
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .col-action {
    margin-left: auto;
  }
}
</style>
