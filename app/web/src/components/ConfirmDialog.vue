<script setup lang="ts">
import { NButton, NModal } from 'naive-ui'

/** 确认弹窗（Naive NModal）：frontend-pages / GraphCanvas 复用。 */
const props = withDefaults(
  defineProps<{
    show: boolean
    title?: string
    message?: string
    confirmText?: string
    cancelText?: string
    danger?: boolean
    loading?: boolean
    width?: number | string
  }>(),
  {
    title: '确认操作',
    message: '',
    confirmText: '确认',
    cancelText: '取消',
    danger: false,
    loading: false,
    width: 420
  }
)

const emit = defineEmits<{
  (event: 'update:show', value: boolean): void
  (event: 'confirm'): void
  (event: 'cancel'): void
}>()

function close(): void {
  if (props.loading) return
  emit('cancel')
  emit('update:show', false)
}

function onUpdateShow(value: boolean): void {
  if (!value) close()
}
</script>

<template>
  <NModal
    :show="props.show"
    preset="card"
    :title="props.title"
    :style="{ width: typeof props.width === 'number' ? props.width + 'px' : props.width }"
    :mask-closable="!props.loading"
    @update:show="onUpdateShow"
  >
    <p v-if="props.message" class="confirm-message">{{ props.message }}</p>
    <slot />
    <template #footer>
      <div class="confirm-actions">
        <NButton :disabled="props.loading" @click="close">{{ props.cancelText }}</NButton>
        <NButton
          :type="props.danger ? 'error' : 'primary'"
          :loading="props.loading"
          @click="emit('confirm')"
        >
          {{ props.confirmText }}
        </NButton>
      </div>
    </template>
  </NModal>
</template>

<style scoped>
.confirm-message {
  color: var(--text-2);
  font-size: 13px;
  line-height: 1.75;
  overflow-wrap: anywhere;
}

.confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>
