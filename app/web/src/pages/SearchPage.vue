<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { NButton, NCheckbox, NInput, NSpin } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'

import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import PageHeader from '@/components/PageHeader.vue'
import Pagination from '@/components/Pagination.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import { searchApi } from '@/api/search'
import type { FacetItem, Label, SearchResponse, SearchSectionResult } from '@/api/types'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { ALL_LABELS, LABEL_ZH, STATUS_LABELS } from '@/registry'
import { useScrollMemory } from '@/utils/navigation'

defineOptions({ name: 'SearchPage' })

/**
 * 全库搜索（2026-12-11 分面筛选重做）。
 *
 * 交互约定：
 * - 搜索框 300ms 防抖自动搜，回车立即搜；关键词与所有筛选同时生效；
 * - 每个筛选维度点 chip 即生效（不用点「搜索」），count=0 置灰；
 * - 「全部」= 清空该维度；同维度多选为 OR，跨维度为 AND（后端已实现）；
 * - 每个维度 count 由后端「排除该维度自身筛选」后统计，因此选了一项仍能看到其它项可选；
 * - 实体 / 原文两个面板各自独立分页（entity_offset / section_offset）。
 */
const route = useRoute()
const router = useRouter()
useScrollMemory()

const PAGE_SIZE = 20

type Dimension = 'type' | 'status' | 'host' | 'project'

const DIMENSIONS: Array<{ key: Dimension; title: string }> = [
  { key: 'type', title: '类型' },
  { key: 'status', title: '状态' },
  { key: 'host', title: '主机' },
  { key: 'project', title: '项目' }
]

const keyword = ref('')
const submittedKeyword = ref('')

const selectedTypes = ref<Label[]>([])
const selectedStatuses = ref<string[]>([])
const selectedHosts = ref<string[]>([])
const selectedProjects = ref<string[]>([])
const includeArchived = ref(false)

const entityPage = ref(1)
const sectionPage = ref(1)

const loading = ref(false)
const error = ref('')
const result = ref<SearchResponse>({ nodes: [], sections: [], totals: {} })

const facets = computed(() => result.value.facets || {})
const nodes = computed(() => result.value.nodes || [])
const sections = computed(() => result.value.sections || [])
const nodesTotal = computed(() => result.value.totals?.nodes ?? nodes.value.length)
const sectionsTotal = computed(() => result.value.totals?.sections ?? sections.value.length)

/** 当前维度的选中值。 */
function selectedValues(dim: Dimension): string[] {
  if (dim === 'type') return selectedTypes.value
  if (dim === 'status') return selectedStatuses.value
  if (dim === 'host') return selectedHosts.value
  return selectedProjects.value
}

function setDimension(dim: Dimension, values: string[]): void {
  if (dim === 'type') {
    selectedTypes.value = values.filter((value): value is Label =>
      (ALL_LABELS as string[]).includes(value)
    )
  }
  else if (dim === 'status') selectedStatuses.value = values
  else if (dim === 'host') selectedHosts.value = values
  else selectedProjects.value = values
}

function hasDimension(dim: Dimension): boolean {
  return selectedValues(dim).length > 0
}

function isDimValueSelected(dim: Dimension, value: string): boolean {
  return selectedValues(dim).includes(value)
}

function toggleValue(dim: Dimension, value: string): void {
  const current = selectedValues(dim)
  const next = current.includes(value) ? current.filter((item) => item !== value) : [...current, value]
  setDimension(dim, next)
}

function removeValue(dim: Dimension, value: string): void {
  setDimension(dim, selectedValues(dim).filter((item) => item !== value))
}

const hasAnyFilter = computed(() => DIMENSIONS.some((dim) => hasDimension(dim.key)))
const hasSearched = computed(() => submittedKeyword.value !== '' || hasAnyFilter.value)
const isEmptyResult = computed(
  () => hasSearched.value && nodes.value.length === 0 && sections.value.length === 0
)

/* ---------------- 分面展示 ---------------- */

function facetItems(dim: Dimension): FacetItem[] {
  return facets.value[dim] || []
}

