<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NAlert, NButton, NInput, NModal, NSelect, NSwitch } from 'naive-ui'
import { useRouter } from 'vue-router'

import { errorMessage, http } from '@/api/client'
import { entityApi } from '@/api/entities'
import type { Label, SearchNodeResult, SearchResponse, SimilarEntityItem } from '@/api/types'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import { fieldsOf } from '@/features/entities/meta'
import type { EntityFieldSpec } from '@/features/entities/meta'
import {
  DEFAULT_RANK_BY_LABEL,
  LABEL_ZH,
  NAV_LABELS,
  STATUS_OPTIONS,
  rankLabel,
  statusLabel
} from '@/registry'
import { toast } from '@/utils/toast'

/**
 * 通用新建实体弹窗：
 * - 支持四大常规类型（Server / Project / Service / Issue），字段由注册表自动驱动；
 * - 支持指定 ORBITS 上级（从详情页「新建子节点」进入时自动带入）；
 * - 输入名称时调用 /v2/entities/similar 实时提示相似条目，避免重复建档。
 */
export interface ParentPreset {
  id: string
  name: string
  label?: Label
}

const props = withDefaults(
  defineProps<{
    show: boolean
    defaultLabel?: Label
    lockLabel?: boolean
    defaultParent?: ParentPreset | null
  }>(),
  {
    defaultLabel: 'Server',
    lockLabel: false,
    defaultParent: null
  }
)

const emit = defineEmits<{
  (event: 'update:show', value: boolean): void
  (event: 'created', node: { id: string; label: Label; name: string }): void
}>()

const router = useRouter()

const currentLabel = ref<Label>('Server')
const form = ref<Record<string, unknown>>({})
const saving = ref(false)
const formError = ref('')

/* ---------------- ORBITS 上级搜索 ---------------- */
const selectedParentId = ref('')
const selectedParentName = ref('')
const parentKeyword = ref('')
const parentCandidates = ref<SearchNodeResult[]>([])
const parentSearching = ref(false)
let parentTimer: number | null = null

/* ---------------- 相似条目查重 ---------------- */
const similarItems = ref<SimilarEntityItem[]>([])
let similarTimer: number | null = null

const labelOptions = computed(() =>
  NAV_LABELS.map((lbl) => ({ label: LABEL_ZH[lbl] + ' (' + lbl + ')', value: lbl }))
)

const RANK_OPTIONS = [1, 2, 3, 4].map((rank) => ({ label: rankLabel(rank), value: String(rank) }))

const businessFields = computed<EntityFieldSpec[]>(() =>
  fieldsOf(currentLabel.value, 'business').filter(
    (field) => !field.readonly && field.name !== 'pin_x' && field.name !== 'pin_y' && field.name !== 'server_name'
  )
)

function defaultStatusFor(lbl: Label): string {
  const options = STATUS_OPTIONS[lbl] || []
  return options[0] || ''
}

function resolveInitialLabel(): Label {
  if (props.defaultLabel && NAV_LABELS.includes(props.defaultLabel)) {
    return props.defaultLabel
  }
  return NAV_LABELS[0] || 'Server'
}

function resetFieldsForLabel(lbl: Label): void {
  const next: Record<string, unknown> = {}
  for (const field of fieldsOf(lbl, 'business')) {
    if (field.name === 'status') {
      next[field.name] = defaultStatusFor(lbl)
    } else if (field.name === 'rank') {
      next[field.name] = String(DEFAULT_RANK_BY_LABEL[lbl] ?? 2)
    } else if (field.type === 'bool') {
      next[field.name] = false
    } else {
      next[field.name] = ''
    }
  }
  form.value = next
  formError.value = ''
  similarItems.value = []
}

function initModal(): void {
  currentLabel.value = resolveInitialLabel()
  resetFieldsForLabel(currentLabel.value)
  if (props.defaultParent?.id) {
    selectedParentId.value = props.defaultParent.id
    selectedParentName.value = props.defaultParent.name || props.defaultParent.id
  } else {
    selectedParentId.value = ''
    selectedParentName.value = ''
  }
  parentKeyword.value = ''
  parentCandidates.value = []
  parentSearching.value = false
}

watch(
  () => props.show,
  (visible) => {
    if (visible) initModal()
  }
)

watch(currentLabel, (next, prev) => {
  if (!props.show || next === prev) return
  resetFieldsForLabel(next)
})

function onNameInput(value: string): void {
  form.value.name = value
  if (similarTimer !== null) window.clearTimeout(similarTimer)
  const trimmed = value.trim()
  if (trimmed.length < 2) {
    similarItems.value = []
    return
  }
  similarTimer = window.setTimeout(() => {
    void checkSimilar(trimmed)
  }, 320)
}

