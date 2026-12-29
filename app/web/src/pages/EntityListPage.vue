<script setup lang="ts">
import { computed, h, nextTick, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from 'vue'
import type { DataTableColumns } from 'naive-ui'
import { NButton, NDataTable, NInput, NPagination, NSelect } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'

import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import type { EntityListQuery, GNode, Label } from '@/api/types'
import CreateEntityModal from '@/features/entities/CreateEntityModal.vue'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { listEntities } from '@/features/entities/api'
import {
  GROUP_LABELS,
  fieldOf,
  primaryField
} from '@/features/entities/meta'
import { useMobile } from '@/features/common/useMobile'
import { ALL_LABELS, ENTITY_TYPES, LABEL_ZH, STATUS_ENUMS, STATUS_SPECS, statusLabel } from '@/registry'
import { currentMutationSeq, shouldRefreshOnActivate } from '@/utils/freshness'
import { useScrollMemory } from '@/utils/navigation'

defineOptions({ name: 'EntityListPage' })

/** 实体列表（docs/11 §4.2）：注册表 list_columns + 服务端筛选/排序/分页 + <768px 卡片。 */
const route = useRoute()
const router = useRouter()
const isMobile = useMobile()
useScrollMemory()

/** 仅在当前路由确为实体列表页时读取 :type，避免离页到详情/其它页面时误改 label 触发重载。 */
const routeLabel = computed<string>(() =>
  route.name === 'entity-list' ? String(route.params.type || '') : ''
)
const label = ref<Label>((routeLabel.value || '') as Label)
const isValidLabel = computed(() => (ALL_LABELS as string[]).includes(label.value))

const loading = ref(false)
const error = ref('')
const rows = ref<GNode[]>([])
const total = ref(0)

const statusValue = ref('')
const keywordInput = ref('')
const keyword = ref('')
const sort = ref('name')
const order = ref<'asc' | 'desc'>('asc')
const page = ref(1)
const pageSize = ref(20)
const showCreate = ref(false)
let keywordTimer: number | null = null

/**
 * 每类实体独立的默认筛选（2026-12-10）。
 * 默认全部状态，不用系统默认隐藏任何记录；用户显式选择后仍按类型独立持久化。
 */
const DEFAULT_STATUS: Partial<Record<Label, string>> = {
  Server: '',
  Service: '',
  Project: '',
  Issue: ''
}

/** 每个实体类型上次使用的筛选状态；持久化到 localStorage，刷新后恢复。 */
type ListState = { statusValue: string; sort: string; order: 'asc' | 'desc'; page: number; pageSize: number }

const STORAGE_KEY = 'kg-web:list-state:v1'

/** 一次读出全部类型的已保存状态；解析失败按空处理（不阻塞页面）。 */
function readAllStates(): Partial<Record<Label, ListState>> {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? (parsed as Partial<Record<Label, ListState>>) : {}
  } catch {
    return {}
  }
}

/** 内存镜像：页面内切换类型时免去反复读盘，同时作为写回源。 */
const stateByLabel: Partial<Record<Label, ListState>> = readAllStates()

function defaultState(lbl: Label): ListState {
  return {
    statusValue: DEFAULT_STATUS[lbl] ?? '',
    sort: 'name',
    order: 'asc',
    page: 1,
    pageSize: 20
  }
}

/** 校验并规整读到的状态，避免旧版本或手改的脏数据带坏页面。 */
function sanitize(raw: ListState | undefined, lbl: Label): ListState {
  const base = defaultState(lbl)
  if (!raw) return base
  const order = raw.order === 'desc' ? 'desc' : 'asc'
  const page = Number.isFinite(raw.page) && raw.page > 0 ? Math.floor(raw.page) : base.page
  const pageSize = [20, 50, 100].includes(raw.pageSize) ? raw.pageSize : base.pageSize
  return {
    statusValue: typeof raw.statusValue === 'string' ? raw.statusValue : base.statusValue,
    sort: typeof raw.sort === 'string' && raw.sort ? raw.sort : base.sort,
    order,
    page,
    pageSize
  }
}

let applyingState = false

/** 切换实体类型时载入该类型的独立状态，避免筛选条件互相污染。 */
function applyState(lbl: Label): void {
  applyingState = true
  const s = sanitize(stateByLabel[lbl], lbl)
  statusValue.value = s.statusValue
  keywordInput.value = ''
  keyword.value = ''
  if (keywordTimer !== null) {
    window.clearTimeout(keywordTimer)
    keywordTimer = null
  }
  sort.value = s.sort
  order.value = s.order
  page.value = s.page
  pageSize.value = s.pageSize
  void nextTick(() => {
    applyingState = false
  })
}

