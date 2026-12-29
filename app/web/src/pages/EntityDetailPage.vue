<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NButton, NCheckbox, NInput, NModal, NSpin } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'

import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CopyButton from '@/components/CopyButton.vue'
import ErrorState from '@/components/ErrorState.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import type { AssetItem, GNode, Label } from '@/api/types'
import CreateEntityModal from '@/features/entities/CreateEntityModal.vue'
import EntityIcon from '@/features/entities/EntityIcon.vue'
import MetadataPanel from '@/features/entities/MetadataPanel.vue'
import PropertiesPanel from '@/features/entities/PropertiesPanel.vue'
import RelationGroups from '@/features/entities/RelationGroups.vue'
import {
  archiveEntity,
  fetchEntityDetail,
  fetchEntityRelations,
  findRelationTargets,
  archiveBusiness,
  mergeEntities,
  patchEntity
} from '@/features/entities/api'
import type { EntityNodeView, EntityRelationGroup } from '@/features/entities/api'
import { useMobile } from '@/features/common/useMobile'
import GraphSlot from '@/features/graph-view/GraphSlot.vue'
import { ALL_LABELS, LABEL_ZH, STATUS_SPECS, rankLabel } from '@/registry'
import { formatDateTime } from '@/utils/format'
import { goBackOr } from '@/utils/navigation'
import { toast } from '@/utils/toast'

/**
 * 全屏维基档案页（docs/11 §4.2 核心页）：
 * 头部 → 关键属性（business 编辑 + alias 增删）→ 关系分组 →
 * 局部关系图（embedded 1/2 跳 360px）→ 元数据折叠。
 * 旧 key/别名寻址命中后 router.replace 到规范 id URL。
 */
const route = useRoute()
const router = useRouter()
const isMobile = useMobile()

const loading = ref(false)
const error = ref('')
const node = ref<EntityNodeView | null>(null)
const showCreateChild = ref(false)

/** 根据当前实体类型推荐最常用的子节点类型，用户仍可在弹窗中切换。 */
const suggestedChildLabel = computed<Label>(() => {
  const lbl = node.value?.label
  if (lbl === 'Core') return 'Server'
  if (lbl === 'Server') return 'Service'
  if (lbl === 'Project') return 'Issue'
  if (lbl === 'Service') return 'Issue'
  return 'Issue'
})

function openInGraph(): void {
  if (!node.value?.id) return
  void router.push({ path: '/graph', query: { focus: node.value.id } })
}
const groups = ref<EntityRelationGroup[]>([])
const assets = ref<AssetItem[]>([])
const editing = ref(false)
const showArchive = ref(false)
const archiving = ref(false)

/* ---------------- 业务归档（status=archived） ----------------
 * 与「放入回收站」是两回事：
 * - 业务归档：仍是 :Entity，正常列表/搜索可见，只是状态标记为已归档
 * - 放入回收站：退出 :Entity，不在正常列表/搜索
 * 只有 Server / Project 的状态枚举里有 archived，其余类型不显示归档按钮。
 */
const showBizArchive = ref(false)
const bizArchiving = ref(false)
/** 归档时是否连带归档项目下的问题与服务（默认不连带，避免误改）。 */
const cascadeOnArchive = ref(false)

const supportsBizArchive = computed(() => {
  const label = node.value?.label as Label | undefined
  if (!label) return false
  return (STATUS_SPECS[label]?.groups.archived || []).length > 0
})

const isBizArchived = computed(() => String(node.value?.props?.status ?? '') === 'archived')

/** 取消归档时回到该类型的第一个「在用」状态（Server→online、Project→active）。 */
const activeStatus = computed(() => {
  const label = node.value?.label as Label | undefined
  if (!label) return ''
  return (STATUS_SPECS[label]?.groups.active || [])[0] || ''
})

/**
 * 项目下可连带归档的子项数量（来自当前关系分组，用于在弹窗里给出选项）。
 * Schema 4.0：项目下辖条目是 ORBITS 入边（Service/Issue -[:ORBITS]-> Project），
 * 不再有 HAS_ISSUE / PART_OF。
 */