async function checkSimilar(text: string): Promise<void> {
  try {
    const items = await entityApi.similar(currentLabel.value, text, 5)
    if (String(form.value.name || '').trim() === text) {
      similarItems.value = items
    }
  } catch {
    // 相似检索失败不阻塞创建
  }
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
  }, 260)
}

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
    parentCandidates.value = data?.nodes || []
  } catch (err) {
    formError.value = errorMessage(err)
  } finally {
    parentSearching.value = false
  }
}

function chooseParent(item: SearchNodeResult): void {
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

function statusSelectOptions(field: EntityFieldSpec): Array<{ label: string; value: string }> {
  return (field.enum || []).map((val) => ({
    label: statusLabel(val) + '（' + val + '）',
    value: val
  }))
}

function buildProperties(): Record<string, unknown> | null {
  const out: Record<string, unknown> = {}
  for (const field of businessFields.value) {
    const raw = form.value[field.name]
    if (field.type === 'bool') {
      out[field.name] = raw === true
      continue
    }
    const text = typeof raw === 'string' ? raw.trim() : raw === undefined || raw === null ? '' : String(raw).trim()
    if (field.required && !text) {
      formError.value = '请填写必填项：' + field.label
      return null
    }
    if (!text) continue
    if (field.type === 'int') {
      const parsed = Number.parseInt(text, 10)
      if (!Number.isFinite(parsed)) {
        formError.value = field.label + ' 必须是整数'
        return null
      }
      out[field.name] = parsed
    } else {
      out[field.name] = text
    }
  }
  return out
}

async function submit(openAfter: boolean): Promise<void> {
  if (saving.value) return
  formError.value = ''
  const properties = buildProperties()
  if (!properties) return

  if (currentLabel.value === 'Service' && !selectedParentId.value) {
    formError.value = '新建服务需要指定归属上级（例如宿主服务器或项目）。'
    return
  }

  saving.value = true
  try {
    const created = await entityApi.create({
      label: currentLabel.value,
      properties,
      parent: selectedParentId.value || undefined,
      create_only: true
    })
    toast.success('已创建 ' + LABEL_ZH[currentLabel.value] + '：' + created.name)
    emit('created', { id: created.id, label: created.label, name: created.name })
    emit('update:show', false)
    if (openAfter && created.id) {
      void router.push('/e/' + created.label + '/' + encodeURIComponent(created.id))
    }
  } catch (err) {
    formError.value = errorMessage(err)
  } finally {
    saving.value = false
  }
}

function openSimilar(item: SimilarEntityItem): void {
  emit('update:show', false)
  void router.push('/e/' + item.label + '/' + encodeURIComponent(item.id))
}

function close(): void {
  if (saving.value) return
  emit('update:show', false)
}

onBeforeUnmount(() => {
  if (parentTimer !== null) window.clearTimeout(parentTimer)
  if (similarTimer !== null) window.clearTimeout(similarTimer)
})
</script>

<template>
  <NModal
    :show="show"
    preset="card"
    :title="'新建' + LABEL_ZH[currentLabel]"
    :style="{ width: '600px', maxWidth: '94vw' }"
    :mask-closable="!saving"
    @update:show="(v: boolean) => emit('update:show', v)"
  >
    <div class="create-form">
      <div class="form-row form-row--type">
        <label class="field-label">实体类型 <span class="req">*</span></label>
        <NSelect
          v-model:value="currentLabel"
          :options="labelOptions"
          :disabled="lockLabel || saving"
          size="small"
        />
      </div>

      <div class="form-row">
        <label class="field-label">
          归属上级（ORBITS）
          <span v-if="currentLabel === 'Service'" class="req">*</span>
          <span v-else class="field-opt">留空则默认挂到根节点</span>
        </label>
        <div v-if="selectedParentId" class="parent-chip">
          <span class="parent-chip-text">{{ selectedParentName }}</span>
          <span class="parent-chip-id mono">{{ selectedParentId }}</span>
          <NButton size="tiny" quaternary :disabled="saving" @click="clearParent">清除</NButton>
        </div>
        <NInput
          :value="parentKeyword"
          size="small"
          clearable
          :disabled="saving"
          :placeholder="selectedParentId ? '搜索以更换上级…' : '输入名称/ID 搜索上级节点…'"
          @update:value="onParentKeyword"
        />
        <div v-if="parentSearching" class="hint-line">搜索中…</div>
        <div v-else-if="parentCandidates.length > 0" class="candidate-list">
          <button
            v-for="item in parentCandidates"
            :key="item.id"
            type="button"
            class="candidate-item"
            @click="chooseParent(item)"
          >
            <EntityIcon :label="item.label" :size="14" />
            <span class="candidate-name">{{ item.name }}</span>
            <span class="candidate-meta">{{ LABEL_ZH[item.label] }}</span>
          </button>
        </div>
      </div>

      <div v-for="field in businessFields" :key="field.name" class="form-row">
        <label class="field-label">
          {{ field.label }}
          <span v-if="field.required" class="req">*</span>
        </label>

        <template v-if="field.name === 'name'">
          <NInput
            :value="String(form[field.name] ?? '')"
            size="small"
            :disabled="saving"
            :placeholder="'请输入' + field.label"
            @update:value="onNameInput"
          />
          <div v-if="similarItems.length > 0" class="similar-box">
            <span class="similar-title">发现相似条目（点击可先查看，避免重复）：</span>
            <div class="similar-list">
              <button
                v-for="item in similarItems"
                :key="item.id"
                type="button"
                class="similar-item"
                @click="openSimilar(item)"
              >
                <EntityIcon :label="item.label" :size="13" />
                <span>{{ item.name }}</span>
              </button>
            </div>
          </div>
        </template>

        <NSelect
          v-else-if="field.name === 'rank'"
          :value="String(form[field.name] ?? '')"
          size="small"
          :options="RANK_OPTIONS"
          :disabled="saving"
          @update:value="(v: string) => (form[field.name] = v)"
        />

        <NSelect
          v-else-if="field.enum && field.enum.length > 0"
          :value="String(form[field.name] ?? '')"
          size="small"
          clearable
          :options="statusSelectOptions(field)"
          :disabled="saving"
          @update:value="(v: string | null) => (form[field.name] = v || '')"
        />

        <NSwitch
          v-else-if="field.type === 'bool'"
          :value="form[field.name] === true"
          :disabled="saving"
          @update:value="(v: boolean) => (form[field.name] = v)"
        />

        <NInput
          v-else-if="field.long || field.fmt === 'markdown'"
          :value="String(form[field.name] ?? '')"
          type="textarea"
          size="small"
          :autosize="{ minRows: 2, maxRows: 6 }"
          :disabled="saving"
          :placeholder="'选填，支持 Markdown'"
          @update:value="(v: string) => (form[field.name] = v)"
        />

        <NInput
          v-else
          :value="String(form[field.name] ?? '')"
          size="small"
          :disabled="saving"
          :placeholder="'请输入' + field.label"
          @update:value="(v: string) => (form[field.name] = v)"
        />
      </div>

      <NAlert v-if="formError" type="error" :bordered="false" class="form-alert">
        {{ formError }}
      </NAlert>
    </div>

    <template #footer>
      <div class="modal-footer">
        <NButton size="small" :disabled="saving" @click="close">取消</NButton>
        <NButton size="small" :loading="saving" @click="() => submit(false)">仅创建</NButton>
        <NButton size="small" type="primary" :loading="saving" @click="() => submit(true)">
          创建并打开
        </NButton>
      </div>
    </template>
  </NModal>
</template>

<style scoped>
.create-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 68vh;
  overflow-y: auto;
  padding-right: 4px;
}