function persistState(): void {
  if (!isValidLabel.value) return
  const current: ListState = {
    statusValue: statusValue.value,
    sort: sort.value,
    order: order.value,
    page: page.value,
    pageSize: pageSize.value
  }
  stateByLabel[label.value] = current
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(stateByLabel))
  } catch {
    // 隐私模式或配额满：持久化失败不影响当前页面使用
  }
}

/** 把当前类型的筛选恢复为默认值（并同步写回 localStorage）。 */
function resetCurrentState(): void {
  if (!isValidLabel.value) return
  const base = defaultState(label.value)
  statusValue.value = base.statusValue
  keywordInput.value = ''
  keyword.value = ''
  if (keywordTimer !== null) {
    window.clearTimeout(keywordTimer)
    keywordTimer = null
  }
  sort.value = base.sort
  order.value = base.order
  page.value = base.page
  pageSize.value = base.pageSize
  persistState()
}

function onKeywordInput(value: string): void {
  keywordInput.value = value
  if (keywordTimer !== null) window.clearTimeout(keywordTimer)
  keywordTimer = window.setTimeout(() => {
    keyword.value = value.trim()
    page.value = 1
  }, 260)
}

onBeforeUnmount(() => {
  if (keywordTimer !== null) window.clearTimeout(keywordTimer)
})

const statusOptions = computed(() => {
  const options: Array<{ label: string; value: string }> = [{ label: '全部状态', value: '' }]
  if (!isValidLabel.value) return options
  const groups = STATUS_SPECS[label.value]?.groups || { active: [], resolved: [], archived: [] }
  const groupKeys: Array<'active' | 'resolved' | 'archived'> = ['active', 'resolved', 'archived']
  for (const group of groupKeys) {
    if (groups[group].length > 0) {
      options.push({ label: GROUP_LABELS[group], value: 'group:' + group })
    }
  }
  for (const status of STATUS_ENUMS[label.value] || []) {
    options.push({ label: statusLabel(status) + '（' + status + '）', value: 'status:' + status })
  }
  return options
})

const sortOptions = computed(() => {
  if (!isValidLabel.value) return []
  const nameField = primaryField(label.value)
  return [
    { label: fieldOf(label.value, nameField)?.label || '名称', value: 'name' },
    { label: '更新时间', value: 'updated_at' },
    { label: '创建时间', value: 'created_at' },
    { label: '状态', value: 'status' }
  ]
})

const subtitle = computed(() => {
  if (!isValidLabel.value) return '未知实体类型：' + String(label.value)
  return '共 ' + total.value + ' 条 · ' + LABEL_ZH[label.value] + '档案列表'
    + (activeStatusText.value ? ' · 当前筛选：' + activeStatusText.value : '')
})

/** 当前状态筛选文案（默认空=全部状态；仅用户显式筛选或旧本地状态才非空）。 */
const activeStatusText = computed(() => {
  if (!statusValue.value) return ''
  return statusOptions.value.find((option) => option.value === statusValue.value)?.label || statusValue.value
})

function clearStatusFilter(): void {
  statusValue.value = ''
}

/** 列表响应仅含 {name,sub,status}：次级列优先取后端 additive 字段，缺失时从 sub 派生。 */
const SUB_INDEX: Partial<Record<Label, Record<string, number>>> = {
  Server: { ip: 0 },
  Service: { port: 0, server_name: 1 }
}

const columns = computed<DataTableColumns<GNode>>(() => {
  if (!isValidLabel.value) return []
  const keys = ENTITY_TYPES[label.value]?.list_columns || []
  return keys.map((key, index) => {
    const spec = fieldOf(label.value, key)
    return {
      title: spec?.label || key,
      key,
      width: index === 0 ? 260 : 150,
      render: (row: GNode) => renderCell(row, key)
    }
  })
})

function subParts(row: GNode): string[] {
  return String(row.sub || '')
    .split(' · ')
    .filter((item) => item !== '')
}

function cellText(row: GNode, key: string): string {
  if (key === primaryField(label.value) || key === 'name') return row.name
  // 后端列表项若追加了 list_columns 字段（additive），优先使用；
  // 缺失时按 sub（"ip" / "port · server_name"）顺序派生。
  const extra = row as unknown as Record<string, unknown>
  const raw = extra[key]
  if (raw !== undefined && raw !== null && raw !== '') {
    if (typeof raw === 'boolean') return raw ? '是' : '否'
    return String(raw)
  }
  const index = SUB_INDEX[label.value]?.[key]
  if (typeof index === 'number') {
    const parts = subParts(row)
    return parts[index] || '—'
  }
  return '—'
}