function facetLabel(dim: Dimension, item: FacetItem): string {
  if (dim === 'type') return LABEL_ZH[item.value as Label] || item.label || item.value
  if (dim === 'status') return STATUS_LABELS[item.value] || item.label || item.value
  return item.label || item.value
}

function facetItem(dim: Dimension, value: string): FacetItem | undefined {
  return facetItems(dim).find((item) => item.value === value)
}

/** 该维度是否有可展示的选项：没选项也没选中时整行隐藏，避免空行占地方。 */
function hasFacetOptions(dim: Dimension): boolean {
  return facetItems(dim).length > 0 || hasDimension(dim)
}

/** 已选 chip 的展示文案：类型/状态用注册表中文名，主机/项目用后端给的显示名。 */
function chipText(dim: Dimension, value: string): string {
  const item = facetItem(dim, value)
  if (item) return facetLabel(dim, item)
  if (dim === 'type') return LABEL_ZH[value as Label] || value
  if (dim === 'status') return STATUS_LABELS[value] || value
  return value
}

interface SelectedChip {
  dim: Dimension
  value: string
  title: string
  text: string
}

const selectedChips = computed<SelectedChip[]>(() => {
  const out: SelectedChip[] = []
  for (const dim of DIMENSIONS) {
    for (const value of selectedValues(dim.key)) {
      out.push({ dim: dim.key, value, title: dim.title, text: chipText(dim.key, value) })
    }
  }
  return out
})

/* ---------------- 请求 ---------------- */

let keywordTimer: number | null = null
/** 从 URL 恢复关键词时抑制一次 watch，避免挂载或后退时多发一次请求。 */
let suppressKeywordWatch = false
let searchSeq = 0
let wasDeactivated = false

/** 把仍在防抖中的关键词立即提交（点筛选 / 翻页前调用，避免关键词丢失）。 */
function flushKeyword(): void {
  if (keywordTimer !== null) {
    window.clearTimeout(keywordTimer)
    keywordTimer = null
  }
  submittedKeyword.value = keyword.value.trim()
}

function resetPages(): void {
  entityPage.value = 1
  sectionPage.value = 1
}

async function fetchResults(
  options: { syncMode?: 'push' | 'replace' | 'none'; silent?: boolean } = {}
): Promise<void> {
  const syncMode = options.syncMode ?? 'push'
  const silent = options.silent ?? false
  const seq = ++searchSeq
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  if (syncMode !== 'none') {
    syncUrl(syncMode)
  }
  try {
    const data = await searchApi.search({
      q: submittedKeyword.value,
      limit: PAGE_SIZE,
      entity_offset: (entityPage.value - 1) * PAGE_SIZE,
      section_offset: (sectionPage.value - 1) * PAGE_SIZE,
      types: selectedTypes.value.length > 0 ? selectedTypes.value : undefined,
      statuses: selectedStatuses.value.length > 0 ? selectedStatuses.value : undefined,
      hosts: selectedHosts.value.length > 0 ? selectedHosts.value : undefined,
      projects: selectedProjects.value.length > 0 ? selectedProjects.value : undefined,
      include_archived: includeArchived.value
    })
    if (seq !== searchSeq) return
    result.value = data
  } catch (err) {
    if (seq !== searchSeq) return
    // 保留 facets，避免一次失败把筛选面板清空；静默保鲜失败时不打断现有结果
    if (!silent) error.value = errorMessage(err)
  } finally {
    if (!silent && seq === searchSeq) loading.value = false
  }
}

function submitSearch(): void {
  flushKeyword()
  resetPages()
  void fetchResults()
}

watch(keyword, () => {
  if (suppressKeywordWatch) {
    suppressKeywordWatch = false
    return
  }
  if (keywordTimer !== null) window.clearTimeout(keywordTimer)
  keywordTimer = window.setTimeout(() => {
    keywordTimer = null
    submittedKeyword.value = keyword.value.trim()
    resetPages()
    void fetchResults()
  }, 300)
})

function onFacetClick(dim: Dimension, item: FacetItem): void {
  if (item.count === 0 && !isDimValueSelected(dim, item.value)) return
  flushKeyword()
  toggleValue(dim, item.value)
  resetPages()
  void fetchResults()
}

