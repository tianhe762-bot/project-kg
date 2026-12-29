<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from 'vue'
import { NButton, NInput, NSelect } from 'naive-ui'

import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import PageHeader from '@/components/PageHeader.vue'
import Pagination from '@/components/Pagination.vue'
import { errorMessage } from '@/api/client'
import { fetchDocumentList, restoreDocument } from '@/features/docs/api'
import type { DocumentListView } from '@/features/docs/api'
import { formatDateTime } from '@/utils/format'
import { useScrollMemory } from '@/utils/navigation'

defineOptions({ name: 'DocsPage' })

/** 文档中心（docs/11 §4.2）：按来源 / 归档状态筛选；file 只读、web 可编辑（在阅读器内）。 */
useScrollMemory()
const loading = ref(false)
const error = ref('')
const docs = ref<DocumentListView[]>([])
const total = ref(0)

type ManagedBy = 'all' | 'file' | 'web'
type ArchivedFilter = 'all' | 'active' | 'archived'

/** 文档筛选与实体列表一致：选项固定，选择结果持久化到 localStorage。 */
const FILTER_STORAGE_KEY = 'kg-web:docs-filter:v1'

function readFilter(): { managedBy: ManagedBy; archived: ArchivedFilter } {
  const fallback = { managedBy: 'all' as ManagedBy, archived: 'all' as ArchivedFilter }
  try {
    const raw = window.localStorage.getItem(FILTER_STORAGE_KEY)
    if (!raw) return fallback
    const parsed = JSON.parse(raw) as Record<string, unknown>
    const managedBy = ['all', 'file', 'web'].includes(String(parsed.managedBy))
      ? (parsed.managedBy as ManagedBy)
      : 'all'
    const archived = ['all', 'active', 'archived'].includes(String(parsed.archived))
      ? (parsed.archived as ArchivedFilter)
      : 'all'
    return { managedBy, archived }
  } catch {
    return fallback
  }
}

const savedFilter = readFilter()
const managedBy = ref<ManagedBy>(savedFilter.managedBy)
const archivedBy = ref<ArchivedFilter>(savedFilter.archived)
const keyword = ref('')
const debouncedKeyword = ref('')
const page = ref(1)
const pageSize = ref(30)

let timer: number | null = null

const managedOptions = [
  { label: '全部来源', value: 'all' },
  { label: 'file（文件同步）', value: 'file' },
  { label: 'web（网页管理）', value: 'web' }
]

const archivedOptions = [
  { label: '全部状态', value: 'all' },
  { label: '使用中（未归档）', value: 'active' },
  { label: '已归档', value: 'archived' }
]

function persistFilter(): void {
  try {
    window.localStorage.setItem(
      FILTER_STORAGE_KEY,
      JSON.stringify({ managedBy: managedBy.value, archived: archivedBy.value })
    )
  } catch {
    // 隐私模式或配额满：持久化失败不影响当前页面使用
  }
}

const managedValue = computed({
  get: () => managedBy.value,
  set: (value: ManagedBy) => {
    managedBy.value = value
    page.value = 1
    persistFilter()
  }
})

const archivedValue = computed({
  get: () => archivedBy.value,
  set: (value: ArchivedFilter) => {
    archivedBy.value = value
    page.value = 1
    persistFilter()
  }
})

const activeFilterText = computed(() => {
  const parts: string[] = []
  if (managedBy.value !== 'all') {
    parts.push(managedOptions.find((item) => item.value === managedBy.value)?.label || managedBy.value)
  }
  if (archivedBy.value !== 'all') {
    parts.push(archivedOptions.find((item) => item.value === archivedBy.value)?.label || archivedBy.value)
  }
  return parts.join(' · ')
})

function clearFilters(): void {
  managedBy.value = 'all'
  archivedBy.value = 'all'
  page.value = 1
  persistFilter()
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
    const data = await fetchDocumentList({
      managed_by: managedBy.value,
      archived: archivedBy.value,
      q: debouncedKeyword.value.trim() || undefined,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value
    })
    if (seq !== loadSeq) return
    docs.value = data.items
    total.value = data.total
    if (silent) error.value = ''
  } catch (err) {
    if (seq !== loadSeq) return
    if (!silent) {
      error.value = errorMessage(err)
      docs.value = []
      total.value = 0
    }
  } finally {
    if (!silent && seq === loadSeq) loading.value = false
  }
}

const queryKey = computed(() =>
  [managedBy.value, archivedBy.value, debouncedKeyword.value.trim(), page.value, pageSize.value].join('|')
)

async function onRestore(doc: DocumentListView): Promise<void> {
  try {
    await restoreDocument(doc.path)
    await load(false)
  } catch (err) {
    error.value = errorMessage(err)
  }
}

watch(
  queryKey,
  () => {
    void load(false)
  },
  { immediate: true }
)

onDeactivated(() => {
  wasDeactivated = true
  if (timer !== null) {
    window.clearTimeout(timer)
    timer = null
  }
})

onActivated(() => {
  if (!wasDeactivated) return
  wasDeactivated = false
  if (!loading.value) {
    void load(true)
  }
})

function onKeyword(value: string): void {
  keyword.value = value
  if (timer !== null) window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    debouncedKeyword.value = keyword.value
    page.value = 1
  }, 300)
}

function onPage(value: number): void {
  page.value = value
}

function onPageSize(value: number): void {
  pageSize.value = value
  page.value = 1
}