function renderCell(row: GNode, key: string) {
  if (key === 'status') {
    return h(StatusBadge, { status: row.status || '', size: 'sm' })
  }
  if (key === primaryField(label.value) || key === 'name') {
    return h('span', { class: 'name-cell' }, [
      h(EntityIcon, { label: label.value, size: 15 }),
      h('span', { class: 'name-text' }, row.name)
    ])
  }
  const text = cellText(row, key)
  return h('span', { class: text === '—' ? 'muted' : 'cell-text' }, text)
}

function parseStatusFilter(value: string): { status?: string; status_group?: EntityListQuery['status_group'] } {
  if (value.startsWith('status:')) return { status: value.slice('status:'.length) }
  if (value.startsWith('group:')) {
    return { status_group: value.slice('group:'.length) as EntityListQuery['status_group'] }
  }
  return {}
}

let loadSeq = 0
let wasDeactivated = false
let lastLoadedAt = 0
let lastMutationSeq = -1

async function load(silent = false): Promise<void> {
  if (!isValidLabel.value) return
  const seq = ++loadSeq
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  const filter = parseStatusFilter(statusValue.value)
  try {
    const data = await listEntities({
      label: label.value,
      q: keyword.value || undefined,
      status: filter.status,
      status_group: filter.status_group,
      sort: sort.value,
      order: order.value,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value
    })
    if (seq !== loadSeq) return
    rows.value = data.items || []
    total.value = data.total || 0
    lastLoadedAt = Date.now()
    lastMutationSeq = currentMutationSeq()
    if (silent) error.value = ''
  } catch (err) {
    if (seq !== loadSeq) return
    if (!silent) {
      error.value = errorMessage(err)
      rows.value = []
      total.value = 0
    }
  } finally {
    if (!silent && seq === loadSeq) loading.value = false
  }
}

const queryKey = computed(() =>
  [label.value, keyword.value, statusValue.value, sort.value, order.value, page.value, pageSize.value].join('|')
)

if (label.value) {
  applyState(label.value)
}

// 仅在真正切换到另一个实体类型时才重新载入该类型状态；从详情页返回同类型时不重置页码与数据
watch(routeLabel, (nextLabel) => {
  if (!nextLabel || nextLabel === label.value) return
  label.value = nextLabel as Label
  applyState(label.value)
})

watch(
  [statusValue, sort, order, page, pageSize],
  () => {
    if (applyingState) return
    persistState()
  }
)

watch(
  queryKey,
  () => {
    void load(false)
  },
  { immediate: true }
)

watch([statusValue, sort], () => {
  if (applyingState) return
  page.value = 1
})

onDeactivated(() => {
  wasDeactivated = true
})

onActivated(() => {
  if (!wasDeactivated) return
  wasDeactivated = false
  // 若激活同时已因切换实体类型触发了正常加载，则不再重复静默刷新
  if (routeLabel.value && routeLabel.value !== label.value) return
  if (!loading.value && shouldRefreshOnActivate(lastLoadedAt, lastMutationSeq)) {
    void load(true)
  }
})

function toggleOrder(): void {
  order.value = order.value === 'asc' ? 'desc' : 'asc'
}

function openRow(row: GNode): void {
  void router.push('/e/' + row.label + '/' + encodeURIComponent(row.id))
}

function onPageChange(value: number): void {
  page.value = value
}

function onPageSizeChange(value: number): void {
  pageSize.value = value
  page.value = 1
}

</script>