.form-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.field-label {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
}

.req {
  color: var(--danger);
}

.field-opt {
  color: var(--text-3);
  font-size: 11px;
  font-weight: 400;
}

.parent-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  background: var(--surface-2);
  font-size: 12px;
}

.parent-chip-text {
  font-weight: 600;
  color: var(--text);
}

.parent-chip-id {
  margin-right: auto;
  color: var(--text-3);
  font-size: 11px;
}

.hint-line {
  color: var(--text-3);
  font-size: 11.5px;
}

.candidate-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 6px;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  background: var(--surface-2);
}

.candidate-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 5px 8px;
  border: none;
  border-radius: var(--r-xs);
  background: transparent;
  color: var(--text);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

.candidate-item:hover {
  background: var(--surface);
}

.candidate-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.candidate-meta {
  color: var(--text-3);
  font-size: 11px;
}

.similar-box {
  padding: 8px 10px;
  border: 1px dashed var(--warning);
  border-radius: var(--r-sm);
  background: color-mix(in srgb, var(--warning) 8%, transparent);
}

.similar-title {
  display: block;
  margin-bottom: 6px;
  color: var(--warning);
  font-size: 11.5px;
  font-weight: 600;
}

.similar-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.similar-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--text);
  font-size: 11.5px;
  cursor: pointer;
}

.similar-item:hover {
  border-color: var(--accent);
}

.form-alert {
  margin-top: 4px;
}

.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
