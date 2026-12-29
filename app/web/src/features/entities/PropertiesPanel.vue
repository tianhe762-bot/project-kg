<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NButton, NInput, NSelect, NSwitch, useDialog } from 'naive-ui'
import { useRouter } from 'vue-router'

import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage, http } from '@/api/client'
import type { Label, SearchNodeResult, SearchResponse } from '@/api/types'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { patchEntity } from '@/features/entities/api'
import type { EntityNodeView, PatchEntityBody } from '@/features/entities/api'
import { fieldsOf, nodeAliases } from '@/features/entities/meta'
import type { EntityFieldSpec } from '@/features/entities/meta'
import { LABEL_ZH, rankLabel } from '@/registry'
import { renderMarkdownText } from '@/utils/markdown'
import { toast } from '@/utils/toast'

/**
 * 档案页「关键属性」面板：business 组展示 + 页内编辑（PATCH）+ 别名增删。
 * 别名只走 aliases_add / aliases_remove（v3 契约，properties 传 aliases 会 400）。
 */
const props = defineProps<{
  label: Label
  entityRef: string
  node: EntityNodeView
  editing: boolean
}>()

const emit = defineEmits<{
  (event: 'update:editing', value: boolean): void
  (event: 'saved', node: EntityNodeView): void
}>()

const router = useRouter()
const dialog = useDialog()

const businessFields = computed(() => fieldsOf(props.label, 'business'))
const form = ref<Record<string, unknown>>({})
const saving = ref(false)
const formError = ref('')
const isCore = computed(() => props.label === 'Core')

/**
 * 编辑态星级下拉：value 用字符串与 form 值保持一致，保存时 buildProperties 会转 int。
 * Core 的 rank 恒为 0 且不可改，不展示下拉。
 */
const RANK_OPTIONS = [1, 2, 3, 4].map((rank) => ({ label: rankLabel(rank), value: String(rank) }))

/* ---------------- 编辑态「归属上级（ORBITS）」搜索 ----------------
 * Schema 4.0：非 Core 实体恰好 1 条 ORBITS 出边；改挂上级与调星级在同一 PATCH 里提交，
 * 后端才能按「上级 rank ≤ 下级 rank」校验，避免先改 rank 再改挂时的临时 409 rank_conflict。
 */
const selectedParentId = ref('')
const selectedParentName = ref('')
const parentKeyword = ref('')
const parentCandidates = ref<SearchNodeResult[]>([])
const parentSearching = ref(false)
let parentTimer: number | null = null

const visibleFields = computed(() =>
  businessFields.value.filter((field) => normalizeValue(props.node.props[field.name]) !== '')
)

const viewFields = computed(() => visibleFields.value)

const aliases = computed(() => nodeAliases(props.node.props))
const newAlias = ref('')

function normalizeValue(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'number') return String(value)
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.join('、')
  return JSON.stringify(value)
}

/** 把 fmt=markdown 的字段（如 summary/notes）渲染为 HTML；空值返回空串。 */
function renderMd(value: unknown): string {
  const text = normalizeValue(value)
  if (!text.trim()) return ''
  return renderMarkdownText(text).html
}

function resetForm(): void {
  const next: Record<string, unknown> = {}
  for (const field of businessFields.value) {
    const raw = props.node.props[field.name]
    if (field.type === 'bool') next[field.name] = raw === true
    else if (field.type === 'int') next[field.name] = raw === null || raw === undefined ? '' : String(raw)
    else next[field.name] = raw === null || raw === undefined ? '' : String(raw)
  }
  form.value = next
  formError.value = ''
  resetParentSearch()
}

/** 当前上级（后端 detail 的 props 会派生 parent_id / parent_name；读不到时提示默认根节点）。 */
const currentParentText = computed(() => {
  const source = props.node.props || {}
  const name = typeof source.parent_name === 'string' ? source.parent_name : ''
  const id = typeof source.parent_id === 'string' ? source.parent_id : ''
  if (name && id) return name + '（' + id + '）'
  if (name) return name
  if (id) return id
  return '默认根节点（Core）'
})

const parentPlaceholder = computed(() =>
  selectedParentId.value
    ? '已选择：' + selectedParentName.value + '，可继续搜索更换'
    : '搜索并选择新的 ORBITS 上级（如根节点 / 服务器 / 项目）'
)

