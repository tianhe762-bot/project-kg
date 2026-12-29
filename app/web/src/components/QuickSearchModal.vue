<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { NInput, NModal } from 'naive-ui'
import type { InputInst } from 'naive-ui'
import { useRouter } from 'vue-router'

import { http } from '@/api/client'
import type { Label, SearchNodeResult, SearchResponse } from '@/api/types'
import StatusBadge from '@/components/StatusBadge.vue'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { NAV_ITEMS } from '@/layouts/nav'
import { LABEL_ZH } from '@/registry'

/**
 * 全局快捷搜索与跳转面板（Ctrl/Cmd + K）：
 * - 空输入时展示常用页面导航；
 * - 输入关键词时实时检索 /v2/search，支持上下键选择、回车直达。
 */
const props = defineProps<{ show: boolean }>()
const emit = defineEmits<{ (event: 'update:show', value: boolean): void }>()

const router = useRouter()
const inputRef = ref<InputInst | null>(null)
const keyword = ref('')
const loading = ref(false)
const results = ref<SearchNodeResult[]>([])
const activeIndex = ref(0)
let searchTimer: number | null = null
let seq = 0

interface CommandItem {
  key: string
  kind: 'nav' | 'entity'
  title: string
  sub?: string
  to: string
  label?: Label
  status?: string
}

const navCommands = computed<CommandItem[]>(() =>
  NAV_ITEMS.map((item) => ({
    key: 'nav:' + item.key,
    kind: 'nav',
    title: item.label,
    sub: item.to,
    to: item.to,
    label: item.entityType
  }))
)

const displayItems = computed<CommandItem[]>(() => {
  const q = keyword.value.trim()
  if (!q) return navCommands.value
  const entityItems: CommandItem[] = results.value.map((node) => ({
    key: 'ent:' + node.id,
    kind: 'entity',
    title: node.name || node.key || node.id,
    sub: LABEL_ZH[node.label] + (node.sub ? ' · ' + node.sub : ''),
    to: '/e/' + node.label + '/' + encodeURIComponent(node.id),
    label: node.label,
    status: node.status
  }))
  return [
    ...entityItems,
    {
      key: 'full-search',
      kind: 'nav',
      title: '在全库搜索中查看「' + q + '」',
      sub: '/search?q=' + q,
      to: '/search?q=' + encodeURIComponent(q)
    }
  ]
})

watch(
  () => props.show,
  async (visible) => {
    if (!visible) return
    keyword.value = ''
    results.value = []
    activeIndex.value = 0
    await nextTick()
    inputRef.value?.focus()
  }
)

watch(displayItems, (list) => {
  if (activeIndex.value >= list.length) activeIndex.value = 0
})

function onInput(value: string): void {
  keyword.value = value
  activeIndex.value = 0
  if (searchTimer !== null) window.clearTimeout(searchTimer)
  const trimmed = value.trim()
  if (!trimmed) {
    results.value = []
    loading.value = false
    return
  }
  loading.value = true
  searchTimer = window.setTimeout(() => {
    void runSearch(trimmed)
  }, 200)
}

async function runSearch(text: string): Promise<void> {
  const cur = ++seq
  try {
    const data = await http.get<SearchResponse>('/v2/search', {
      query: { q: text, limit: 10 },
      silentToast: true
    })
    if (cur !== seq) return
    results.value = data?.nodes || []
  } catch {
    if (cur === seq) results.value = []
  } finally {
    if (cur === seq) loading.value = false
  }
}

function selectItem(item: CommandItem | undefined): void {
  if (!item) return
  emit('update:show', false)
  void router.push(item.to)
}

function onKeydown(event: KeyboardEvent): void {
  const list = displayItems.value
  if (list.length === 0) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % list.length
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + list.length) % list.length
  } else if (event.key === 'Enter') {
    event.preventDefault()
    selectItem(list[activeIndex.value])
  }
}

onBeforeUnmount(() => {
  if (searchTimer !== null) window.clearTimeout(searchTimer)
})
</script>

<template>
  <NModal
    :show="show"
    :style="{ width: '540px', maxWidth: '94vw', marginTop: '10vh' }"
    @update:show="(v: boolean) => emit('update:show', v)"
  >
    <div class="cmd-panel" @keydown="onKeydown">
      <div class="cmd-head">
        <NInput
          ref="inputRef"
          :value="keyword"
          size="medium"
          clearable
          placeholder="搜索实体名称 / 别名 / ID，或快速跳转页面…"
          @update:value="onInput"
        />
      </div>

      <div class="cmd-body">
        <div v-if="loading" class="cmd-status">检索中…</div>
        <div v-else-if="keyword.trim() && results.length === 0" class="cmd-status">
          未直接匹配到实体，按回车进入全库搜索
        </div>

        <button
          v-for="(item, idx) in displayItems"
          :key="item.key"
          type="button"
          class="cmd-item"
          :class="{ 'is-active': idx === activeIndex }"
          @mouseenter="activeIndex = idx"
          @click="selectItem(item)"
        >
          <EntityIcon v-if="item.label" :label="item.label" :size="15" />
          <span v-else class="cmd-dot" aria-hidden="true" />
          <span class="cmd-title">{{ item.title }}</span>
          <StatusBadge v-if="item.status" :status="item.status" size="sm" />
          <span v-if="item.sub" class="cmd-sub">{{ item.sub }}</span>
        </button>
      </div>

      <div class="cmd-foot">
        <span>↑↓ 选择</span>
        <span>Enter 打开</span>
        <span>Esc 关闭</span>
      </div>
    </div>
  </NModal>
</template>

<style scoped>
.cmd-panel {
  overflow: hidden;
  border: 1px solid var(--border-strong);
  border-radius: var(--r-md);
  background: var(--surface);
  box-shadow: var(--shadow-paper);
}

.cmd-head {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
}

.cmd-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 52vh;
  padding: 8px;
  overflow-y: auto;
}

.cmd-status {
  padding: 8px 10px;
  color: var(--text-3);
  font-size: 12px;
}

.cmd-item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--text);
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}

.cmd-item.is-active {
  border-color: var(--border);
  background: var(--surface-2);
}

.cmd-dot {
  flex: 0 0 auto;
  width: 7px;
  height: 7px;
  margin: 0 4px;
  border-radius: 50%;
  background: var(--accent);
}

.cmd-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}

.cmd-sub {
  max-width: 180px;
  overflow: hidden;
  color: var(--text-3);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cmd-foot {
  display: flex;
  gap: 14px;
  padding: 8px 14px;
  border-top: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 11px;
}
</style>
