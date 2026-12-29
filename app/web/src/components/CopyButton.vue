<script setup lang="ts">
import { NButton } from 'naive-ui'

import { copyText } from '@/utils/clipboard'
import { toast } from '@/utils/toast'

/** 可复制文本按钮（key / id / 路径等）。 */
const props = withDefaults(
  defineProps<{
    value: string
    label?: string
    size?: 'tiny' | 'small' | 'medium'
    title?: string
    /** 复制成功是否 toast */
    silent?: boolean
  }>(),
  { label: '', size: 'tiny', title: '复制', silent: false }
)

async function onCopy(): Promise<void> {
  if (!props.value) return
  const ok = await copyText(props.value)
  if (props.silent) return
  if (ok) toast.success('已复制到剪贴板')
  else toast.error('复制失败，请手动选择文本')
}
</script>

<template>
  <NButton quaternary :size="size" :title="title" @click="onCopy">
    <span class="copy-btn">
      <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentcolor" stroke-width="1.3" aria-hidden="true">
        <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
        <path d="M10.5 3.5V3A1.5 1.5 0 0 0 9 1.5H3A1.5 1.5 0 0 0 1.5 3v6A1.5 1.5 0 0 0 3 10.5h.5" />
      </svg>
      <span v-if="label">{{ label }}</span>
    </span>
  </NButton>
</template>

<style scoped>
.copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
</style>