function onClearDimension(dim: Dimension): void {
  if (!hasDimension(dim)) return
  flushKeyword()
  setDimension(dim, [])
  resetPages()
  void fetchResults()
}

function removeChip(chip: SelectedChip): void {
  flushKeyword()
  removeValue(chip.dim, chip.value)
  resetPages()
  void fetchResults()
}

function onClearFilters(): void {
  selectedTypes.value = []
  selectedStatuses.value = []
  selectedHosts.value = []
  selectedProjects.value = []
  resetPages()
  void fetchResults()
}

function onEntityPage(value: number): void {
  entityPage.value = value
  void fetchResults()
}

function onSectionPage(value: number): void {
  sectionPage.value = value
  void fetchResults()
}

function sectionLink(item: SearchSectionResult): {
  path: string
  hash: string
  query?: { archived: string }
} {
  return {
    path: '/docs/' + item.path,
    hash: '#sec-' + item.id,
    query: item.archived_at ? { archived: '1' } : undefined
  }
}

/* ---------------- URL 同步 / 恢复 ---------------- */

const SEARCH_QUERY_KEYS = ['q', 'types', 'statuses', 'hosts', 'projects', 'archived', 'epage', 'spage'] as const

function buildQuery(): Record<string, string> {
  const query: Record<string, string> = {}
  if (submittedKeyword.value) query.q = submittedKeyword.value
  if (selectedTypes.value.length > 0) query.types = selectedTypes.value.join(',')
  if (selectedStatuses.value.length > 0) query.statuses = selectedStatuses.value.join(',')
  if (selectedHosts.value.length > 0) query.hosts = selectedHosts.value.join(',')
  if (selectedProjects.value.length > 0) query.projects = selectedProjects.value.join(',')
  if (includeArchived.value) query.archived = '1'
  if (entityPage.value > 1) query.epage = String(entityPage.value)
  if (sectionPage.value > 1) query.spage = String(sectionPage.value)
  return query
}

function isRouteMatchingQuery(target: Record<string, string>): boolean {
  for (const key of SEARCH_QUERY_KEYS) {
    const raw = route.query[key]
    const current = typeof raw === 'string' ? raw : ''
    const expected = target[key] || ''
    if (current !== expected) return false
  }
  return true
}

function syncUrl(mode: 'push' | 'replace' = 'push'): void {
  if (route.name !== 'search') return
  const query = buildQuery()
  if (isRouteMatchingQuery(query)) return
  if (mode === 'replace') {
    void router.replace({ query })
    return
  }
  void router.push({ query })
}

function readCsv(name: string): string[] {
  const raw = route.query[name]
  if (typeof raw !== 'string' || !raw) return []
  return raw
    .split(',')
    .map((part) => part.trim())
    .filter(Boolean)
}

function readPage(name: string): number {
  const raw = Number(route.query[name])
  return Number.isFinite(raw) && raw > 0 ? Math.floor(raw) : 1
}

function restoreFromQuery(): void {
  if (keywordTimer !== null) {
    window.clearTimeout(keywordTimer)
    keywordTimer = null
  }
  const q = typeof route.query.q === 'string' ? route.query.q : ''
  if (keyword.value !== q) {
    suppressKeywordWatch = true
    keyword.value = q
  }
  submittedKeyword.value = q
  // 只保留合法枚举值，避免旧书签里的脏参数触发后端 400
  selectedTypes.value = readCsv('types').filter((item): item is Label =>
    (ALL_LABELS as string[]).includes(item)
  )
  selectedStatuses.value = readCsv('statuses').filter((item) => item in STATUS_LABELS)
  selectedHosts.value = readCsv('hosts')
  selectedProjects.value = readCsv('projects')
  includeArchived.value = route.query.archived === '1'
  entityPage.value = readPage('epage')
  sectionPage.value = readPage('spage')
}

watch(
  () => route.query,
  () => {
    if (route.name !== 'search') return
    if (isRouteMatchingQuery(buildQuery())) return
    restoreFromQuery()
    void fetchResults({ syncMode: 'none' })
  }
)

onMounted(() => {
  restoreFromQuery()
  // 空查询也请求一次：拿回 facets 菜单（nodes=[]）；初始化若需规范化只 replace 不增历史条
  void fetchResults({ syncMode: 'replace' })
})

