<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NButton, NInput, NModal, NSelect, useDialog } from 'naive-ui'

import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import type { Label } from '@/api/types'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { createRelation, deleteRelation, findRelationTargets } from '@/features/entities/api'
import type { EntityRelationGroup } from '@/features/entities/api'
import { RELATION_RULES } from '@/registry'
import { toast } from '@/utils/toast'

/**
 * 档案页「关系分组」：按后端注册表正/反向中文名分组展示，
 * 默认展开 10 条、可展开全部；支持新建/删除关系并展示冲突原因。
 */
const props = defineProps<{
  entityRef: string
  entityLabel: Label
  groups: EntityRelationGroup[]
  editable: boolean
}>()

const emit = defineEmits<{ (event: 'changed'): void }>()

const dialog = useDialog()

const expanded = ref<Record<string, boolean>>({})
const actionError = ref('')

const DEFAULT_VISIBLE = 10

function groupKey(group: EntityRelationGroup): string {
  return group.type + ':' + group.direction
}

function visibleItems(group: EntityRelationGroup): typeof group.items {
  return expanded.value[groupKey(group)] ? group.items : group.items.slice(0, DEFAULT_VISIBLE)
}

function hasMore(group: EntityRelationGroup): boolean {
  return group.items.length > DEFAULT_VISIBLE
}

function toggleGroup(group: EntityRelationGroup): void {
  const key = groupKey(group)
  expanded.value = { ...expanded.value, [key]: !expanded.value[key] }
}

/* ---------------- 新建关系 ---------------- */

const showCreate = ref(false)
const relationType = ref('')
const targetLabel = ref<Label>('Server')
const keyword = ref('')
const candidates = ref<Array<{ id: string; label: Label; name: string; key?: string }>>([])
const searching = ref(false)
const submitting = ref(false)
const createError = ref('')

let searchTimer: number | null = null

const allowedRules = computed(() =>
  RELATION_RULES.filter((rule) => rule.from.includes(props.entityLabel))
)

const typeOptions = computed(() =>
  allowedRules.value.map((rule) => ({
    label: rule.label + '（' + rule.to.join(' / ') + '）',
    value: rule.type
  }))
)

const targetOptions = computed(() => {
  const rule = RELATION_RULES.find((item) => item.type === relationType.value)
  if (!rule) return []
  return rule.to.map((label) => ({ label, value: label }))
})

function resetCreate(): void {
  relationType.value = allowedRules.value[0]?.type || ''
  targetLabel.value = (allowedRules.value[0]?.to[0] as Label) || 'Server'
  keyword.value = ''
  candidates.value = []
  createError.value = ''
}

function openCreate(): void {
  resetCreate()
  showCreate.value = true
}

watch(relationType, () => {
  const rule = RELATION_RULES.find((item) => item.type === relationType.value)
  if (rule && rule.to.length > 0) targetLabel.value = rule.to[0] as Label
  candidates.value = []
  keyword.value = ''
})

function onKeywordInput(value: string): void {
  keyword.value = value
  if (searchTimer !== null) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    void searchTargets()
  }, 300)
}

async function searchTargets(): Promise<void> {
  const text = keyword.value.trim()
  if (!text) {
    candidates.value = []
    return
  }
  searching.value = true
  createError.value = ''
  try {
    const result = await findRelationTargets(targetLabel.value, text)
    candidates.value = result.map((item) => ({
      id: item.id,
      label: item.label,
      name: item.name,
      key: item.key
    }))
  } catch (err) {
    createError.value = errorMessage(err)
  } finally {
    searching.value = false
  }
}

async function submitCreate(): Promise<void> {
  const target = candidates.value[0]
  if (!relationType.value) {
    createError.value = '请选择关系类型。'
    return
  }
  if (!target) {
    createError.value = '请先搜索并选择目标实体。'
    return
  }
  submitting.value = true
  createError.value = ''
  try {
    await createRelation({
      type: relationType.value,
      from_ref: props.entityRef,
      to_ref: target.id,
      evidence: { source_type: 'manual' }
    })
    toast.success('关系已创建')
    showCreate.value = false
    emit('changed')
  } catch (err) {
    createError.value = errorMessage(err)
  } finally {
    submitting.value = false
  }
}

/* ---------------- 删除关系 ---------------- */

function confirmDelete(group: EntityRelationGroup, targetId: string, targetName: string): void {
  dialog.warning({
    title: '删除关系',
    content: '确定删除「' + group.label_zh + '」→「' + targetName + '」这条关系？该操作会写入审计。',
    positiveText: '删除',
    negativeText: '取消',
    onPositiveClick: () => {
      void removeRelation(group, targetId)
    }
  })
}

async function removeRelation(group: EntityRelationGroup, targetId: string): Promise<void> {
  actionError.value = ''
  const fromRef = group.direction === 'out' ? props.entityRef : targetId
  const toRef = group.direction === 'out' ? targetId : props.entityRef
  try {
    await deleteRelation(group.type, fromRef, toRef)
    toast.success('关系已删除')
    emit('changed')
  } catch (err) {
    actionError.value = errorMessage(err)
  }
}

onBeforeUnmount(() => {
  if (searchTimer !== null) window.clearTimeout(searchTimer)
})

defineExpose({ openCreate })
</script>