const childIssues = computed(
  () =>
    groups.value
      .find((g) => g.type === 'ORBITS' && g.direction === 'in')
      ?.items.filter((item) => item.label === 'Issue') || []
)
const childServices = computed(
  () =>
    groups.value
      .find((g) => g.type === 'ORBITS' && g.direction === 'in')
      ?.items.filter((item) => item.label === 'Service') || []
)
/** 只有 Project 有「下辖问题/服务」的概念。 */
const showsCascadeOption = computed(
  () => node.value?.label === 'Project' && (childIssues.value.length > 0 || childServices.value.length > 0)
)

async function confirmBizArchive(): Promise<void> {
  if (!node.value) return
  bizArchiving.value = true
  try {
    const result = await archiveBusiness(entityRef.value, {
      cascade: showsCascadeOption.value && cascadeOnArchive.value
    })
    await reloadNode()
    const sub = result.cascaded
    const extra =
      sub.issues || sub.services
        ? '（连同 ' + sub.issues + ' 个问题、' + sub.services + ' 个服务一并归档）'
        : ''
    toast.success('已归档' + extra + '：数据保留，仍可在列表与搜索中查看。')
    showBizArchive.value = false
    cascadeOnArchive.value = false
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    bizArchiving.value = false
  }
}

/** 归档后重新拉详情，保证状态与关系都是最新。 */
async function reloadNode(): Promise<void> {
  try {
    const detail = await fetchEntityDetail(entityRef.value)
    node.value = detail.node
    groups.value = await fetchEntityRelations(entityRef.value)
  } catch {
    /* 刷新失败不阻塞主流程，页面仍显示旧数据 */
  }
}

async function unarchiveBiz(): Promise<void> {
  if (!node.value || !activeStatus.value) return
  bizArchiving.value = true
  try {
    const updated = await patchEntity(entityRef.value, { properties: { status: activeStatus.value } })
    node.value = updated
    toast.success('已取消归档，状态恢复为「' + activeStatus.value + '」。')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    bizArchiving.value = false
  }
}
const graphDepth = ref<1 | 2>(1)
const graphKey = ref(0)
const relationRef = ref<InstanceType<typeof RelationGroups> | null>(null)

const typeParam = computed<Label>(() => route.params.type as Label)
// vue-router 已解码 path 参数，这里不要再 decode（避免 key 含 % 时抛 URIError）
const refParam = computed(() => String(route.params.ref || ''))
const isValidLabel = computed(() => (ALL_LABELS as string[]).includes(typeParam.value))
const entityRef = computed(() => node.value?.id || refParam.value)
const displayName = computed(() => node.value?.name || refParam.value)

async function load(): Promise<void> {
  if (!isValidLabel.value || !refParam.value) {
    error.value = '无效的档案地址。'
    loading.value = false
    return
  }
  loading.value = true
  error.value = ''
  try {
    const [detail, relationGroups] = await Promise.all([
      fetchEntityDetail(refParam.value),
      fetchEntityRelations(refParam.value)
    ])
    node.value = detail.node
    groups.value = relationGroups
    assets.value = detail.assets || []
    if (detail.node.id && detail.node.id !== refParam.value) {
      // 旧 key / 别名 → 规范 id URL（保留 ?edit 等查询参数）
      await router.replace({
        name: 'entity-detail',
        params: { type: detail.node.label, ref: detail.node.id },
        query: route.query
      })
      return
    }
    editing.value = route.query.edit === '1' && !isMobile.value
  } catch (err) {
    error.value = errorMessage(err)
    node.value = null
  } finally {
    loading.value = false
  }
}

watch(
  () => [route.params.type, route.params.ref],
  () => {
    void load()
  },
  { immediate: true }
)

function formatBytes(value?: number): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '—'
  if (value < 1024) return value + ' B'
  if (value < 1024 * 1024) return (value / 1024).toFixed(1) + ' KB'
  return (value / (1024 * 1024)).toFixed(1) + ' MB'
}

function onSaved(updated: EntityNodeView): void {
  node.value = updated
  // 属性保存可能同事务改挂 ORBITS 上级（parent），关系分组与局部图会随之变化。
  void reloadRelations()
}