onDeactivated(() => {
  wasDeactivated = true
  if (keywordTimer !== null) {
    window.clearTimeout(keywordTimer)
    keywordTimer = null
  }
})

onActivated(() => {
  if (!wasDeactivated) return
  wasDeactivated = false
  // 若返回时 URL 与状态不同，交给 route.query watch 恢复；一致时静默保鲜数据
  if (route.name === 'search' && isRouteMatchingQuery(buildQuery())) {
    void fetchResults({ syncMode: 'none', silent: true })
  }
})

onBeforeUnmount(() => {
  if (keywordTimer !== null) window.clearTimeout(keywordTimer)
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="全库搜索"
      subtitle="关键词 + 分面筛选（类型 / 状态 / 主机 / 项目）；实体与原文各自独立翻页"
    />

    <div class="card search-bar">
      <NInput
        v-model:value="keyword"
        class="search-input"
        size="large"
        placeholder="搜索名称 / 别名 / 摘要 / 原文…（输入即搜，回车立即）"
        clearable
        @keyup.enter="submitSearch"
      />
      <NCheckbox v-model:checked="includeArchived" @update:checked="() => { resetPages(); void fetchResults() }">
        原文包含已归档节
      </NCheckbox>
    </div>

    <NSpin :show="loading">
      <div class="card facet-panel">
        <div v-for="dim in DIMENSIONS" v-show="hasFacetOptions(dim.key)" :key="dim.key" class="facet-row">
          <span class="facet-dim">{{ dim.title }}</span>
          <div class="facet-chips">
            <button
              type="button"
              class="facet-chip"
              :class="{ 'is-selected': !hasDimension(dim.key) }"
              @click="onClearDimension(dim.key)"
            >
              全部
            </button>
            <button
              v-for="item in facetItems(dim.key)"
              :key="item.value"
              type="button"
              class="facet-chip"
              :class="{
                'is-selected': isDimValueSelected(dim.key, item.value),
                'is-disabled': item.count === 0 && !isDimValueSelected(dim.key, item.value)
              }"
              :disabled="item.count === 0 && !isDimValueSelected(dim.key, item.value)"
              @click="onFacetClick(dim.key, item)"
            >
              {{ facetLabel(dim.key, item) }}<span class="facet-count">{{ item.count }}</span>
            </button>
          </div>
        </div>

        <div v-if="selectedChips.length > 0" class="selected-row">
          <span class="selected-label">已选</span>
          <button
            v-for="chip in selectedChips"
            :key="chip.dim + ':' + chip.value"
            type="button"
            class="selected-chip"
            @click="removeChip(chip)"
          >
            {{ chip.title }}={{ chip.text }}<span class="chip-x">×</span>
          </button>
          <NButton size="tiny" quaternary @click="onClearFilters">清空</NButton>
        </div>
      </div>

      <ErrorState v-if="error" :message="error" @retry="() => fetchResults({ syncMode: 'none' })" />

      <template v-else>
        <EmptyState
          v-if="!hasSearched"
          title="输入关键词，或点选上方筛选条件开始"
          description="筛选条件之间为「且」，同一维度多选为「或」；点 chip 即生效。"
        />
        <EmptyState
          v-else-if="isEmptyResult"
          title="没有匹配结果"
          description="试试放宽筛选条件，或换个关键词。"
          action-text="清空全部筛选"
          @action="onClearFilters"
        />

        <div v-else class="result-grid">
          <section class="card result-panel">
            <div class="panel-head">
              <h2 class="panel-title">实体</h2>
              <span class="panel-count">{{ nodesTotal }}</span>
            </div>
            <EmptyState v-if="nodes.length === 0" compact title="没有命中的实体" />
            <RouterLink
              v-for="item in nodes"
              :key="item.id"
              :to="'/e/' + item.label + '/' + item.id"
              class="entity-row"
            >
              <EntityIcon :label="item.label" :size="14" />
              <span class="entity-name">{{ item.name }}</span>
              <span class="entity-type">{{ LABEL_ZH[item.label] || item.label }}</span>
              <StatusBadge v-if="item.status" :status="item.status" size="sm" />
            </RouterLink>
            <Pagination
              :page="entityPage"
              :total="nodesTotal"
              :page-size="PAGE_SIZE"
              :show-size-picker="false"
              :disabled="loading"
              @update:page="onEntityPage"
            />
          </section>

          <section class="card result-panel">
            <div class="panel-head">
              <h2 class="panel-title">原文</h2>
              <span class="panel-count">{{ sectionsTotal }}</span>
            </div>
            <EmptyState
              v-if="sections.length === 0"
              compact
              :title="submittedKeyword ? '没有命中的原文段落' : '输入关键词后检索原文'"
            />
            <RouterLink
              v-for="item in sections"
              :key="item.id"
              :to="sectionLink(item)"
              class="section-row"
            >
              <div class="section-head-row">
                <span class="section-heading">{{ item.heading || item.path }}</span>
                <span v-if="item.archived_at" class="tag tag-archived">已归档</span>
              </div>
              <p class="section-path mono">{{ item.path }}</p>
              <p class="section-snippet">{{ item.snippet }}</p>
            </RouterLink>
            <Pagination
              :page="sectionPage"
              :total="sectionsTotal"
              :page-size="PAGE_SIZE"
              :show-size-picker="false"
              :disabled="loading"
              @update:page="onSectionPage"
            />
          </section>
        </div>
      </template>
    </NSpin>
  </div>
</template>

<style scoped>
.search-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  margin-bottom: 14px;
}

