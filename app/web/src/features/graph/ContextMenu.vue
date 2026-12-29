<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

export interface MenuItem {
  key: string
  label: string
  hint?: string
  danger?: boolean
  disabled?: boolean
}

const props = defineProps<{
  show: boolean
  x: number
  y: number
  items: MenuItem[]
}>()

const emit = defineEmits<{
  (event: 'select', key: string): void
  (event: 'close'): void
}>()

const menuRef = ref<HTMLElement | null>(null)
const position = ref({ x: 0, y: 0 })

function close(): void {
  emit('close')
}

function onDocumentPointerDown(event: MouseEvent): void {
  if (menuRef.value && !menuRef.value.contains(event.target as Node)) close()
}

function onDocumentKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') close()
}

function bind(): void {
  document.addEventListener('mousedown', onDocumentPointerDown, true)
  document.addEventListener('keydown', onDocumentKeydown)
}

function unbind(): void {
  document.removeEventListener('mousedown', onDocumentPointerDown, true)
  document.removeEventListener('keydown', onDocumentKeydown)
}

watch(
  () => props.show,
  async (show) => {
    if (!show) {
      unbind()
      return
    }
    await nextTick()
    const rect = menuRef.value ? menuRef.value.getBoundingClientRect() : null
    const width = rect ? rect.width : 188
    const height = rect ? rect.height : 150
    position.value = {
      x: Math.min(props.x, Math.max(8, window.innerWidth - width - 10)),
      y: Math.min(props.y, Math.max(8, window.innerHeight - height - 10))
    }
    bind()
  }
)

onBeforeUnmount(unbind)

function selectItem(item: MenuItem): void {
  if (item.disabled) return
  emit('select', item.key)
  close()
}
</script>

<template>
  <Teleport to="body">
    <div v-if="show" class="ctx-overlay" @mousedown.self="close" @contextmenu.prevent>
      <div
        ref="menuRef"
        class="ctx-menu"
        :style="{ left: position.x + 'px', top: position.y + 'px' }"
        role="menu"
      >
        <button
          v-for="item in items"
          :key="item.key"
          type="button"
          class="ctx-item"
          :class="{ 'ctx-item--danger': item.danger, 'ctx-item--disabled': item.disabled }"
          role="menuitem"
          :disabled="item.disabled"
          @click="selectItem(item)"
        >
          <span>{{ item.label }}</span>
          <span v-if="item.hint" class="ctx-hint">{{ item.hint }}</span>
        </button>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.ctx-overlay {
  position: fixed;
  inset: 0;
  z-index: 150;
}

.ctx-menu {
  position: fixed;
  display: flex;
  flex-direction: column;
  min-width: 178px;
  padding: 5px;
  border: 1px solid var(--border-strong);
  border-radius: 9px;
  background: var(--card);
  box-shadow: var(--shadow-hard);
}

.ctx-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  height: 30px;
  padding: 0 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

.ctx-item:hover:not(:disabled) {
  background: color-mix(in srgb, var(--text) 8%, transparent);
}

.ctx-item--danger {
  color: var(--danger);
}

.ctx-item--disabled {
  opacity: 0.4;
  cursor: default;
}

.ctx-hint {
  font-family: var(--font-mono);
  font-size: 9px;
  color: var(--ink-3);
}
</style>
