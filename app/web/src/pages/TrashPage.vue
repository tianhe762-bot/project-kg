<script setup lang="ts">
import { computed, onActivated, onDeactivated, onMounted, ref } from 'vue'
import { NButton, NSelect } from 'naive-ui'

import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import PageHeader from '@/components/PageHeader.vue'
import Pagination from '@/components/Pagination.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import type { Label } from '@/api/types'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { listArchived, purgeTrash, restoreEntity } from '@/features/entities/api'
import type { ArchivedItem, PurgeTrashPayload } from '@/features/entities/api'
import { LABEL_ZH } from '@/registry'
import { formatDateTime } from '@/utils/format'
import { useScrollMemory } from '@/utils/navigation'
import { toast } from '@/utils/toast'

defineOptions({ name: 'TrashPage' })

useScrollMemory()

/**
 * 回收站（v2.1）：:Archived 软删除节点列表。
 * 支持：恢复、单条永久删除、按类型清空、清空整个回收站（永久删除均二次确认）。
 * 注意：历史遗留类型（如已下线的 Solution）仍可能在回收站，类型列显示「解决方案(已合并)」。
 */
type TrashLabel = Label | 'Solution' | ''
type PurgeMode = 'one' | 'label' | 'all'

const loading = ref(false)
const error = ref('')
const items = ref<ArchivedItem[]>([])
const total = ref(0)
/** 回收站全量计数（不随类型筛选变化，「清空回收站」确认文案用） */
const totalAll = ref(0)
const label = ref<TrashLabel>('')
const page = ref(1)
const pageSize = ref(20)

/* ---------------- 恢复 ---------------- */

const restoring = ref(false)
const restoreTarget = ref<ArchivedItem | null>(null)
const showRestore = ref(false)

/* ---------------- 永久删除 ---------------- */

const purging = ref(false)
const showPurge = ref(false)
const purgeMode = ref<PurgeMode>('one')
const purgeTarget = ref<ArchivedItem | null>(null)

const labelOptions: Array<{ label: string; value: TrashLabel }> = [
  { label: '全部类型', value: '' },
  { label: '解决方案(已合并)', value: 'Solution' },
  { label: '故障处理', value: 'Issue' },
  { label: '服务', value: 'Service' },
  { label: '服务器', value: 'Server' },
  { label: '项目', value: 'Project' }
]

const labelValue = computed({
  get: () => label.value,
  set: (value: TrashLabel) => {
    label.value = value
    page.value = 1
    void load()
  }
})

function labelText(value: TrashLabel): string {
  return labelOptions.find((item) => item.value === value)?.label || String(value)
}

let loadSeq = 0
let wasDeactivated = false

async function load(silent = false): Promise<void> {
  const seq = ++loadSeq
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  try {
    const data = await listArchived({
      label: label.value || undefined,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value
    })
    if (seq !== loadSeq) return
    items.value = data.items
    total.value = data.total
    if (label.value) {
      // 类型筛选时额外取全量计数，供「清空回收站」显示真实 N
      const all = await listArchived({ limit: 1, offset: 0 })
      if (seq !== loadSeq) return
      totalAll.value = all.total
    } else {
      totalAll.value = data.total
    }
    if (silent) error.value = ''
  } catch (err) {
    if (seq !== loadSeq) return
    if (!silent) {
      error.value = errorMessage(err)
      items.value = []
      total.value = 0
    }
  } finally {
    if (!silent && seq === loadSeq) loading.value = false
  }
}

function onPage(value: number): void {
  page.value = value
  void load()
}

function onPageSize(value: number): void {
  pageSize.value = value
  page.value = 1
  void load()
}

/** 类型列：历史 Solution 标注「已合并」，空 label 显示破折号。 */
function typeLabel(item: ArchivedItem): string {
  const raw = String(item.label || '')
  if (!raw) return '—'
  if (raw === 'Solution') return '解决方案(已合并)'
  return LABEL_ZH[raw as Label] || raw
}

