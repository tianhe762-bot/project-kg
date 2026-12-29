<script setup lang="ts">
/** 错误态：可重试。 */
withDefaults(
  defineProps<{
    title?: string
    message?: string
    retryable?: boolean
    retryText?: string
    compact?: boolean
  }>(),
  { title: '加载失败', message: '', retryable: true, retryText: '重试', compact: false }
)

const emit = defineEmits<{ (event: 'retry'): void }>()
</script>

<template>
  <div class="error-state" :class="{ compact }" role="alert">
    <div class="error-mark" aria-hidden="true">!</div>
    <p class="error-title">{{ title }}</p>
    <p v-if="message" class="error-message">{{ message }}</p>
    <slot />
    <button v-if="retryable" type="button" class="error-retry" @click="emit('retry')">
      {{ retryText }}
    </button>
  </div>
</template>

<style scoped>
.error-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 40px 24px;
  text-align: center;
}

.error-state.compact {
  padding: 20px 12px;
}

.error-mark {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border: 1px dashed var(--danger);
  border-radius: 50%;
  color: var(--danger);
  font-family: var(--font-serif);
  font-size: 19px;
  font-weight: 700;
}

.error-title {
  color: var(--text);
  font-size: 14px;
  font-weight: 600;
}

.error-message {
  max-width: 520px;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.error-retry {
  margin-top: 8px;
  padding: 6px 16px;
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--text);
  font-size: 12.5px;
  cursor: pointer;
}

.error-retry:hover {
  background: var(--surface-2);
}
</style>