/** 只有真正选定且与当前上级不同才传 parent，未改动不触发改挂。 */
const pendingParentId = computed(() => {
  const id = selectedParentId.value
  if (!id) return ''
  return id === String(props.node.props?.parent_id || '') ? '' : id
})

function resetParentSearch(): void {
  if (parentTimer !== null) {
    window.clearTimeout(parentTimer)
    parentTimer = null
  }
  selectedParentId.value = ''
  selectedParentName.value = ''
  parentKeyword.value = ''
  parentCandidates.value = []
  parentSearching.value = false
}

function onParentKeyword(value: string): void {
  parentKeyword.value = value
  if (parentTimer !== null) window.clearTimeout(parentTimer)
  if (!value.trim()) {
    parentCandidates.value = []
    return
  }
  parentTimer = window.setTimeout(() => {
    void searchParents()
  }, 300)
}

/** 关键词搜索任意实体（含 Core），候选可点选为新的 ORBITS 上级。 */
async function searchParents(): Promise<void> {
  const text = parentKeyword.value.trim()
  if (!text) {
    parentCandidates.value = []
    return
  }
  parentSearching.value = true
  try {
    const data = await http.get<SearchResponse>('/v2/search', {
      query: { q: text, limit: 8 },
      silentToast: true
    })
    parentCandidates.value = (data?.nodes || []).filter((item) => item.id !== props.node.id)
  } catch (err) {
    formError.value = errorMessage(err)
  } finally {
    parentSearching.value = false
  }
}

function chooseParent(item: SearchNodeResult): void {
  if (item.id === props.node.id) {
    formError.value = '不能把实体挂到自身下面。'
    return
  }
  selectedParentId.value = item.id
  selectedParentName.value = item.name || item.key || item.id
  parentKeyword.value = ''
  parentCandidates.value = []
  formError.value = ''
}

function clearParent(): void {
  selectedParentId.value = ''
  selectedParentName.value = ''
  parentKeyword.value = ''
  parentCandidates.value = []
}

onBeforeUnmount(() => {
  if (parentTimer !== null) window.clearTimeout(parentTimer)
})

watch(
  () => props.editing,
  (value) => {
    if (value) resetForm()
  },
  { immediate: true }
)

function addAliasInput(): void {
  addAlias(newAlias.value)
  newAlias.value = ''
}

function selectOptions(field: EntityFieldSpec): Array<{ label: string; value: string }> {
  const values = field.enum || field.suggest || []
  return values.map((value) => ({ label: value, value }))
}

function setFieldValue(field: EntityFieldSpec, value: string | boolean | null): void {
  form.value[field.name] = value === null ? '' : value
}

function validate(): string {
  for (const field of businessFields.value) {
    if (!field.required) continue
    const raw = String(form.value[field.name] ?? '').trim()
    if (!raw) return field.label + '不能为空。'
  }
  for (const field of businessFields.value) {
    if (field.type !== 'int') continue
    const text = String(form.value[field.name] ?? '').trim()
    if (text && !/^\d+$/.test(text)) return field.label + '必须是整数。'
  }
  return ''
}

function buildProperties(): Record<string, unknown> {
  const result: Record<string, unknown> = {}
  for (const field of businessFields.value) {
    if (field.type === 'bool') {
      result[field.name] = form.value[field.name] === true
      continue
    }
    const raw = String(form.value[field.name] ?? '').trim()
    if (!raw) {
      result[field.name] = null
      continue
    }
    result[field.name] = field.type === 'int' ? Number(raw) : raw
  }
  return result
}

async function save(): Promise<void> {
  const message = validate()
  if (message) {
    formError.value = message
    return
  }
  saving.value = true
  formError.value = ''
  try {
    // 属性与改挂上级同一 PATCH 提交（后端同事务处理，避免 rank_conflict 中间态）。
    const body: PatchEntityBody = { properties: buildProperties() }
    if (pendingParentId.value) body.parent = pendingParentId.value
    const node = await patchEntity(props.entityRef, body)
    resetParentSearch()
    emit('saved', node)
    emit('update:editing', false)
    toast.success('已保存属性')
  } catch (err) {
    formError.value = errorMessage(err)
  } finally {
    saving.value = false
  }
}