async function reloadRelations(): Promise<void> {
  try {
    groups.value = await fetchEntityRelations(entityRef.value)
    graphKey.value += 1
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function confirmArchive(): Promise<void> {
  if (!node.value) return
  archiving.value = true
  try {
    await archiveEntity(entityRef.value, 'web archive from detail page')
    toast.success('已放入回收站，可在回收站恢复。')
    showArchive.value = false
    await router.push('/e/' + node.value.label)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    archiving.value = false
  }
}

/* ---------------- 合并 ---------------- */

const showMerge = ref(false)
const mergeKeyword = ref('')
const mergeCandidates = ref<GNode[]>([])
const mergeVictim = ref<GNode | null>(null)
const canonicalKey = ref('')
const mergeError = ref('')
const merging = ref(false)
const mergeSearching = ref(false)
let mergeTimer: number | null = null

function openMerge(): void {
  mergeKeyword.value = ''
  mergeCandidates.value = []
  mergeVictim.value = null
  canonicalKey.value = ''
  mergeError.value = ''
  showMerge.value = true
}

function onMergeKeyword(value: string): void {
  mergeKeyword.value = value
  mergeVictim.value = null
  if (mergeTimer !== null) window.clearTimeout(mergeTimer)
  mergeTimer = window.setTimeout(() => {
    void searchMergeVictims()
  }, 300)
}

async function searchMergeVictims(): Promise<void> {
  const text = mergeKeyword.value.trim()
  if (!text || !node.value) {
    mergeCandidates.value = []
    return
  }
  mergeSearching.value = true
  try {
    mergeCandidates.value = await findRelationTargets(node.value.label, text, 8)
  } catch (err) {
    mergeError.value = errorMessage(err)
  } finally {
    mergeSearching.value = false
  }
}

function chooseVictim(item: GNode): void {
  if (item.id === entityRef.value) {
    mergeError.value = '不能合并自身。'
    return
  }
  mergeVictim.value = item
  mergeError.value = ''
}

async function submitMerge(): Promise<void> {
  if (!node.value) return
  if (!mergeVictim.value) {
    mergeError.value = '请选择要并入的牺牲者（victim）实体。'
    return
  }
  merging.value = true
  mergeError.value = ''
  try {
    const result = await mergeEntities({
      survivor: entityRef.value,
      victim: mergeVictim.value.id,
      canonical_key: canonicalKey.value.trim() || undefined
    })
    const moved = typeof result.moved === 'number' ? result.moved : 0
    toast.success('合并完成：迁移 ' + moved + ' 条关系')
    showMerge.value = false
    await load()
  } catch (err) {
    mergeError.value = errorMessage(err)
  } finally {
    merging.value = false
  }
}

function openRelations(): void {
  relationRef.value?.openCreate()
}

function goBack(): void {
  goBackOr(router, '/e/' + typeParam.value)
}

onBeforeUnmount(() => {
  if (mergeTimer !== null) window.clearTimeout(mergeTimer)
})
</script>

<template>
  <div class="page detail-page">
    <div class="crumb">
      <button type="button" class="crumb-back" @click="goBack">← 返回</button>
      <span class="crumb-divider" aria-hidden="true">|</span>
      <RouterLink to="/" class="crumb-link">仪表盘</RouterLink>
      <span class="crumb-sep">/</span>
      <RouterLink :to="'/e/' + typeParam" class="crumb-link">{{ LABEL_ZH[typeParam] || typeParam }}</RouterLink>
      <span class="crumb-sep">/</span>
      <span class="crumb-current">{{ displayName || '档案' }}</span>
    </div>

    <ErrorState
      v-if="error"
      title="档案加载失败"
      :message="error"
      @retry="load"
    />

    <NSpin v-else :show="loading">
      <template v-if="node">
        <header class="card entity-header">
          <div class="header-main">
            <EntityIcon :label="node.label" :size="30" />
            <div class="header-text">
              <p class="header-type">{{ LABEL_ZH[node.label] }} · {{ rankLabel(Number(node.props.rank), node.label) }}</p>
              <h1 class="header-name">{{ displayName }}</h1>
              <div class="header-ids">
                <span class="key-chip">
                  <span class="mono">{{ node.key || node.id }}</span>
                  <CopyButton :value="node.key || node.id" title="复制 key" silent />
                </span>
                <span class="id-text mono">{{ node.id }}</span>
                <CopyButton :value="node.id" title="复制 id" silent />
              </div>
            </div>
            <StatusBadge :status="node.status" size="md" />
          </div>

          <div class="header-actions">
            <template v-if="!isMobile">
              <NButton size="small" :type="editing ? 'primary' : 'default'" @click="editing = !editing">
                {{ editing ? '完成编辑' : '编辑' }}
              </NButton>
              <NButton v-if="node.label !== 'Issue'" size="small" @click="showCreateChild = true">
                + 新建子节点
              </NButton>
              <NButton size="small" @click="openRelations">建关系</NButton>
              <NButton size="small" quaternary @click="openInGraph">在图谱查看</NButton>
              <!-- Core（0 级奇点）：全局唯一、无上级、不可归档/合并/删除，后端会 400/409 拦截 -->
              <template v-if="node.label !== 'Core'">
                <span class="action-divider" aria-hidden="true" />
                <NButton size="small" @click="openMerge">合并</NButton>
                <!-- 业务归档：仍在 :Entity，数据保留可检索；仅 Server/Project 支持 -->
                <NButton
                  v-if="supportsBizArchive && !isBizArchived"
                  size="small"
                  type="warning"
                  ghost
                  :loading="bizArchiving"
                  @click="showBizArchive = true"
                >
                  归档
                </NButton>
                <NButton
                  v-else-if="supportsBizArchive && isBizArchived"
                  size="small"
                  :loading="bizArchiving"
                  @click="unarchiveBiz"
                >
                  取消归档
                </NButton>
                <NButton
                  size="small"
                  type="error"
                  ghost
                  @click="showArchive = true"
                >
                  放入回收站
                </NButton>
              </template>
            </template>
            <span v-else class="mobile-note">移动端仅查看，编辑请用桌面端</span>
          </div>
        </header>

        <PropertiesPanel
          :label="node.label"
          :entity-ref="entityRef"
          :node="node"
          :editing="editing && !isMobile"
          @update:editing="(value: boolean) => (editing = value)"
          @saved="onSaved"
        />

        <RelationGroups
          ref="relationRef"
          :entity-ref="entityRef"
          :entity-label="node.label"
          :groups="groups"
          :editable="!isMobile"
          @changed="reloadRelations"
        />

        <section class="card graph-panel">
          <div class="panel-head">
            <h2 class="panel-title">局部关系图</h2>
            <div class="graph-tools">
              <button
                type="button"
                class="depth-btn"
                :class="{ active: graphDepth === 1 }"
                @click="graphDepth = 1"
              >
                1 跳
              </button>
              <button
                type="button"
                class="depth-btn"
                :class="{ active: graphDepth === 2 }"
                @click="graphDepth = 2"
              >
                2 跳
              </button>
              <RouterLink
                :to="{ path: '/graph', query: { focus: entityRef, depth: String(graphDepth) } }"
                class="graph-open"
              >
                在全局图谱中打开
              </RouterLink>
            </div>
          </div>
          <GraphSlot
            :key="graphKey + ':' + graphDepth"
            mode="embedded"
            :focus="entityRef"
            :depth="graphDepth"
            :wheel-zoom="false"
            height="360px"
          />
          <p class="graph-hint">嵌入模式普通滚轮交还页面滚动；按住 Ctrl / ⌘ 可缩放。点击节点跳转对应档案。</p>
        </section>

        <section class="card list-panel attachments-panel">
          <div class="panel-head">
            <h2 class="panel-title">附件</h2>
            <span class="panel-note">{{ assets.length }} 个</span>
          </div>
          <EmptyState v-if="!loading && assets.length === 0" compact title="暂无附件" />
          <ul v-else class="asset-list">
            <li v-for="asset in assets" :key="asset.id || asset.path" class="asset-item">
              <div class="asset-main">
                <span class="asset-name">{{ asset.name || asset.original_name || asset.title || asset.path }}</span>
                <span class="asset-path mono">{{ asset.path }}</span>
                <CopyButton v-if="asset.path" :value="asset.path" title="复制附件路径" silent />
              </div>
              <div class="asset-meta">
                <span v-if="asset.mime" class="meta-tag">{{ asset.mime }}</span>
                <span v-if="typeof asset.size === 'number'" class="meta-tag">{{ formatBytes(asset.size) }}</span>
                <span v-if="asset.created_at">{{ formatDateTime(asset.created_at) }}</span>
                <span v-if="asset.sha256" class="mono muted" :title="asset.sha256">sha256 {{ asset.sha256.slice(0, 12) }}…</span>
                <span v-if="asset.display_path" class="mono muted asset-display-path" :title="asset.display_path">{{ asset.display_path }}</span>
              </div>
            </li>
          </ul>
        </section>

        <MetadataPanel :label="node.label" :node="node" />

        <p class="updated-line">
          最近更新：{{ formatDateTime(String(node.props.updated_at || '')) || '—' }}
        </p>
      </template>
    </NSpin>

    <ConfirmDialog
      v-model:show="showBizArchive"
      title="归档"
      :message="'确定归档「' + displayName + '」？归档只是状态标记，数据仍保留、仍可在列表与搜索中查看；要删除请用「放入回收站」。'"
      confirm-text="归档"
      :loading="bizArchiving"
      @confirm="confirmBizArchive"
      @cancel="showBizArchive = false"
    >
      <div v-if="showsCascadeOption" class="cascade-option">
        <NCheckbox v-model:checked="cascadeOnArchive">
          同时归档其下的
          <b>{{ childIssues.length }}</b> 个问题、<b>{{ childServices.length }}</b> 个服务
        </NCheckbox>
        <p class="cascade-hint">
          不勾选则只归档当前项目；勾选后这些条目状态也会变成「已归档」。取消归档时不会自动恢复它们。
        </p>
      </div>
    </ConfirmDialog>

    <ConfirmDialog
      v-model:show="showArchive"
      title="放入回收站"
      :message="'确定把「' + displayName + '」放入回收站？可在回收站恢复。'"
      confirm-text="放入回收站"
      danger
      :loading="archiving"
      @confirm="confirmArchive"
      @cancel="showArchive = false"
    />

    <NModal
      v-model:show="showMerge"
      preset="card"
      title="合并实体"
      :style="{ width: 'min(540px, 92vw)' }"
      :mask-closable="!merging"
    >
      <div class="merge-form">
        <p class="merge-note">
          保留当前实体（survivor），把「牺牲者（victim）」的关系与别名迁移过来，并将 victim 归档。
          只能合并同类型实体。
        </p>
        <label class="merge-label">牺牲者（{{ LABEL_ZH[node?.label || 'Server'] }}）</label>
        <NInput
          :value="mergeKeyword"
          placeholder="输入名称 / key 搜索要合并的实体"
          clearable
          @update:value="onMergeKeyword"
        />
        <p v-if="mergeSearching" class="merge-hint">搜索中…</p>
        <ul v-if="mergeCandidates.length > 0" class="merge-candidates">
          <li v-for="item in mergeCandidates" :key="item.id">
            <button
              type="button"
              class="merge-candidate"
              :class="{ selected: mergeVictim?.id === item.id }"
              @click="chooseVictim(item)"
            >
              <span class="candidate-name">{{ item.name }}</span>
              <span class="candidate-key">{{ item.key || item.id }}</span>
            </button>
          </li>
        </ul>
        <p class="merge-picked">
          当前选择：{{ mergeVictim ? mergeVictim.name + '（' + mergeVictim.id + '）' : '未选择' }}
        </p>
        <label class="merge-label">规范 key（可选，需与类型前缀匹配）</label>
        <NInput
          :value="canonicalKey"
          placeholder="例如 server:new-name"
          clearable
          @update:value="(value: string) => (canonicalKey = value)"
        />
        <p v-if="mergeError" class="merge-error">{{ mergeError }}</p>
      </div>
      <template #footer>
        <div class="merge-actions">
          <NButton :disabled="merging" @click="showMerge = false">取消</NButton>
          <NButton type="primary" :loading="merging" @click="submitMerge">确认合并</NButton>
        </div>
      </template>
    </NModal>

    <CreateEntityModal
      v-model:show="showCreateChild"
      :default-label="suggestedChildLabel"
      :default-parent="node ? { id: node.id, name: displayName, label: node.label } : null"
      @created="() => load()"
    />
  </div>
</template>

<style scoped>
.detail-page {
  padding-top: 16px;
}

.action-divider {
  display: inline-block;
  width: 1px;
  height: 16px;
  margin: 0 2px;
  background: var(--border-strong);
}

.crumb {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 12px;
  color: var(--text-3);
  font-size: 11.5px;
}

.crumb-back {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 9px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--text-2);
  font-size: 11.5px;
  line-height: 1.4;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color var(--dur) var(--ease-out), background var(--dur) var(--ease-out), color var(--dur) var(--ease-out);
}

.crumb-back:hover {
  border-color: var(--border-strong);
  background: var(--surface-2);
  color: var(--accent-deep);
}

.crumb-divider {
  color: var(--border-strong);
  opacity: 0.7;
}

.crumb-link {
  color: var(--text-3);
}

.crumb-link:hover {
  color: var(--accent-deep);
}

.crumb-sep {
  opacity: 0.6;
}

.crumb-current {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.entity-header {
  padding: 16px 18px;
  margin-bottom: 14px;
}

.header-main {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.header-text {
  flex: 1;
  min-width: 0;
}

.header-type {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.06em;
}

.header-name {
  font-family: var(--font-serif);
  font-size: 24px;
  font-weight: 700;
  letter-spacing: 0.02em;
  line-height: 1.3;
  overflow-wrap: anywhere;
}

.header-ids {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  margin-top: 6px;
}

.key-chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 0 8px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 11px;
}

.id-text {
  color: var(--text-3);
  font-size: 10px;
  overflow-wrap: anywhere;
}

.header-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--border-soft);
}

