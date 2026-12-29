<script setup lang="ts">
/** 空态：统一插画区 + 可选操作按钮。 */
withDefaults(
  defineProps<{
    title?: string
    description?: string
    actionText?: string
    compact?: boolean
  }>(),
  { title: '暂无内容', description: '', actionText: '', compact: false }
)

const emit = defineEmits<{ (event: 'action'): void }>()
</script>

<template>
  <div class="empty-state" :class="{ compact }">
    <div class="empty-mark" aria-hidden="true">
      <slot name="icon">
        <svg viewBox="0 0 48 48" width="44" height="44" fill="none">
          <circle cx="24" cy="24" r="19" stroke="currentcolor" stroke-width="1.2" stroke-dasharray="3 4" />
          <path d="M17 18 24 24l7-6M24 24v7" stroke="currentcolor" stroke-width="1.4" stroke-linecap="round" />
          <circle cx="17" cy="18" r="1.6" fill="currentcolor" />
          <circle cx="31" cy="18" r="1.6" fill="currentcolor" />
          <circle cx="24" cy="31" r="1.6" fill="currentcolor" />
        </svg>
      </slot>
    </div>
    <p class="empty-title">{{ title }}</p>
    <p v-if="description" class="empty-desc">{{ description }}</p>
    <slot />
    <button v-if="actionText" type="button" class="empty-action" @click="emit('action')">
      {{ actionText }}
    </button>
  </div>
</template>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 44px 24px;
  text-align: center;
  color: var(--text-3);
}

.empty-state.compact {
  padding: 22px 16px;
}

.empty-mark {
  color: var(--text-3);
  opacity: 0.75;
}

.empty-title {
  color: var(--text);
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
}

.empty-desc {
  max-width: 420px;
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.7;
}

.empty-action {
  margin-top: 8px;
  padding: 6px 16px;
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--text);
  font-size: 12.5px;
  cursor: pointer;
}

.empty-action:hover {
  background: var(--surface-2);
}
</style>
