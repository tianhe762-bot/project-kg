<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { NButton, NInput, NSelect } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'

import type { Label } from '@/api/types'
import { useMobile } from '@/features/common/useMobile'
import type { ExpandDepth } from '@/features/graph/state'
import GraphSlot from '@/features/graph-view/GraphSlot.vue'
import { ALL_LABELS, LABEL_ZH } from '@/registry'
import { useScrollMemory } from '@/utils/navigation'

defineOptions({ name: 'GraphPage' })

/**
 * 全局图谱探索（docs/11 §4.2）：
 * - 完整模式 GraphCanvas（总览 / ?focus 聚焦）；
 * - URL 同步 ?focus&depth&labels&view（push 入历史栈支持逐级后退）；
 * - 节点预览卡与「打开档案」由 GraphCanvas full 模式内部提供（右键编辑跳 ?edit=1）。
 */
const route = useRoute()
const router = useRouter()
const isMobile = useMobile()
useScrollMemory()

function parseDepth(raw: unknown): 1 | 2 | 3 | 'all' {
  const text = String(raw ?? '1')
  if (text === 'all') return 'all'
  const value = Number(text)
  return value === 2 || value === 3 ? (value as 2 | 3) : 1
}

function parseLabels(raw: unknown): Label[] {
  const text = String(raw ?? '')
  if (!text) return []
  return text
    .split(',')
    .map((item) => item.trim())
    .filter((item): item is Label => (ALL_LABELS as string[]).includes(item))
}

function sameLabels(a: Label[], b: Label[]): boolean {
  if (a.length !== b.length) return false
  return a.every((item, index) => item === b[index])
}

const initialFocus = typeof route.query.focus === 'string' ? route.query.focus : ''
const focus = ref(initialFocus)
const focusInput = ref(initialFocus)
const depth = ref<1 | 2 | 3 | 'all'>(parseDepth(route.query.depth))
const selectedLabels = ref<Label[]>(parseLabels(route.query.labels))
const nodeCount = ref(0)

/** 正在从 route.query 同步到本地状态时抑制 syncUrl，避免前进/后退反向 push 死循环。 */
let syncingFromRoute = false

const view = computed(() => (focus.value ? 'focus' : 'overview'))

const depthOptions = [
  { label: '1 跳', value: '1' },
  { label: '2 跳', value: '2' },
  { label: '3 跳', value: '3' },
  { label: '全部（≤8 跳）', value: 'all' }
]

const labelOptions = ALL_LABELS.map((label) => ({ label: LABEL_ZH[label], value: label }))

const depthValue = computed({
  get: () => String(depth.value),
  set: (value: string) => {
    depth.value = parseDepth(value)
  }
})

const labelValues = computed({
  get: () => selectedLabels.value,
  set: (value: Label[]) => {
    selectedLabels.value = value
  }
})

const focusSummary = computed(() => {
  if (!focus.value) return '当前为天体总览（奇点 + 恒星 + 行星骨架）'
  return '聚焦：' + focus.value
})

function applyFocus(): void {
  const value = focusInput.value.trim()
  focus.value = value
}

function clearFocus(): void {
  focusInput.value = ''
  focus.value = ''
}

function onLoaded(count: number): void {
  nodeCount.value = count
}

function onCanvasFocusChange(payload: { focus: string; depth?: ExpandDepth }): void {
  focus.value = payload.focus
  focusInput.value = payload.focus
  if (payload.depth !== undefined) {
    depth.value = payload.depth
  }
}

function isRouteMatchingState(): boolean {
  const routeFocus = typeof route.query.focus === 'string' ? route.query.focus : ''
  const routeDepth = parseDepth(route.query.depth)
  const routeLabels = parseLabels(route.query.labels)
  return (
    routeFocus === focus.value &&
    routeDepth === depth.value &&
    sameLabels(routeLabels, selectedLabels.value)
  )
}

function syncUrl(): void {
  if (syncingFromRoute || route.name !== 'graph') return
  if (isRouteMatchingState()) return
  const query: Record<string, string> = {}
  if (focus.value) query.focus = focus.value
  if (depth.value !== 1) query.depth = String(depth.value)
  if (selectedLabels.value.length > 0) query.labels = selectedLabels.value.join(',')
  query.view = view.value
  void router.push({ query })
}