function cancel(): void {
  emit('update:editing', false)
  resetForm()
}

function addAlias(alias: string): void {
  const text = alias.trim()
  if (!text) return
  if (aliases.value.includes(text)) {
    toast.warning('该别名已存在')
    return
  }
  void applyAliases(undefined, [text])
}

function removeAlias(alias: string): void {
  dialog.warning({
    title: '移除别名',
    content: '确定从该实体移除别名「' + alias + '」？',
    positiveText: '移除',
    negativeText: '取消',
    onPositiveClick: () => {
      void applyAliases([alias], undefined)
    }
  })
}

async function applyAliases(remove?: string[], add?: string[]): Promise<void> {
  saving.value = true
  formError.value = ''
  try {
    const node = await patchEntity(props.entityRef, { aliases_add: add, aliases_remove: remove })
    emit('saved', node)
    toast.success('别名已更新')
  } catch (err) {
    formError.value = errorMessage(err)
  } finally {
    saving.value = false
  }
}

function openRelation(label: string, id: string): void {
  void router.push('/e/' + label + '/' + encodeURIComponent(id))
}
</script>

<template>
  <section class="card panel">
    <div class="panel-head">
      <h2 class="panel-title">关键属性</h2>
      <div class="panel-actions">
        <template v-if="editing">
          <NButton size="tiny" :disabled="saving" @click="cancel">取消</NButton>
          <NButton size="tiny" type="primary" :loading="saving" @click="save">保存</NButton>
        </template>
        <span v-else class="panel-note">business 组字段</span>
      </div>
    </div>

    <div v-if="!editing" class="view-grid">
      <template v-for="field in viewFields" :key="field.name">
        <div class="view-item">
          <span class="view-label">{{ field.label }}</span>
          <div class="view-value">
            <!-- 星级：非 Core 展示中文天体名（如「1级 · 恒星」）；Core 的 rank 在 system 组不在此处 -->
            <span v-if="field.name === 'rank' && !isCore" class="view-text">
              {{ rankLabel(Number(node.props[field.name]), label) }}
            </span>
            <StatusBadge v-else-if="field.fmt === 'status'" :status="String(node.props[field.name] ?? '')" />
            <span v-else-if="field.fmt === 'mono'" class="mono">{{ normalizeValue(node.props[field.name]) }}</span>
            <div
              v-else-if="field.fmt === 'markdown'"
              class="md-content view-text"
              v-html="renderMd(node.props[field.name])"
            />
            <span v-else class="view-text">{{ normalizeValue(node.props[field.name]) }}</span>
          </div>
        </div>
      </template>
      <p v-if="viewFields.length === 0" class="muted empty-tip">暂无关键属性，可点击「编辑」补充。</p>
    </div>

    <div v-else-if="editing" class="edit-grid">
      <div v-for="field in businessFields" :key="field.name" class="edit-item">
        <label class="edit-label" :for="'field-' + field.name">
          {{ field.label }}<span v-if="field.required" class="required">*</span>
        </label>
        <NSwitch
          v-if="field.type === 'bool'"
          :id="'field-' + field.name"
          :value="form[field.name] === true"
          @update:value="(value: boolean) => setFieldValue(field, value)"
        />
        <!-- 星级：非 Core 用天体下拉（1..4），Core 恒 0 且只读 -->
        <NSelect
          v-else-if="field.name === 'rank' && !isCore"
          :value="String(form[field.name] ?? '')"
          :options="RANK_OPTIONS"
          placeholder="选择星级"
          @update:value="(value: string | null) => setFieldValue(field, value)"
        />
        <template v-else-if="field.fmt === 'status' && field.enum">
          <NSelect
            :value="String(form[field.name] ?? '')"
            :options="selectOptions(field)"
            clearable
            placeholder="选择状态"
            @update:value="(value: string | null) => setFieldValue(field, value)"
          />
          <!-- 明确「业务归档」与「回收站」的区别：前者只是状态，数据仍可检索 -->
          <p v-if="field.enum.includes('archived')" class="field-hint">
            「已归档」只是业务状态，数据仍保留、仍可检索；要真正删除请用右上角「放入回收站」。
          </p>
        </template>
        <NSelect
          v-else-if="field.suggest || field.enum"
          :value="String(form[field.name] ?? '')"
          :options="selectOptions(field)"
          filterable
          :tag="!field.enum"
          clearable
          placeholder="选择或输入"
          @update:value="(value: string | null) => setFieldValue(field, value)"
        />
        <NInput
          v-else-if="field.long"
          type="textarea"
          :autosize="{ minRows: 3, maxRows: 10 }"
          :value="String(form[field.name] ?? '')"
          :placeholder="field.label"
          @update:value="(value: string) => setFieldValue(field, value)"
        />
        <NInput
          v-else
          :value="String(form[field.name] ?? '')"
          :input-props="{ inputmode: field.type === 'int' ? 'numeric' : 'text' }"
          :placeholder="field.label"
          @update:value="(value: string) => setFieldValue(field, value)"
        />
      </div>
    </div>

    <p v-if="formError" class="form-error">{{ formError }}</p>

    <!-- 归属上级（ORBITS）：非 Core 才可改挂；与星级同一 PATCH 提交 -->
    <div v-if="editing && !isCore" class="parent-block">
      <div class="parent-head">
        <span class="view-label">归属上级（ORBITS）</span>
        <span class="panel-note">与星级一同保存，避免 rank 倒挂</span>
      </div>
      <p class="parent-current">当前上级：{{ currentParentText }}</p>
      <div v-if="selectedParentId" class="parent-picked">
        <span>当前选择：{{ selectedParentName }}（{{ selectedParentId }}）</span>
        <button type="button" class="alias-remove" aria-label="清除上级选择" @click="clearParent">×</button>
      </div>
      <NInput
        :value="parentKeyword"
        :placeholder="parentPlaceholder"
        size="small"
        clearable
        @update:value="onParentKeyword"
      />
      <p v-if="parentSearching" class="parent-hint">搜索中…</p>
      <ul v-if="parentCandidates.length > 0" class="parent-candidates">
        <li v-for="item in parentCandidates" :key="item.id">
          <button type="button" class="parent-candidate" @click="chooseParent(item)">
            <span class="parent-candidate-name">{{ item.name }}</span>
            <span class="parent-candidate-label">{{ LABEL_ZH[item.label] || item.label }}</span>
            <span class="parent-candidate-key mono">{{ item.key || item.id }}</span>
          </button>
        </li>
      </ul>
    </div>

    <div class="aliases-block">
      <div class="aliases-head">
        <span class="view-label">别名</span>
        <span class="panel-note">旧 key / 曾用名，用于寻址兜底</span>
      </div>
      <div class="alias-chips">
        <span v-for="alias in aliases" :key="alias" class="alias-chip">
          {{ alias }}
          <button
            v-if="editing"
            type="button"
            class="alias-remove"
            :aria-label="'移除别名 ' + alias"
            @click="removeAlias(alias)"
          >
            ×
          </button>
        </span>
        <span v-if="aliases.length === 0" class="muted empty-tip">暂无别名</span>
      </div>
      <div v-if="editing" class="alias-add">
        <NInput
          v-model:value="newAlias"
          placeholder="输入别名后回车添加"
          size="small"
          @keyup.enter="addAliasInput"
        />
      </div>
    </div>

    <div v-if="!editing" class="panel-foot">
      <EntityIcon :label="label" :size="13" />
      <button
        type="button"
        class="inline-link"
        @click="openRelation(label, node.id)"
      >
        查看规范 id：{{ node.id }}
      </button>
    </div>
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
  margin-bottom: 12px;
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

