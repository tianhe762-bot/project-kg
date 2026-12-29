<script setup lang="ts">
import { computed, onActivated, onDeactivated, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { NAlert, NButton, NSpin } from 'naive-ui'

import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import type { GNode, Label } from '@/api/types'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { listEntities } from '@/features/entities/api'
import { COUNT_CARDS, fetchDashboardStats, isStale } from '@/features/dashboard/stats'
import type { DashboardStatsView, RecentNodeView } from '@/features/dashboard/stats'
import { ALL_LABELS, LABEL_ZH, STATUS_ENUMS } from '@/registry'
import { useSessionStore } from '@/stores/session'
import { formatDateTime, formatRelativeTime, statusTone } from '@/utils/format'
import { currentMutationSeq, shouldRefreshOnActivate } from '@/utils/freshness'
import { useScrollMemory } from '@/utils/navigation'

defineOptions({ name: 'DashboardPage' })

/** 仪表盘（docs/11 §4.2）：类型计数/状态分布、未解决 Issue、离线 Server、最近更新、备份/体检状态。 */
const router = useRouter()
const session = useSessionStore()
useScrollMemory()

const loading = ref(true)
const error = ref('')
const stats = ref<DashboardStatsView | null>(null)
const unresolvedIssues = ref<GNode[]>([])
const offlineServers = ref<GNode[]>([])

const counts = computed(() => stats.value?.counts || {})
const countsActive = computed(() => stats.value?.counts_active || {})

/** 故障处理：未解决 = active 组；已解决 = 注册表 resolved 组（都不含业务归档/空状态）。 */
const issueUnresolved = computed(() => stats.value?.issues?.unresolved ?? 0)
const issueResolved = computed(() => stats.value?.issues?.resolved ?? 0)

const recent = computed<RecentNodeView[]>(() => stats.value?.recent || [])

interface DistributionRow {
  label: Label
  total: number
  items: Array<{ status: string; text: string; count: number; percent: number; tone: string }>
}

const distributionRows = computed<DistributionRow[]>(() => {
  const source = stats.value?.status_distribution || {}
  return ALL_LABELS.map((label) => {
    const dist = source[label] || {}
    const total = Object.values(dist).reduce((sum, value) => sum + Number(value || 0), 0)
    const order = [...(STATUS_ENUMS[label] || [])]
    const statuses = Object.keys(dist)
    statuses.sort((a, b) => {
      const indexA = order.indexOf(a)
      const indexB = order.indexOf(b)
      if (indexA === -1 && indexB === -1) return a.localeCompare(b)
      if (indexA === -1) return 1
      if (indexB === -1) return -1
      return indexA - indexB
    })
    return {
      label,
      total,
      items: statuses.map((status) => {
        const count = Number(dist[status] || 0)
        return {
          status,
          text: status ? status : '未设置',
          count,
          percent: total > 0 ? Math.round((count / total) * 100) : 0,
          tone: statusTone(status)
        }
      })
    }
  })
})

const subtitleText = computed(
  () => '欢迎回来，' + (session.username || '管理员') + '。档案为主、图谱为辅。'
)

const backupStale = computed(() => isStale(stats.value?.backup_meta))
const healthStale = computed(() => isStale(stats.value?.health_meta))

const backupText = computed(() => {
  const backup = stats.value?.backup
  if (!backup) return '未就绪'
  if (backup.status && backup.status !== 'ok' && backup.status !== 'success') return '异常：' + (backup.error || backup.status)
  return '正常'
})

const healthText = computed(() => {
  const health = stats.value?.health
  if (!health) return '未就绪'
  if (health.status && health.status !== 'ok' && health.status !== 'pass') return '异常'
  return '通过'
})

const healthDetail = computed(() => {
  const health = stats.value?.health
  if (!health) return '尚未运行体检（graph_health_v2.py --save）'
  if (typeof health.passed === 'number' && typeof health.total === 'number') {
    return 'H 检查 ' + health.passed + ' / ' + health.total + ' 通过'
  }
  return health.failed && health.failed.length > 0 ? '失败：' + health.failed.join('、') : '体检记录已生成'
})

let loadSeq = 0
let wasDeactivated = false
let lastLoadedAt = 0
let lastMutationSeq = -1

async function load(silent = false): Promise<void> {
  const seq = ++loadSeq
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  try {
    const [nextStats, issues, servers] = await Promise.all([
      fetchDashboardStats(),
      listEntities({ label: 'Issue', status_group: 'active', limit: 8, sort: 'updated_at', order: 'desc' }),
      listEntities({ label: 'Server', status: 'offline', limit: 8 })
    ])
    if (seq !== loadSeq) return
    stats.value = nextStats
    unresolvedIssues.value = issues.items || []
    offlineServers.value = servers.items || []
    lastLoadedAt = Date.now()
    lastMutationSeq = currentMutationSeq()
    if (silent) error.value = ''
  } catch (err) {
    if (seq !== loadSeq) return
    if (!silent) error.value = errorMessage(err)
  } finally {
    if (!silent && seq === loadSeq) loading.value = false
  }
}

function openNode(label: string, id: string): void {
  void router.push('/e/' + label + '/' + encodeURIComponent(id))
}

onMounted(() => {
  void load(false)
})

onDeactivated(() => {
  wasDeactivated = true
})

onActivated(() => {
  if (!wasDeactivated) return
  wasDeactivated = false
  if (!loading.value && shouldRefreshOnActivate(lastLoadedAt, lastMutationSeq)) {
    void load(true)
  }
})
</script>

<template>
  <div class="page">
    <PageHeader title="仪表盘" :subtitle="subtitleText">
      <template #actions>
        <NButton size="small" :loading="loading" @click="() => load(false)">刷新</NButton>
      </template>
    </PageHeader>

    <NAlert v-if="stats?.degraded" type="warning" title="Schema 门禁未就绪" :bordered="false" class="block">
      当前库 schema 版本与 v4 期望不一致（期望 {{ stats?.schema?.expected || '4.0' }}，实际
      {{ stats?.schema?.actual || '未知' }}）。读接口可用，写接口将被拒绝。
    </NAlert>

    <ErrorState v-if="error" :message="error" @retry="() => load(false)" />

    <NSpin v-else :show="loading">
      <div class="dash-grid">
        <section class="card stat-panel">
          <div class="panel-head">
            <h2 class="panel-title">类型计数</h2>
            <span class="panel-note">共 {{ stats?.total ?? 0 }} 个实体</span>
          </div>
          <RouterLink
            v-for="card in COUNT_CARDS"
            :key="card.key"
            :to="card.to"
            class="stat-row"
          >
            <EntityIcon :label="card.labelKey as Label" :size="15" />
            <span class="stat-name">{{ card.label }}</span>
            <span class="stat-count">{{ counts[card.key] ?? 0 }}</span>
            <span class="stat-active">活跃 {{ countsActive[card.key] ?? 0 }}</span>
          </RouterLink>
          <div class="stat-foot">
            <RouterLink to="/trash" class="foot-link">回收站 {{ stats?.archived ?? 0 }}</RouterLink>
            <RouterLink to="/docs" class="foot-link">
              文档 {{ stats?.documents?.total ?? 0 }} · 正文 {{ stats?.sections?.total ?? 0 }}
            </RouterLink>
          </div>
        </section>

        <section class="card list-panel">
          <div class="panel-head">
            <h2 class="panel-title">未解决 Issue</h2>
            <span class="panel-more">{{ stats?.issues?.unresolved ?? 0 }} 条</span>
            <RouterLink to="/e/Issue" class="panel-more">全部 Issue</RouterLink>
          </div>
          <EmptyState v-if="!loading && unresolvedIssues.length === 0" compact title="没有未解决 Issue" />
          <RouterLink
            v-for="node in unresolvedIssues"
            :key="node.id"
            :to="'/e/Issue/' + node.id"
            class="line-item"
          >
            <EntityIcon label="Issue" :size="14" />
            <span class="line-name">{{ node.name }}</span>
            <StatusBadge :status="node.status" size="sm" />
          </RouterLink>
        </section>

        <section class="card list-panel">
          <div class="panel-head">
            <h2 class="panel-title">离线 Server</h2>
            <RouterLink to="/e/Server" class="panel-more">全部 {{ stats?.servers?.total ?? 0 }}</RouterLink>
          </div>
          <EmptyState v-if="!loading && offlineServers.length === 0" compact title="没有离线服务器" />
          <RouterLink
            v-for="node in offlineServers"
            :key="node.id"
            :to="'/e/Server/' + node.id"
            class="line-item"
          >
            <EntityIcon label="Server" :size="14" />
            <span class="line-name">{{ node.name }}</span>
            <span v-if="node.sub" class="line-sub">{{ node.sub }}</span>
            <StatusBadge :status="node.status" size="sm" />
          </RouterLink>
        </section>

        <section class="card fix-panel">
          <div class="panel-head">
            <h2 class="panel-title">故障处理</h2>
            <RouterLink to="/e/Issue" class="panel-more">全部 {{ stats?.issues?.total ?? 0 }}</RouterLink>
          </div>
          <div class="fix-counts">
            <RouterLink to="/e/Issue" class="fix-count">
              <span class="fix-num fix-num--active">{{ issueUnresolved }}</span>
              <span class="fix-label">未解决</span>
            </RouterLink>
            <RouterLink to="/e/Issue" class="fix-count">
              <span class="fix-num fix-num--resolved">{{ issueResolved }}</span>
              <span class="fix-label">已解决</span>
            </RouterLink>
          </div>
        </section>

        <section class="card status-panel" :class="{ 'is-stale': backupStale }">
          <div class="panel-head">
            <h2 class="panel-title">备份状态</h2>
            <span class="state-pill" :class="{ warn: backupStale }">{{ backupText }}</span>
          </div>
          <p class="meta-line">最近完成：{{ formatDateTime(stats?.backup?.finished_at) || '—' }}</p>
          <p class="meta-line">{{ formatRelativeTime(stats?.backup?.finished_at) || '无记录' }}</p>
          <p v-if="stats?.backup?.snapshot" class="meta-line mono-line">{{ stats?.backup?.snapshot }}</p>
          <p v-if="backupStale" class="stale-hint">数据已超过 36 小时未更新，请检查每日备份。</p>
        </section>

        <section class="card status-panel" :class="{ 'is-stale': healthStale }">
          <div class="panel-head">
            <h2 class="panel-title">体检状态</h2>
            <span class="state-pill" :class="{ warn: healthStale }">{{ healthText }}</span>
          </div>
          <p class="meta-line">{{ healthDetail }}</p>
          <p class="meta-line">检查时间：{{ formatDateTime(stats?.health?.checked_at) || '—' }}</p>
          <p v-if="healthStale" class="stale-hint">体检结果已超过 36 小时未更新。</p>
        </section>

        <section class="card dist-panel">
          <div class="panel-head">
            <h2 class="panel-title">状态分布</h2>
            <span class="panel-note">按注册表 status.groups</span>
          </div>
          <div v-for="row in distributionRows" :key="row.label" class="dist-row">
            <div class="dist-head">
              <EntityIcon :label="row.label" :size="13" />
              <span class="dist-label">{{ LABEL_ZH[row.label] }}</span>
              <span class="dist-total">{{ row.total }}</span>
            </div>
            <div class="dist-bar" role="img" :aria-label="LABEL_ZH[row.label] + ' 状态分布'">
              <span
                v-for="segment in row.items"
                :key="segment.status"
                class="dist-segment"
                :class="'tone-' + segment.tone"
                :style="{ width: Math.max(segment.percent, 2) + '%' }"
                :title="segment.text + '：' + segment.count"
              />
            </div>
            <div class="dist-legend">
              <span v-for="segment in row.items" :key="segment.status" class="legend-item">
                <i class="legend-dot" :class="'tone-' + segment.tone" />
                {{ segment.text }} {{ segment.count }}
              </span>
            </div>
          </div>
        </section>

        <section class="card recent-panel">
          <div class="panel-head">
            <h2 class="panel-title">最近更新</h2>
            <span class="panel-note">最近 20 条</span>
          </div>
          <EmptyState v-if="!loading && recent.length === 0" compact title="暂无更新记录" />
          <button
            v-for="item in recent"
            :key="item.id"
            type="button"
            class="recent-row"
            @click="openNode(item.label, item.id)"
          >
            <EntityIcon :label="item.label as Label" :size="14" />
            <span class="recent-name">{{ item.name }}</span>
            <span class="recent-type">{{ LABEL_ZH[item.label as Label] || item.label }}</span>
            <StatusBadge :status="item.status" size="sm" />
            <span class="recent-time">{{ formatRelativeTime(item.updated_at) || formatDateTime(item.updated_at) }}</span>
          </button>
        </section>
      </div>
    </NSpin>
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 14px;
}