watch([focus, depth, selectedLabels], syncUrl)

watch(
  () => route.query,
  () => {
    if (route.name !== 'graph') return
    const nextFocus = typeof route.query.focus === 'string' ? route.query.focus : ''
    const nextDepth = parseDepth(route.query.depth)
    const nextLabels = parseLabels(route.query.labels)
    if (
      nextFocus === focus.value &&
      nextDepth === depth.value &&
      sameLabels(nextLabels, selectedLabels.value)
    ) {
      return
    }
    syncingFromRoute = true
    focus.value = nextFocus
    focusInput.value = nextFocus
    depth.value = nextDepth
    selectedLabels.value = nextLabels
    void nextTick(() => {
      syncingFromRoute = false
    })
  }
)
</script>

<template>
  <div class="graph-page">
    <div class="graph-toolbar">
      <div class="toolbar-group">
        <span class="toolbar-title">全局图谱</span>
        <span class="toolbar-sub">{{ focusSummary }}</span>
      </div>

      <div class="toolbar-group toolbar-focus">
        <NInput
          v-model:value="focusInput"
          size="small"
          placeholder="聚焦实体 id / key / 别名"
          clearable
          @keyup.enter="applyFocus"
        />
        <NButton size="small" @click="applyFocus">聚焦</NButton>
        <NButton v-if="focus" size="small" quaternary @click="clearFocus">回到总览</NButton>
      </div>

      <div class="toolbar-group toolbar-filters">
        <NSelect
          v-model:value="depthValue"
          size="small"
          class="depth-select"
          :options="depthOptions"
          aria-label="深度"
        />
        <NSelect
          v-model:value="labelValues"
          size="small"
          class="labels-select"
          multiple
          clearable
          :options="labelOptions"
          placeholder="类型过滤（默认全部）"
          :max-tag-count="isMobile ? 1 : 3"
        />
        <span class="node-count">{{ nodeCount }} 节点</span>
      </div>
    </div>

    <div class="graph-body">
      <GraphSlot
        mode="full"
        :focus="focus"
        :depth="depth"
        :labels="selectedLabels"
        height="100%"
        @loaded="onLoaded"
        @focus-change="onCanvasFocusChange"
      />
    </div>

    <p class="graph-foot">
      单击节点展开预览卡（打开档案 / 聚焦）；右键菜单可跳转编辑（?edit=1）。URL 已同步 focus / depth / labels / view。
    </p>
  </div>
</template>

<style scoped>
.graph-page {
  display: flex;
  flex-direction: column;
  height: calc(100dvh - var(--topbar-h));
  overflow: hidden;
  padding: 12px 16px 8px;
}

.graph-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 18px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: var(--r-card);
  background: var(--surface);
  margin-bottom: 10px;
}

.toolbar-group {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.toolbar-title {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
}

.toolbar-sub {
  color: var(--text-3);
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.toolbar-focus {
  flex: 1 1 280px;
}

.toolbar-focus :deep(.n-input) {
  max-width: 340px;
}

.toolbar-filters {
  flex: 0 0 auto;
}

.depth-select {
  width: 126px;
}

.labels-select {
  width: 220px;
}

.node-count {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  white-space: nowrap;
}

.graph-body {
  /* 高度链：graph-page(显式 height) → graph-body(flex 剩余高度) → GraphSlot 绝对定位撑满 → GraphCanvas height:100%
     min-height:0 防止 flex 子项按内容撑开（G6 stage 曾因此涨到 3800px 导致画布空白） */
  position: relative;
  flex: 1 1 0;
  min-height: 0;
  overflow: hidden;
}

.graph-body :deep(.graph-slot) {
  position: absolute;
  inset: 0;
  height: auto;
}

.graph-foot {
  padding: 6px 4px 0;
  color: var(--text-3);
  font-size: 10.5px;
  text-align: center;
}

@media (max-width: 767.98px) {
  .graph-page {
    height: auto;
    min-height: calc(100dvh - var(--topbar-h));
    padding: 10px 10px 6px;
  }

  .toolbar-focus {
    flex-basis: 100%;
  }

  .toolbar-focus :deep(.n-input) {
    max-width: none;
  }

  .labels-select {
    width: 160px;
  }

  .graph-body {
    flex: 0 0 62dvh;
    height: 62dvh;
    min-height: 0;
  }
}
</style>