function docPath(doc: DocumentListView): string {
  return '/docs/' + doc.path
}

onBeforeUnmount(() => {
  if (timer !== null) window.clearTimeout(timer)
})
</script>

<template>
  <div class="page">
    <PageHeader title="文档中心" :subtitle="'共 ' + total + ' 篇 · 可按来源 / 归档状态筛选；file 文档只读，web 文档可在阅读器内编辑。'">
      <template #actions>
        <NButton size="small" :loading="loading" @click="() => load(false)">刷新</NButton>
      </template>
    </PageHeader>

    <div class="card toolbar">
      <NInput
        class="search-input"
        :value="keyword"
        placeholder="按标题 / 路径搜索文档"
        clearable
        @update:value="onKeyword"
      />
      <NSelect v-model:value="managedValue" class="filter-select" :options="managedOptions" />
      <NSelect v-model:value="archivedValue" class="filter-select" :options="archivedOptions" />
      <span v-if="activeFilterText" class="filter-badge">当前筛选：{{ activeFilterText }}</span>
      <NButton v-if="activeFilterText" size="tiny" quaternary @click="clearFilters">显示全部</NButton>
      <span class="toolbar-hint">{{ loading ? '加载中…' : total + ' 篇' }}</span>
      <NButton size="small" quaternary title="恢复默认筛选" @click="clearFilters">重置</NButton>
    </div>

    <ErrorState v-if="error" :message="error" @retry="() => load(false)" />

    <template v-else>
      <EmptyState
        v-if="!loading && docs.length === 0"
        title="没有匹配的文档"
        description="调整来源 / 归档状态筛选或关键词后重试。文档由 kgdoc_sync 与网页手记生成。"
      />

      <template v-else>
      <div class="card doc-table">
        <div class="doc-row doc-head">
          <span class="col-title">标题</span>
          <span class="col-path">路径</span>
          <span class="col-tags">来源 / 状态</span>
          <span class="col-count">节数</span>
          <span class="col-time">更新时间</span>
        </div>
        <RouterLink
          v-for="doc in docs"
          :key="doc.id"
          :to="docPath(doc)"
          class="doc-row doc-item"
        >
          <span class="col-title">{{ doc.title }}</span>
          <span class="col-path mono">{{ doc.path }}</span>
          <span class="col-tags">
            <span class="tag" :class="doc.managed_by === 'web' ? 'tag-web' : 'tag-file'">
              {{ doc.managed_by === 'web' ? 'web 可编辑' : 'file 只读' }}
            </span>
            <span v-if="doc.archived_at" class="tag tag-archived">
              已归档
            </span>
            <button
              v-if="doc.archived_at"
              type="button"
              class="restore-btn"
              @click.prevent.stop="onRestore(doc)"
            >
              恢复
            </button>
          </span>
          <span class="col-count mono">{{ doc.section_count ?? '—' }}</span>
          <span class="col-time">{{ formatDateTime(doc.updated_at) || '—' }}</span>
        </RouterLink>
      </div>

      <div class="pager">
        <Pagination
          v-model:page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[30, 50, 100]"
          @update:page="onPage"
          @update:page-size="onPageSize"
        />
      </div>
      </template>
    </template>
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
  flex: 0 0 160px;
  width: 160px;
}

.filter-badge {
  padding: 1px 8px;
  border: 1px solid var(--warning);
  border-radius: var(--r-pill);
  color: var(--warning);
  font-size: 11px;
  white-space: nowrap;
}

.toolbar-hint {
  margin-left: auto;
  color: var(--text-3);
  font-size: 11.5px;
}

.doc-table {
  overflow: hidden;
}

.doc-row {
  display: grid;
  grid-template-columns: minmax(180px, 1.4fr) minmax(200px, 1.6fr) 150px 60px 130px;
  gap: 10px;
  align-items: center;
  padding: 8px 14px;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 12.5px;
}

.doc-row:last-child {
  border-bottom: 0;
}

.doc-head {
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 11px;
  letter-spacing: 0.03em;
}

.doc-item {
  color: var(--text);
  text-decoration: none;
}

.doc-item:hover {
  background: var(--graph-hover-bg-soft);
  text-decoration: none;
}

.doc-item .col-title {
  overflow: hidden;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mono {
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.col-path {
  overflow: hidden;
  color: var(--text-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.col-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.tag {
  padding: 0 7px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  color: var(--text-3);
  font-size: 9.5px;
  white-space: nowrap;
}

.tag-web {
  border-color: var(--success);
  color: var(--success);
}

.tag-archived {
  border-style: dashed;
}

.restore-btn {
  padding: 0 7px;
  border: 1px solid var(--accent);
  border-radius: var(--r-pill);
  background: transparent;
  color: var(--accent);
  font-size: 9.5px;
  cursor: pointer;
}

.restore-btn:hover {
  background: var(--graph-hover-bg-soft);
}

.col-count {
  color: var(--text-2);
  text-align: right;
}

.col-time {
  color: var(--text-3);
  font-size: 10.5px;
  text-align: right;
}

.pager {
  display: flex;
  justify-content: flex-end;
}

@media (max-width: 900px) {
  .doc-row {
    grid-template-columns: minmax(0, 1fr) 60px 120px;
  }

  .col-path,
  .col-tags {
    display: none;
  }
}

@media (max-width: 767.98px) {
  .filter-select {
    flex: 1 1 120px;
    width: auto;
  }
}
</style>