.mobile-note {
  color: var(--text-3);
  font-size: 11.5px;
}

.graph-panel {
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

.graph-tools {
  display: flex;
  align-items: center;
  gap: 6px;
}

.depth-btn {
  padding: 2px 10px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface);
  color: var(--text-2);
  font-size: 11.5px;
  cursor: pointer;
}

.depth-btn.active {
  border-color: var(--accent-deep);
  background: var(--accent-soft);
  color: var(--accent-deep);
}

.graph-open {
  margin-left: 4px;
  color: var(--accent-deep);
  font-size: 11.5px;
}

.graph-hint {
  margin-top: 7px;
  color: var(--text-3);
  font-size: 10.5px;
}

.sections-panel,
.attachments-panel {
  padding: 16px 18px;
  margin-bottom: 14px;
}

.panel-extra {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.panel-hint {
  margin: 0 0 8px;
  color: var(--text-3);
  font-size: 11.5px;
}

.section-link-list,
.asset-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.section-link-item {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px 10px;
  padding: 7px 0;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 12.5px;
}

.section-link-item:last-child,
.asset-item:last-child {
  border-bottom: 0;
}

.section-link-title {
  color: var(--text);
  font-weight: 600;
}

.section-link-title:hover {
  color: var(--accent-deep);
}

.section-path {
  color: var(--text-3);
  font-size: 10.5px;
  overflow-wrap: anywhere;
}

.section-line {
  color: var(--text-3);
  font-size: 10.5px;
}

.asset-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--border-soft);
}