<template>
  <section class="card panel">
    <div class="panel-head">
      <h2 class="panel-title">关系</h2>
      <div class="panel-actions">
        <span class="panel-note">{{ groups.length }} 组</span>
        <NButton v-if="editable" size="tiny" @click="openCreate">建关系</NButton>
      </div>
    </div>

    <p v-if="actionError" class="action-error">{{ actionError }}</p>

    <div
      v-for="group in groups"
      :key="groupKey(group)"
      class="relation-group"
    >
      <button type="button" class="group-head" @click="toggleGroup(group)">
        <span class="group-arrow" :class="{ open: expanded[groupKey(group)] }" aria-hidden="true">▸</span>
        <span class="group-label">{{ group.label_zh }}</span>
        <span class="group-type mono">{{ group.type }}</span>
        <span class="group-count">{{ group.items.length }}</span>
      </button>

      <ul class="relation-items">
        <li v-for="item in visibleItems(group)" :key="item.id" class="relation-item">
          <EntityIcon v-if="item.label" :label="item.label" :size="13" />
          <RouterLink
            v-if="item.label"
            :to="'/e/' + item.label + '/' + item.id"
            class="item-name"
          >
            {{ item.name }}
          </RouterLink>
          <span v-else class="item-name">{{ item.name }}</span>
          <StatusBadge v-if="item.status" :status="item.status" size="sm" />
          <span v-if="item.evidence?.quote" class="item-quote" :title="item.evidence.quote">
            “{{ item.evidence.quote }}”
          </span>
          <span v-if="item.evidence?.verified" class="item-verified">已验证</span>
          <button
            v-if="editable"
            type="button"
            class="item-delete"
            title="删除关系"
            @click="confirmDelete(group, item.id, item.name)"
          >
            删除
          </button>
        </li>
      </ul>

      <button
        v-if="hasMore(group)"
        type="button"
        class="group-toggle"
        @click="toggleGroup(group)"
      >
        {{ expanded[groupKey(group)] ? '收起' : '展开全部 ' + group.items.length + ' 条' }}
      </button>
    </div>

    <p v-if="groups.length === 0" class="empty-relations">
      暂无关系。{{ editable ? '点击「建关系」为档案补充上下文。' : '（移动端仅查看）' }}
    </p>

    <NModal
      v-model:show="showCreate"
      preset="card"
      title="建立关系"
      :style="{ width: 'min(520px, 92vw)' }"
      :mask-closable="!submitting"
    >
      <div class="create-form">
        <label class="create-label">关系类型</label>
        <NSelect v-model:value="relationType" :options="typeOptions" placeholder="选择关系类型" />

        <label class="create-label">目标类型</label>
        <NSelect v-model:value="targetLabel" :options="targetOptions" :disabled="targetOptions.length <= 1" />

        <label class="create-label">目标实体</label>
        <NInput
          :value="keyword"
          placeholder="输入名称 / key 搜索目标实体"
          clearable
          @update:value="onKeywordInput"
        />
        <div v-if="searching" class="create-hint">搜索中…</div>
        <ul v-if="candidates.length > 0" class="candidate-list">
          <li v-for="item in candidates.slice(0, 8)" :key="item.id" class="candidate-item">
            <span class="candidate-name">{{ item.name }}</span>
            <span class="candidate-key">{{ item.key || item.id }}</span>
          </li>
        </ul>
        <p class="create-hint">
          当前选择：{{ candidates[0] ? candidates[0].name : '未选择（默认使用搜索结果第一条）' }}
        </p>

        <p v-if="createError" class="action-error">{{ createError }}</p>
      </div>

      <template #footer>
        <div class="create-actions">
          <NButton :disabled="submitting" @click="showCreate = false">取消</NButton>
          <NButton type="primary" :loading="submitting" @click="submitCreate">创建关系</NButton>
        </div>
      </template>
    </NModal>
  </section>
</template>

<style scoped>
.panel {
  padding: 16px 18px;
  margin-bottom: 14px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.panel-title {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
}

.panel-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.panel-note {
  color: var(--text-3);
  font-size: 11.5px;
}

.action-error {
  margin: 4px 0 8px;
  color: var(--danger);
  font-size: 12px;
  line-height: 1.6;
}

.relation-group {
  border-top: 1px dashed var(--border-soft);
  padding: 8px 0;
}

.group-head {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 4px 2px;
  border: 0;
  background: transparent;
  color: var(--text);
  cursor: pointer;
  text-align: left;
}

.group-arrow {
  color: var(--text-3);
  font-size: 11px;
  transition: transform var(--dur) var(--ease-out);
}

.group-arrow.open {
  transform: rotate(90deg);
}

.group-label {
  font-size: 13px;
  font-weight: 600;
}

.group-type {
  color: var(--text-3);
  font-size: 10px;
}

.group-count {
  margin-left: auto;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 11px;
}

.relation-items {
  margin: 2px 0 0;
  padding: 0 0 0 22px;
  list-style: none;
}

.relation-item {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 4px 2px;
  color: var(--text-2);
  font-size: 12.5px;
}

.item-name {
  color: var(--text);
  text-decoration: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-name:hover {
  color: var(--accent-deep);
  text-decoration: none;
}

.item-quote {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--text-3);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-verified {
  color: var(--success);
  font-size: 10.5px;
}

.item-delete {
  margin-left: auto;
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-size: 11px;
  cursor: pointer;
}

.item-delete:hover {
  color: var(--danger);
}

.group-toggle {
  margin: 2px 0 2px 22px;
  border: 0;
  background: transparent;
  color: var(--accent-deep);
  font-size: 11.5px;
  cursor: pointer;
}

.empty-relations {
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.8;
  padding: 8px 2px;
}

.create-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.create-label {
  color: var(--text-2);
  font-size: 11.5px;
}

.create-hint {
  color: var(--text-3);
  font-size: 11.5px;
  overflow-wrap: anywhere;
}

.candidate-list {
  margin: 0;
  padding: 0;
  max-height: 180px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  list-style: none;
}

.candidate-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 12.5px;
}

.candidate-item:last-child {
  border-bottom: 0;
}

.candidate-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.candidate-key {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10px;
}

.create-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>
