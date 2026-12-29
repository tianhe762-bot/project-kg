<script setup lang="ts">
/** 品牌标记：纸面圆环 + 三节点（Server/Project/Issue）。 */
withDefaults(defineProps<{ size?: number }>(), { size: 40 })
</script>

<template>
  <svg class="brand-mark" :width="size" :height="size" viewBox="0 0 48 48" fill="none" aria-hidden="true">
    <circle class="bm-ring" cx="24" cy="24" r="21" stroke-dasharray="2.4 3.6" />
    <path class="bm-edge" d="M16 17 24 24l8-7.5M24 24v7.5" />
    <circle class="bm-node bm-node--server" cx="16" cy="17" r="2.1" />
    <circle class="bm-node bm-node--project" cx="32" cy="16.5" r="2.1" />
    <circle class="bm-node bm-node--issue" cx="24" cy="31.5" r="2.1" />
  </svg>
</template>

<style scoped>
.brand-mark {
  display: block;
  flex: 0 0 auto;
  color: var(--ink);
}

.bm-ring {
  stroke: currentcolor;
  stroke-width: 1.3;
  opacity: 0.38;
}

.bm-edge {
  stroke: currentcolor;
  stroke-width: 1.5;
  stroke-linecap: round;
  opacity: 0.7;
}

.bm-node {
  stroke: var(--card);
  stroke-width: 1;
}

.bm-node--server {
  fill: var(--c-server);
}

.bm-node--project {
  fill: var(--c-project);
}

.bm-node--issue {
  fill: var(--c-issue);
}
</style>
