<script setup lang="ts">
import { ref } from 'vue'
import { NSpin } from 'naive-ui'

import EmptyState from '@/components/EmptyState.vue'
import type { EvidenceItem } from '@/features/entities/api'

/** 档案页「证据」：只展示 :Evidence 自己的 content（A 方案）。 */
defineProps<{
  items: EvidenceItem[]
  loading: boolean
  total?: number
  limit?: number
  hasMore?: boolean
}>()

const expanded = ref<Record<string, boolean>>({})

function itemKey(item: EvidenceItem, index: number): string {
  return item.id || 'evidence-' + index
}

function isExpanded(item: EvidenceItem, index: number): boolean {
  return expanded.value[itemKey(item, index)] === true
}

function toggle(item: EvidenceItem, index: number): void {
  const key = itemKey(item, index)
  expanded.value = { ...expanded.value, [key]: !expanded.value[key] }
}

function contentText(item: EvidenceItem): string {
  return item.content || ''
}

function hasLongContent(item: EvidenceItem): boolean {
  return contentText(item).length > 280
}

function visibleText(item: EvidenceItem, index: number): string {
  const text = contentText(item)
  if (isExpanded(item, index) || text.length <= 280) return text
  return text.slice(0, 280) + '…'
}
</script>

<template>
  <section class="card panel">
    <div class="panel-head">
      <h2 class="panel-title">证据</h2>
      <span class="panel-note">
        {{ total ?? items.length }} 条证据
        <template v-if="typeof total === 'number' && total !== items.length">
          · 当前显示 {{ items.length }} 条
        </template>
      </span>
    </div>
    <p v-if="hasMore" class="panel-hint">
      接口最多返回 {{ limit ?? items.length }} 条，当前显示 {{ items.length }} 条，共 {{ total ?? items.length }} 条。
    </p>

    <NSpin :show="loading">
      <EmptyState
        v-if="!loading && items.length === 0"
        compact
        title="暂无证据"
        description="实体尚未挂接证据。"
      />

      <div class="evidence-list">
        <article v-for="(item, index) in items" :key="itemKey(item, index)" class="evidence-item">
          <div v-if="contentText(item)" class="evidence-body">
            <div v-if="!isExpanded(item, index)" class="evidence-excerpt">{{ visibleText(item, index) }}</div>
            <div v-else class="evidence-content">{{ contentText(item) }}</div>
            <button
              v-if="hasLongContent(item)"
              type="button"
              class="evidence-toggle"
              :aria-expanded="isExpanded(item, index)"
              @click="toggle(item, index)"
            >
              {{ isExpanded(item, index) ? '收起' : '展开' }}
            </button>
          </div>
        </article>
      </div>
    </NSpin>
  </section>
</template>

<style scoped>
.panel {
  padding: 16px 18px;
  margin-bottom: 14px;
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

.panel-note {
  color: var(--text-3);
  font-size: 11.5px;
}

.panel-hint {
  margin: 0 0 8px;
  color: var(--text-3);
  font-size: 11.5px;
}

.evidence-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.evidence-item {
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-left: 3px solid var(--accent);
  border-radius: var(--r-sm);
  background: var(--surface-2);
}

.evidence-excerpt {
  margin: 0;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.8;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.evidence-content {
  margin: 0;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.8;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.evidence-toggle {
  margin-top: 4px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--accent-deep);
  font-size: 11px;
  cursor: pointer;
}
</style>