.dash-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.stat-panel,
.list-panel,
.status-panel,
.fix-panel,
.dist-panel,
.recent-panel {
  padding: 16px 18px;
}

.fix-counts {
  display: flex;
  gap: 10px;
}

.fix-count {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 10px 6px;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  background: var(--surface-2);
  color: var(--text);
  text-decoration: none;
}

.fix-count:hover {
  text-decoration: none;
  border-color: var(--border-strong);
}

.fix-num {
  font-family: var(--font-mono);
  font-size: 22px;
  font-weight: 700;
  line-height: 1.2;
}

.fix-num--active {
  color: var(--warning);
}

.fix-num--resolved {
  color: var(--success);
}

.fix-label {
  color: var(--text-3);
  font-size: 11px;
}

.recent-panel {
  grid-column: span 3;
}

.dist-panel {
  grid-column: span 3;
}

.panel-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.panel-title {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
}

.panel-note,
.panel-more {
  color: var(--text-3);
  font-size: 11.5px;
}

.panel-more:hover {
  color: var(--accent-deep);
}

.stat-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 2px;
  border-bottom: 1px dashed var(--border-soft);
  color: var(--text);
  text-decoration: none;
}

.stat-row:hover {
  text-decoration: none;
  color: var(--accent-deep);
}

.stat-name {
  flex: 1;
  font-size: 13px;
}