<template>
  <div class="page">
    <PageHeader :title="(isValidLabel ? LABEL_ZH[label] : '实体') + '档案'" :subtitle="subtitle">
      <template #actions>
        <NButton
          v-if="isValidLabel && label !== 'Core' && !isMobile"
          size="small"
          type="primary"
          @click="showCreate = true"
        >
          + 新建{{ LABEL_ZH[label] }}
        </NButton>
        <NButton size="small" :loading="loading" @click="() => load(false)">刷新</NButton>
      </template>
    </PageHeader>

    <ErrorState v-if="!isValidLabel" title="未知实体类型" :message="'不支持的类型：' + String(label)" :retryable="false">
      <RouterLink to="/" class="back-link">回到仪表盘</RouterLink>
    </ErrorState>

    <template v-else>
      <div class="card toolbar">
        <NInput
          :value="keywordInput"
          class="search-input"
          size="small"
          clearable
          :placeholder="'筛选当前' + LABEL_ZH[label] + '（名称 / 别名 / 摘要）…'"
          @update:value="onKeywordInput"
        />
        <NSelect v-model:value="statusValue" class="filter-select" size="small" :options="statusOptions" />
        <span v-if="activeStatusText" class="filter-badge">当前筛选：{{ activeStatusText }}</span>
        <NButton v-if="activeStatusText" size="tiny" quaternary @click="clearStatusFilter">显示全部</NButton>
        <NSelect v-model:value="sort" class="filter-select" size="small" :options="sortOptions" />
        <NButton size="small" class="order-btn" :title="order === 'asc' ? '升序' : '降序'" @click="toggleOrder">
          {{ order === 'asc' ? '↑ 升序' : '↓ 降序' }}
        </NButton>
        <span class="toolbar-hint">{{ loading ? '加载中…' : total + ' 条' }}</span>
        <NButton size="small" quaternary title="恢复本页默认筛选与排序" @click="resetCurrentState">重置</NButton>
      </div>

      <ErrorState v-if="error" :message="error" @retry="() => load(false)" />

      <template v-else>
        <div v-if="isMobile" class="card mobile-list">
          <EmptyState v-if="!loading && rows.length === 0" title="没有匹配的档案" description="调整筛选条件后重试。" />
          <RouterLink
            v-for="row in rows"
            :key="row.id"
            :to="'/e/' + row.label + '/' + row.id"
            class="mobile-card"
          >
            <div class="mobile-head">
              <EntityIcon :label="label" :size="16" />
              <span class="mobile-name">{{ row.name }}</span>
              <StatusBadge :status="row.status" size="sm" />
            </div>
            <p v-if="row.sub" class="mobile-sub">{{ row.sub }}</p>
            <p class="mobile-key">{{ row.key || row.id }}</p>
          </RouterLink>
        </div>

        <div v-else class="card table-card">
          <NDataTable
            :columns="columns"
            :data="rows"
            :loading="loading"
            :row-key="(row: GNode) => row.id"
            :bordered="false"
            :single-line="false"
            size="small"
            :row-props="(row: GNode) => ({ style: 'cursor: pointer;', onClick: () => openRow(row) })"
          />
          <EmptyState
            v-if="!loading && rows.length === 0"
            title="没有匹配的档案"
            description="调整筛选条件后重试。"
          />
        </div>

        <div class="pager">
          <span class="pager-total">共 {{ total }} 条</span>
          <NPagination
            :page="page"
            :page-size="pageSize"
            :item-count="total"
            :page-sizes="[20, 50, 100]"
            show-size-picker
            @update:page="onPageChange"
            @update:page-size="onPageSizeChange"
          />
        </div>
      </template>
    </template>

    <CreateEntityModal
      v-model:show="showCreate"
      :default-label="isValidLabel ? label : 'Server'"
      @created="() => load(false)"
    />
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  margin-bottom: 14px;
}

.search-input {
  flex: 1 1 240px;
  min-width: 180px;
}

.filter-select {
  flex: 0 0 150px;
  width: 150px;
}

.filter-badge {
  padding: 1px 8px;
  border: 1px solid var(--warning);
  border-radius: var(--r-pill);
  color: var(--warning);
  font-size: 11px;
  white-space: nowrap;
}

.order-btn {
  flex: 0 0 auto;
}

.toolbar-hint {
  margin-left: auto;
  color: var(--text-3);
  font-size: 11.5px;
}

.table-card {
  padding: 6px 10px 10px;
}

/* renderCell 通过 h() 动态渲染在 NDataTable 内，无 scoped data-v 属性，必须使用 :deep 才能生效 */
.table-card :deep(.name-cell) {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  min-width: 0;
  line-height: 1.4;
  vertical-align: middle;
}

.table-card :deep(.name-text) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.table-card :deep(.cell-text) {
  color: var(--text-2);
  font-size: 12.5px;
}

.table-card :deep(.muted) {
  color: var(--text-3);
}

.pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 14px;
}

.pager-total {
  color: var(--text-3);
  font-size: 12px;
}

.mobile-list {
  display: flex;
  flex-direction: column;
  padding: 8px;
  gap: 8px;
}

.mobile-card {
  display: block;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--text);
  text-decoration: none;
}

.mobile-card:hover {
  text-decoration: none;
  border-color: var(--border-strong);
}

.mobile-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.mobile-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
  font-weight: 600;
}

.mobile-sub {
  margin-top: 4px;
  color: var(--text-2);
  font-size: 12px;
}

.mobile-key {
  margin-top: 4px;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  overflow-wrap: anywhere;
}

.back-link {
  color: var(--accent-deep);
  font-size: 12.5px;
}

@media (max-width: 767.98px) {
  .filter-select {
    flex: 1 1 120px;
    width: auto;
  }

  .pager {
    flex-direction: column;
    align-items: stretch;
  }
}
</style>