.asset-main {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px 10px;
}

.asset-name {
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.asset-path {
  color: var(--text-2);
  font-size: 10.5px;
  overflow-wrap: anywhere;
}

.asset-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  color: var(--text-3);
  font-size: 10.5px;
}

.asset-display-path {
  overflow-wrap: anywhere;
}

.meta-tag {
  padding: 0 6px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
}

.tag {
  padding: 0 7px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  color: var(--text-3);
  font-size: 9.5px;
  white-space: nowrap;
}

.tag-archived {
  border-style: dashed;
}

.updated-line {
  color: var(--text-3);
  font-size: 10.5px;
  text-align: right;
}

.merge-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.merge-note {
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.75;
}

.merge-label {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 11.5px;
}

.merge-hint,
.merge-picked {
  color: var(--text-3);
  font-size: 11.5px;
  overflow-wrap: anywhere;
}

.merge-candidates {
  margin: 0;
  padding: 0;
  max-height: 170px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  list-style: none;
}

.merge-candidate {
  display: flex;
  align-items: center;
  gap: 10px;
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

.merge-candidate:last-child {
  border-bottom: 0;
}

.merge-candidate.selected {
  background: var(--accent-soft);
  color: var(--accent-deep);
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

.merge-error {
  color: var(--danger);
  font-size: 12px;
}

.merge-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

@media (max-width: 767.98px) {
  .header-name {
    font-size: 20px;
  }

  .graph-tools {
    flex-wrap: wrap;
  }
}
.cascade-option {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.cascade-hint {
  margin: 6px 0 0;
  color: var(--text-3);
  font-size: 12px;
  line-height: 1.5;
}
</style>