.view-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 24px;
}

.view-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-bottom: 8px;
  border-bottom: 1px dashed var(--border-soft);
}

.view-label {
  color: var(--text-3);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.view-value {
  color: var(--text);
  font-size: 13px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.view-text {
  white-space: pre-wrap;
}

/* fmt=markdown 字段（summary / notes 等）渲染后的排版 */
.md-content {
  white-space: normal;
  font-size: 13px;
  line-height: 1.75;
  overflow-wrap: anywhere;
}

.md-content :deep(h1),
.md-content :deep(h2),
.md-content :deep(h3),
.md-content :deep(h4) {
  margin: 14px 0 8px;
  font-weight: 600;
  line-height: 1.4;
}

.md-content :deep(h1) {
  font-size: 17px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--border);
}

.md-content :deep(h2) {
  font-size: 15px;
}

.md-content :deep(h3),
.md-content :deep(h4) {
  font-size: 14px;
}

.md-content :deep(h1:first-child),
.md-content :deep(h2:first-child),
.md-content :deep(h3:first-child) {
  margin-top: 0;
}

.md-content :deep(p) {
  margin: 6px 0;
}

.md-content :deep(ul),
.md-content :deep(ol) {
  margin: 6px 0;
  padding-left: 20px;
}

.md-content :deep(li) {
  margin: 3px 0;
}

.md-content :deep(blockquote) {
  margin: 8px 0;
  padding: 6px 12px;
  border-left: 3px solid var(--border-strong);
  opacity: 0.85;
}

.md-content :deep(code) {
  font-family: var(--font-mono);
  font-size: 12px;
  padding: 1px 5px;
  border-radius: 3px;
  background: var(--surface-2);
}

.md-content :deep(pre) {
  margin: 8px 0;
  padding: 10px 12px;
  overflow-x: auto;
  border-radius: 5px;
  background: var(--surface-2);
}

.md-content :deep(pre code) {
  padding: 0;
  background: transparent;
}

.md-content :deep(table) {
  width: 100%;
  margin: 8px 0;
  border-collapse: collapse;
  font-size: 12px;
}

.md-content :deep(th),
.md-content :deep(td) {
  padding: 5px 8px;
  border: 1px solid var(--border);
  text-align: left;
  vertical-align: top;
}

.md-content :deep(th) {
  font-weight: 600;
  background: var(--surface-2);
}

.md-content :deep(hr) {
  margin: 14px 0;
  border: none;
  border-top: 1px solid var(--border);
}

.md-content :deep(a) {
  text-decoration: underline;
}

.mono {
  font-family: var(--font-mono);
  font-size: 12px;
}

.edit-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 18px;
}

