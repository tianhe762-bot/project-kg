<script setup lang="ts">
import { computed } from 'vue'
import { NCollapse, NCollapseItem } from 'naive-ui'

import type { Label } from '@/api/types'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import type { EntityNodeView } from '@/features/entities/api'
import { fieldsOf } from '@/features/entities/meta'
import { formatDateTime } from '@/utils/format'

/** 档案页「元数据」：默认折叠 meta / system 字段 + 标识与时间戳。 */
const props = defineProps<{
  label: Label
  node: EntityNodeView
}>()

const metaFields = computed(() => fieldsOf(props.label, 'meta'))
const systemFields = computed(() => fieldsOf(props.label, 'system'))

const TIME_LABELS: Record<string, string> = {
  created_at: '创建时间',
  updated_at: '更新时间',
  created_by: '创建者',
  updated_by: '更新者'
}

function text(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (Array.isArray(value)) return value.join('、')
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

const rows = computed(() => {
  const result: Array<{ key: string; label: string; value: string; mono?: boolean }> = [
    { key: 'id', label: 'id（永久）', value: props.node.id, mono: true },
    { key: 'key', label: 'key（冻结）', value: props.node.key || '', mono: true },
    { key: 'label', label: '类型标签', value: props.label, mono: true }
  ]
  for (const field of [...systemFields.value, ...metaFields.value]) {
    const value = text(props.node.props[field.name])
    if (!value) continue
    result.push({ key: field.name, label: field.label, value, mono: field.fmt === 'mono' })
  }
  for (const key of ['created_at', 'updated_at', 'created_by', 'updated_by']) {
    const value = text(props.node.props[key])
    if (!value) continue
    result.push({
      key,
      label: TIME_LABELS[key] || key,
      value: key.endsWith('_at') ? formatDateTime(value) || value : value,
      mono: !key.endsWith('_at')
    })
  }
  return result
})
</script>

<template>
  <section class="card panel">
    <NCollapse :default-expanded-names="[]" arrow-placement="right">
      <NCollapseItem title="元数据 / 系统字段" name="metadata">
        <div class="meta-grid">
          <div v-for="row in rows" :key="row.key" class="meta-item">
            <span class="meta-label">{{ row.label }}</span>
            <span class="meta-value" :class="{ mono: row.mono }">{{ row.value || '—' }}</span>
          </div>
        </div>
        <p class="meta-hint">
          <EntityIcon :label="label" :size="12" />
          归档语义：status='archived' 为业务归档（仍可检索）；回收站删除才打 :Archived 标签。
        </p>
      </NCollapseItem>
    </NCollapse>
  </section>
</template>

<style scoped>
.panel {
  padding: 6px 18px;
  margin-bottom: 14px;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 22px;
  padding: 6px 0 8px;
}

.meta-item {
  display: flex;
  gap: 8px;
  font-size: 12px;
  line-height: 1.7;
}

.meta-label {
  flex: 0 0 92px;
  color: var(--text-3);
}

.meta-value {
  color: var(--text-2);
  overflow-wrap: anywhere;
}

.mono {
  font-family: var(--font-mono);
  font-size: 11px;
}

.meta-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 0 4px;
  border-top: 1px dashed var(--border-soft);
  color: var(--text-3);
  font-size: 11px;
}

@media (max-width: 767.98px) {
  .meta-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