.search-input {
  flex: 1 1 320px;
  min-width: 220px;
}

.facet-panel {
  padding: 12px 14px;
  margin-bottom: 14px;
}

.facet-row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 6px 0;
  border-bottom: 1px dashed var(--border-soft);
}

.facet-row:last-of-type {
  border-bottom: 0;
}

.facet-dim {
  flex: 0 0 42px;
  padding-top: 4px;
  color: var(--text-3);
  font-size: 12px;
}

.facet-chips {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.facet-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
  cursor: pointer;
}

.facet-chip:hover:not(:disabled) {
  border-color: var(--border-strong);
  color: var(--text);
}

.facet-chip.is-selected {
  border-color: var(--accent-deep);
  background: var(--accent-soft);
  color: var(--accent-deep);
}

.facet-chip.is-disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.facet-count {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.facet-chip.is-selected .facet-count {
  color: var(--accent-deep);
}

.selected-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--border);
}

.selected-label {
  color: var(--text-3);
  font-size: 12px;
}

.selected-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border: 1px solid color-mix(in srgb, var(--accent-deep) 45%, transparent);
  border-radius: var(--r-pill);
  background: var(--accent-soft);
  color: var(--accent-deep);
  font-size: 11.5px;
  cursor: pointer;
}

.chip-x {
  font-size: 13px;
  line-height: 1;
  opacity: 0.7;
}

.result-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
  gap: 14px;
  align-items: start;
}

.result-panel {
  padding: 14px 16px;
}

.panel-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.panel-title {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
}

.panel-count {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 11px;
}

.entity-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 7px 2px;
  border-bottom: 1px dashed var(--border-soft);
  color: var(--text);
  font-size: 12.5px;
  text-decoration: none;
}

.entity-row:hover {
  text-decoration: none;
}

.entity-row:hover .entity-name {
  color: var(--accent-deep);
}

.entity-name {
  flex: 1 1 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.entity-type {
  color: var(--text-3);
  font-size: 10.5px;
}

.tag-archived {
  padding: 0 7px;
  border: 1px dashed var(--border);
  border-radius: var(--r-pill);
  color: var(--text-3);
  font-size: 10px;
  white-space: nowrap;
}

.section-row {
  display: block;
  padding: 9px 2px;
  border-bottom: 1px dashed var(--border-soft);
  color: var(--text);
  text-decoration: none;
}

.section-row:hover .section-heading {
  color: var(--accent-deep);
}

.section-head-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.section-heading {
  flex: 1;
  font-size: 13px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.section-path {
  margin-top: 2px;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10px;
  overflow-wrap: anywhere;
}

.section-snippet {
  margin-top: 4px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

@media (max-width: 900px) {
  .result-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 767.98px) {
  .facet-dim {
    flex-basis: 34px;
  }
}
</style>
