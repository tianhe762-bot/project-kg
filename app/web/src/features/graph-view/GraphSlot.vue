<script setup lang="ts">
import GraphCanvas from '@/features/graph/GraphCanvas.vue'
import type { ExpandDepth } from '@/features/graph/state'
import type { Label } from '@/api/types'

/**
 * 图谱插槽（局部图 / 全局图共用）：薄封装 frontend-core 的 GraphCanvas，
 * 页面只关心 mode/focus/depth/labels 等业务参数（docs/11 §4.3）。
 */
withDefaults(
  defineProps<{
    mode?: 'full' | 'embedded'
    focus?: string
    depth?: 1 | 2 | 3 | 'all'
    labels?: Label[]
    wheelZoom?: boolean
    height?: string
  }>(),
  { mode: 'full', focus: '', depth: 1, labels: () => [], wheelZoom: undefined, height: '360px' }
)

const emit = defineEmits<{
  (event: 'node-open', id: string): void
  (event: 'loaded', count: number): void
  (event: 'focus-change', payload: { focus: string; depth?: ExpandDepth }): void
}>()
</script>

<template>
  <div class="graph-slot" :class="'mode-' + mode">
    <GraphCanvas
      :mode="mode"
      :focus="focus || undefined"
      :depth="depth"
      :labels="labels"
      :wheel-zoom="wheelZoom"
      :height="height"
      @node-open="(id: string) => emit('node-open', id)"
      @loaded="(count: number) => emit('loaded', count)"
      @focus-change="(payload) => emit('focus-change', payload)"
    />
  </div>
</template>

<style scoped>
.graph-slot {
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}

.graph-slot.mode-full {
  /* full 模式由父级（GraphPage .graph-body）提供确定高度；自身撑满，
     避免 GraphCanvas height:100% 解析为 auto 后画布无限增高 */
  height: 100%;
}

.graph-slot.mode-embedded {
  border: 1px solid var(--border);
  border-radius: var(--r-card);
  background: var(--surface);
}
</style>