.edit-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.edit-label {
  color: var(--text-2);
  font-size: 11.5px;
}

.required {
  margin-left: 3px;
  color: var(--danger);
}

.form-error {
  margin-top: 10px;
  color: var(--danger);
  font-size: 12px;
}

.aliases-block {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--border);
}

.aliases-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.alias-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 7px;
}

.alias-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 9px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface-2);
  color: var(--text-2);
  font-family: var(--font-mono);
  font-size: 11px;
}

.alias-remove {
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
}

.alias-remove:hover {
  color: var(--danger);
}

.alias-add {
  margin-top: 8px;
  max-width: 320px;
}

.panel-foot {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 14px;
  padding-top: 10px;
  border-top: 1px dashed var(--border-soft);
}

.inline-link {
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  cursor: pointer;
  overflow-wrap: anywhere;
  text-align: left;
}

.inline-link:hover {
  color: var(--accent-deep);
}

.empty-tip {
  font-size: 12px;
}

.parent-block {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--border);
}

.parent-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.parent-current {
  margin: 6px 0 8px;
  color: var(--text-3);
  font-size: 11.5px;
  overflow-wrap: anywhere;
}

.parent-picked {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-bottom: 8px;
  padding: 1px 9px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 11px;
  overflow-wrap: anywhere;
}

.parent-hint {
  margin: 6px 0 0;
  color: var(--text-3);
  font-size: 11.5px;
}

.parent-candidates {
  margin: 8px 0 0;
  padding: 0;
  max-height: 170px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  list-style: none;
}

.parent-candidate {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 6px 10px;
  border: 0;
  border-bottom: 1px dashed var(--border-soft);
  background: transparent;
  color: var(--text);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

.parent-candidate:last-child {
  border-bottom: 0;
}

.parent-candidate:hover {
  background: var(--surface-2);
}

.parent-candidate-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.parent-candidate-label {
  color: var(--text-3);
  font-size: 11px;
}

.parent-candidate-key {
  color: var(--text-3);
  font-size: 10px;
}

@media (max-width: 767.98px) {
  .view-grid,
  .edit-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
.field-hint {
  margin: 6px 0 0;
  color: var(--text-3);
  font-size: 12px;
  line-height: 1.5;
}
</style>