/** 只有仍属现役 4 类的节点才有专属图标；历史遗留类型用中性圆点。 */
function iconLabel(item: ArchivedItem): Label | '' {
  const raw = String(item.label || '')
  return raw in LABEL_ZH ? (raw as Label) : ''
}

/* ---------------- 恢复流程 ---------------- */

function askRestore(item: ArchivedItem): void {
  restoreTarget.value = item
  showRestore.value = true
}

async function confirmRestore(): Promise<void> {
  if (!restoreTarget.value) return
  restoring.value = true
  try {
    await restoreEntity(restoreTarget.value.id)
    toast.success('已恢复：' + restoreTarget.value.name)
    showRestore.value = false
    restoreTarget.value = null
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    restoring.value = false
  }
}

/* ---------------- 永久删除流程 ---------------- */

function askPurgeItem(item: ArchivedItem): void {
  purgeMode.value = 'one'
  purgeTarget.value = item
  showPurge.value = true
}

function askPurgeByLabel(): void {
  if (!label.value) return
  purgeMode.value = 'label'
  purgeTarget.value = null
  showPurge.value = true
}

function askPurgeAll(): void {
  purgeMode.value = 'all'
  purgeTarget.value = null
  showPurge.value = true
}

const purgeTitle = computed(() => {
  if (purgeMode.value === 'one') return '永久删除节点'
  if (purgeMode.value === 'label') return '按类型清空回收站'
  return '清空回收站'
})

const purgeMessage = computed(() => {
  if (purgeMode.value === 'one') {
    return '将永久删除「' + (purgeTarget.value?.name || '') + '」及其关联关系，此操作不可恢复。'
  }
  if (purgeMode.value === 'label') {
    return (
      '将永久删除回收站中全部「' + labelText(label.value) + '」节点（' + total.value +
      ' 个）及其关联关系，此操作不可恢复。'
    )
  }
  return '将永久删除回收站中的全部节点（' + totalAll.value + ' 个）及其关联关系，此操作不可恢复。'
})

