<script setup lang="ts">
import { computed } from 'vue'

import type { Label } from '@/api/types'
import { statusLabel } from '@/registry'
import { statusTone } from '@/utils/format'
import type { StatusTone } from '@/utils/format'

/** 状态徽标：统一色语义（active/warning/danger/muted），不硬编码色值。 */
const props = withDefaults(
  defineProps<{
    status?: string
    label?: Label | string
    size?: 'sm' | 'md'
    /** 自定义文案（缺省用注册表中文状态名） */
    text?: string
  }>(),
  { status: '', label: '', size: 'md', text: '' }
)

const tone = computed<StatusTone>(() => statusTone(props.status))
const content = computed(() => props.text || statusLabel(props.status))
</script>

<template>
  <span class="status-badge" :class="['tone-' + tone, 'size-' + size]">
    <i class="dot" aria-hidden="true" />
    <span>{{ content }}</span>
    <span v-if="label" class="label">{{ label }}</span>
  </span>
</template>

<style scoped>
.status-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface-2);
  color: var(--text-2);
  white-space: nowrap;
}

.size-sm {
  padding: 0 8px;
  font-size: 11px;
  line-height: 20px;
}

.size-md {
  padding: 1px 10px;
  font-size: 12px;
  line-height: 22px;
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-3);
}

.tone-active {
  border-color: color-mix(in srgb, var(--success) 40%, transparent);
  background: var(--success-soft);
  color: var(--success);
}

.tone-active .dot {
  background: var(--success);
}

.tone-warning {
  border-color: color-mix(in srgb, var(--warning) 45%, transparent);
  background: var(--warning-soft);
  color: var(--warning);
}

.tone-warning .dot {
  background: var(--warning);
}

.tone-danger {
  border-color: color-mix(in srgb, var(--danger) 45%, transparent);
  background: var(--danger-soft);
  color: var(--danger);
}

.tone-danger .dot {
  background: var(--danger);
}

.tone-muted {
  color: var(--text-3);
}

.label {
  color: var(--text-3);
  font-size: 10.5px;
  font-family: var(--font-mono);
}
</style>
