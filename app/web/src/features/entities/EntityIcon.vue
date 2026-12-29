<script setup lang="ts">
import { computed } from 'vue'

import type { Label } from '@/api/types'

import { TYPE_ICONS } from './meta'

/** 实体类型图标：颜色走 --type-* token，不硬编码色值。 */
const props = withDefaults(defineProps<{ label: Label; size?: number }>(), { size: 16 })

const path = computed(() => TYPE_ICONS[props.label] || '')
</script>

<template>
  <span class="entity-icon" :data-type="label" :style="{ width: size + 'px', height: size + 'px' }" aria-hidden="true">
    <svg viewBox="0 0 16 16" :width="size" :height="size" fill="none" stroke="currentcolor" stroke-width="1.3">
      <path :d="path" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  </span>
</template>

<style scoped>
.entity-icon {
  display: inline-grid;
  flex: 0 0 auto;
  place-items: center;
  color: var(--text-3);
}

.entity-icon[data-type='Core'] {
  color: var(--type-core);
}

.entity-icon[data-type='Server'] {
  color: var(--type-server);
}

.entity-icon[data-type='Service'] {
  color: var(--type-service);
}

.entity-icon[data-type='Project'] {
  color: var(--type-project);
}

.entity-icon[data-type='Issue'] {
  color: var(--type-issue);
}
</style>