async function confirmPurge(): Promise<void> {
  const payload: PurgeTrashPayload = { confirm: true }
  if (purgeMode.value === 'one') {
    if (!purgeTarget.value) return
    payload.ids = [purgeTarget.value.id]
  } else if (purgeMode.value === 'label') {
    if (!label.value) return
    payload.label = label.value
  }
  purging.value = true
  try {
    const result = await purgeTrash(payload)
    toast.success('已永久删除 ' + result.deleted + ' 个节点')
    showPurge.value = false
    purgeTarget.value = null
    await load()
    // 当前页被删空时回落到最后一个有效页
    if (items.value.length === 0 && page.value > 1) {
      page.value = Math.max(1, Math.ceil(total.value / pageSize.value))
      await load()
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    purging.value = false
  }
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
  if (!loading.value) {
    void load(true)
  }
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="回收站"
      :subtitle="'共 ' + total + ' 个软删除节点（:Archived）。业务归档 status=archived 不在此列表。'"
    />

    <div class="card trash-toolbar">
      <NSelect v-model:value="labelValue" size="small" class="type-filter" :options="labelOptions" />
      <span class="toolbar-hint">永久删除不可恢复，请谨慎操作。</span>
      <NButton
        size="small"
        type="error"
        ghost
        :disabled="!label || total === 0"
        @click="askPurgeByLabel"
      >
        按类型清空
      </NButton>
      <NButton size="small" type="error" ghost :disabled="totalAll === 0" @click="askPurgeAll">
        清空回收站
      </NButton>
      <NButton size="small" :loading="loading" @click="() => load(false)">刷新</NButton>
    </div>

    <ErrorState v-if="error" :message="error" @retry="() => load(false)" />

    <template v-else>
      <EmptyState
        v-if="!loading && items.length === 0"
        title="回收站为空"
        description="实体归档（软删除）后会出现在这里，可恢复回活跃图谱。"
      />

      <div v-else class="card trash-list">
        <div class="trash-row trash-head">
          <span class="col-name">名称</span>
          <span class="col-type">类型</span>
          <span class="col-status">状态</span>
          <span class="col-summary">摘要</span>
          <span class="col-reason">归档原因</span>
          <span class="col-time">删除时间</span>
          <span class="col-by">操作者</span>
          <span class="col-action">操作</span>
        </div>
        <div v-for="item in items" :key="item.id" class="trash-row">
          <span class="col-name">
            <EntityIcon v-if="iconLabel(item)" :label="iconLabel(item) as Label" :size="13" />
            <span v-else class="legacy-dot" aria-hidden="true" />
            <span class="name-text">{{ item.name }}</span>
          </span>
          <span class="col-type">{{ typeLabel(item) }}</span>
          <span class="col-status">
            <StatusBadge v-if="item.status" :status="item.status" size="sm" />
            <span v-else class="muted">—</span>
          </span>
          <span class="col-summary">{{ item.summary || '—' }}</span>
          <span class="col-reason" :title="item.reason || ''">{{ item.reason || '—' }}</span>
          <span class="col-time">{{ formatDateTime(item.deleted_at) || '—' }}</span>
          <span class="col-by">{{ item.deleted_by || '—' }}</span>
          <span class="col-action">
            <NButton size="tiny" @click="askRestore(item)">恢复</NButton>
            <NButton size="tiny" type="error" ghost @click="askPurgeItem(item)">永久删除</NButton>
          </span>
        </div>
      </div>

      <div class="pager">
        <span class="pager-total">共 {{ total }} 条</span>
        <Pagination
          v-model:page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          @update:page="onPage"
          @update:page-size="onPageSize"
        />
      </div>
    </template>

    <ConfirmDialog
      v-model:show="showRestore"
      title="恢复实体"
      :message="'确定恢复「' + (restoreTarget?.name || '') + '」？若 key 已被活跃节点占用或别名冲突，恢复会被拒绝并提示原因。'"
      confirm-text="恢复"
      :loading="restoring"
      @confirm="confirmRestore"
      @cancel="showRestore = false"
    />

    <ConfirmDialog
      v-model:show="showPurge"
      :title="purgeTitle"
      :message="purgeMessage"
      confirm-text="永久删除"
      danger
      :loading="purging"
      @confirm="confirmPurge"
      @cancel="showPurge = false"
    />
  </div>
</template>

<style scoped>
.trash-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  margin-bottom: 14px;
}

.type-filter {
  width: 170px;
}

.toolbar-hint {
  flex: 1;
  min-width: 120px;
  color: var(--text-3);
  font-size: 11.5px;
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

.trash-list {
  overflow: hidden;
}

.trash-row {
  display: grid;
  grid-template-columns:
    minmax(150px, 1.2fr) 100px 105px minmax(100px, 1fr) minmax(100px, 1fr)
    130px 90px 150px;
  gap: 10px;
  align-items: center;
  padding: 9px 14px;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 12.5px;
}

.trash-row:last-child {
  border-bottom: 0;
}

.trash-head {
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 11px;
}

.col-name {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.name-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}

.legacy-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--text-3);
  opacity: 0.5;
}

.col-type {
  color: var(--text-2);
}

.col-summary {
  overflow: hidden;
  color: var(--text-3);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.col-reason {
  overflow: hidden;
  color: var(--text-3);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.col-status {
  display: flex;
  align-items: center;
}

.muted {
  color: var(--text-3);
}

.col-time,
.col-by {
  color: var(--text-3);
  font-size: 10.5px;
}

.col-action {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}

@media (max-width: 900px) {
  .trash-row {
    grid-template-columns: minmax(0, 1fr) 90px 100px 120px 150px;
  }

  .col-summary,
  .col-by,
  .col-reason {
    display: none;
  }
}

@media (max-width: 767.98px) {
  .trash-row {
    grid-template-columns: minmax(0, 1fr) 85px 100px;
  }

  .col-time,
  .col-status {
    display: none;
  }

  .type-filter {
    width: 100%;
  }

  .pager {
    flex-direction: column;
    align-items: stretch;
  }
}
</style>