.stat-count {
  font-family: var(--font-mono);
  font-size: 15px;
  font-weight: 600;
}

.stat-active {
  color: var(--text-3);
  font-size: 10.5px;
}

.stat-foot {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin-top: 10px;
}

.foot-link {
  color: var(--text-3);
  font-size: 11.5px;
}

.foot-link:hover {
  color: var(--accent-deep);
}

.line-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 2px;
  border-bottom: 1px dashed var(--border-soft);
  color: var(--text);
  font-size: 12.5px;
  text-decoration: none;
}

.line-item:hover {
  text-decoration: none;
  color: var(--accent-deep);
}

.line-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.line-sub {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.state-pill {
  padding: 1px 9px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  color: var(--success);
  font-size: 11px;
}

.state-pill.warn {
  border-color: var(--warning);
  background: var(--warning-soft);
  color: var(--warning);
}

.status-panel.is-stale {
  border-color: var(--warning);
  background: var(--warning-soft);
}

.meta-line {
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.8;
}

.mono-line {
  font-family: var(--font-mono);
  font-size: 10.5px;
  overflow-wrap: anywhere;
}

.stale-hint {
  margin-top: 6px;
  color: var(--warning);
  font-size: 11.5px;
}

.dist-row {
  padding: 8px 0;
  border-bottom: 1px dashed var(--border-soft);
}

.dist-row:last-child {
  border-bottom: 0;
}

.dist-head {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 5px;
}

.dist-label {
  flex: 1;
  font-size: 12.5px;
}

.dist-total {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 11px;
}

.dist-bar {
  display: flex;
  gap: 2px;
  height: 8px;
  overflow: hidden;
  border-radius: var(--r-pill);
  background: var(--surface-2);
}

.dist-segment {
  display: block;
  height: 100%;
  min-width: 3px;
}

.dist-segment.tone-active,
.legend-dot.tone-active {
  background: var(--success);
}

.dist-segment.tone-warning,
.legend-dot.tone-warning {
  background: var(--warning);
}

.dist-segment.tone-danger,
.legend-dot.tone-danger {
  background: var(--danger);
}

.dist-segment.tone-muted,
.legend-dot.tone-muted {
  background: var(--text-3);
}

.dist-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 5px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--text-3);
  font-size: 10.5px;
}

.legend-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.recent-row {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 7px 2px;
  border: 0;
  border-bottom: 1px dashed var(--border-soft);
  background: transparent;
  color: var(--text);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

.recent-row:hover {
  color: var(--accent-deep);
}

.recent-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-type {
  color: var(--text-3);
  font-size: 10.5px;
}

.recent-time {
  min-width: 66px;
  color: var(--text-3);
  font-size: 10.5px;
  text-align: right;
}

@media (max-width: 1023.98px) {
  .dash-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .recent-panel,
  .dist-panel {
    grid-column: span 2;
  }
}

@media (max-width: 767.98px) {
  .dash-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .recent-panel,
  .dist-panel {
    grid-column: span 1;
  }

  .recent-type {
    display: none;
  }
}
</style>
