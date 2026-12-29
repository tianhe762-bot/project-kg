<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { NAlert, NButton, NCheckbox, NInput, NModal, NSpin } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'

import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CopyButton from '@/components/CopyButton.vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { errorMessage } from '@/api/client'
import type { SectionItem, SectionRevision } from '@/api/types'
import { useMobile } from '@/features/common/useMobile'
import {
  convertDocument,
  fetchDocument,
  fetchDocumentSections,
  fetchSectionRevision,
  listSectionRevisions,
  saveSection
} from '@/features/docs/api'
import type { DocumentDetailView } from '@/features/docs/api'
import { copyText } from '@/utils/clipboard'
import { formatDateTime } from '@/utils/format'
import { renderSections } from '@/utils/markdown'
import type { RenderedSection } from '@/utils/markdown'
import { goBackOr } from '@/utils/navigation'
import { toast } from '@/utils/toast'

/**
 * 文档阅读器（docs/11 §4.2）：
 * - 按 Section 渲染原文（markdown-it + highlight.js），含标题路径/锚点；
 * - managed_by='file' 只读，可二次确认「转为网页管理」；
 * - managed_by='web' 支持乐观锁编辑（text+rev）与修订历史查看/回滚。
 */
type DocSection = SectionItem

const route = useRoute()
const router = useRouter()
const isMobile = useMobile()

const loading = ref(false)
const error = ref('')
const doc = ref<DocumentDetailView | null>(null)
const sections = ref<DocSection[]>([])
const showArchivedSections = ref(route.query.archived === '1')

// vue-router 已解码 path 参数
const refParam = computed(() => String(route.params.ref || ''))
const rendered = computed<RenderedSection[]>(() => renderSections(sections.value))
const isWebManaged = computed(() => doc.value?.managed_by === 'web')

const toc = computed(() =>
  rendered.value.map((item) => ({
    id: item.id,
    text: item.heading,
    path: item.headingPath
  }))
)

async function load(): Promise<void> {
  if (!refParam.value) {
    error.value = '缺少文档路径或 id。'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const [meta, sectionData] = await Promise.all([
      fetchDocument(refParam.value),
      fetchDocumentSections(refParam.value, showArchivedSections.value)
    ])
    doc.value = meta
    sections.value = (sectionData.items || []) as DocSection[]
  } catch (err) {
    error.value = errorMessage(err)
    doc.value = null
    sections.value = []
  } finally {
    loading.value = false
  }
}

watch(refParam, () => {
  void load()
})

watch(showArchivedSections, () => {
  void load()
})

watch(
  () => route.query.archived,
  (value) => {
    const next = value === '1'
    if (next !== showArchivedSections.value) showArchivedSections.value = next
  }
)

onMounted(() => {
  void load()
})

/* ---------------- 代码块复制（markdown 渲染的按钮） ---------------- */

async function onContentClick(event: MouseEvent): Promise<void> {
  const target = event.target as HTMLElement | null
  const button = target?.closest('.code-copy') as HTMLElement | null
  if (!button) return
  const article = button.closest('[data-section-id]') as HTMLElement | null
  const sectionId = article?.dataset.sectionId || ''
  const section = rendered.value.find((item) => item.id === sectionId)
  const index = Number(button.dataset.codeIndex)
  const code = section?.codes[index]
  if (!code) return
  const ok = await copyText(code)
  if (ok) toast.success('已复制代码')
}

/* ---------------- 乐观锁编辑 + 修订历史 ---------------- */

const editingSection = ref<DocSection | null>(null)
const showEditor = ref(false)
const editText = ref('')
const editError = ref('')
const saving = ref(false)
const revisions = ref<SectionRevision[]>([])
const revisionsLoading = ref(false)
const revisionError = ref('')

function openEditor(section: DocSection): void {
  editingSection.value = section
  editText.value = section.text || ''
  editError.value = ''
  revisions.value = []
  revisionError.value = ''
  showEditor.value = true
  void loadRevisions(section.id)
}

async function loadRevisions(sectionId: string): Promise<void> {
  revisionsLoading.value = true
  try {
    revisions.value = await listSectionRevisions(sectionId, 20)
  } catch (err) {
    revisionError.value = errorMessage(err)
  } finally {
    revisionsLoading.value = false
  }
}

function currentRev(section: DocSection): number {
  if (typeof section.rev === 'number') return section.rev
  if (typeof section.edit_version === 'number') return section.edit_version
  return 1
}

async function saveEdit(): Promise<void> {
  if (!editingSection.value) return
  if (!editText.value.trim()) {
    editError.value = '正文不能为空。'
    return
  }
  saving.value = true
  editError.value = ''
  try {
    await saveSection(editingSection.value.id, editText.value, currentRev(editingSection.value))
    toast.success('已保存（rev + 1）')
    showEditor.value = false
    await load()
  } catch (err) {
    editError.value = errorMessage(err)
  } finally {
    saving.value = false
  }
}

async function loadRevisionIntoEditor(revision: SectionRevision): Promise<void> {
  if (!editingSection.value) return
  editError.value = ''
  try {
    const detail = await fetchSectionRevision(editingSection.value.id, revision.name)
    editText.value = detail.text || ''
    toast.info('已载入历史版本，保存后将作为新版本写入')
  } catch (err) {
    editError.value = errorMessage(err)
  }
}

/* ---------------- file → web 转换（二次确认） ---------------- */

const showConvert = ref(false)
const converting = ref(false)

async function confirmConvert(): Promise<void> {
  converting.value = true
  try {
    await convertDocument(refParam.value, 'web')
    toast.success('已转为网页管理')
    showConvert.value = false
    await load()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    converting.value = false
  }
}

function backToDocs(): void {
  goBackOr(router, '/docs')
}

function docTitle(): string {
  return doc.value?.title || refParam.value
}
</script>

<template>
  <div class="page page--doc">
    <div class="crumb">
      <button type="button" class="crumb-back" @click="backToDocs">← 返回</button>
      <span class="crumb-divider" aria-hidden="true">|</span>
      <RouterLink to="/docs" class="crumb-link">文档中心</RouterLink>
      <span class="crumb-sep">/</span>
      <span class="crumb-current">{{ docTitle() }}</span>
    </div>

    <ErrorState v-if="error" title="文档加载失败" :message="error" @retry="load" />

    <NSpin v-else :show="loading">
      <template v-if="doc">
        <header class="card doc-header">
          <div class="doc-title-row">
            <div class="doc-title-text">
              <h1 class="doc-title">{{ doc.title }}</h1>
              <div class="doc-path-line">
                <span class="mono doc-path">{{ doc.path }}</span>
                <CopyButton :value="doc.path" title="复制文档路径" silent />
              </div>
            </div>
            <div class="doc-tags">
              <span v-if="doc.archived_at" class="tag">已归档</span>
              <span class="tag" :class="isWebManaged ? 'tag-web' : 'tag-file'">
                {{ isWebManaged ? 'web 可编辑' : 'file 只读' }}
              </span>
            </div>
          </div>
          <div class="doc-meta-row">
            <span>节数 {{ doc.counts?.sections ?? sections.length }}</span>
            <span>活跃 {{ doc.counts?.active ?? sections.length }}</span>
            <span v-if="doc.counts?.archived">归档 {{ doc.counts.archived }}</span>
            <span v-if="doc.updated_at">更新 {{ formatDateTime(doc.updated_at) }}</span>
            <span class="doc-actions">
              <NCheckbox v-model:checked="showArchivedSections" size="small">
                显示已归档节（{{ doc.counts?.archived ?? 0 }}）
              </NCheckbox>
              <NButton v-if="!isWebManaged" size="tiny" @click="showConvert = true">转为网页管理</NButton>
              <NButton size="tiny" quaternary @click="backToDocs">← 返回</NButton>
            </span>
          </div>
          <div class="doc-info-grid">
            <span>章节：{{ doc.chapter || '—' }}</span>
            <span>
              创建：{{ formatDateTime(doc.created_at) || '—' }}
              <template v-if="doc.created_by"> · {{ doc.created_by }}</template>
            </span>
            <span>
              更新：{{ formatDateTime(doc.updated_at) || '—' }}
              <template v-if="doc.updated_by"> · {{ doc.updated_by }}</template>
            </span>
            <span>
              归档：{{ doc.archived_at ? formatDateTime(doc.archived_at) || doc.archived_at : '未归档' }}
              <template v-if="doc.archived_at"> · {{ doc.archived_by || '—' }}</template>
            </span>
            <span v-if="doc.archived_at">归档原因：{{ doc.archive_reason || '—' }}</span>
          </div>
        </header>

        <NAlert v-if="!isWebManaged" type="info" :bordered="false" class="file-alert">
          该文档由文件管理（kgdoc_sync 同步），网页端只读。确需网页编辑时可「转为网页管理」；转换后请避免再用同步脚本覆盖。
        </NAlert>

        <div class="doc-layout">
          <aside v-if="!isMobile && toc.length > 0" class="doc-toc">
            <p class="toc-title">目录（{{ toc.length }} 节）</p>
            <a
              v-for="(item, index) in toc"
              :key="item.id"
              :href="'#sec-' + item.id"
              class="toc-item"
              :title="item.path || item.text"
            >
              <span class="toc-index">{{ index + 1 }}</span>
              <span class="toc-text">{{ item.text }}</span>
            </a>
          </aside>

          <div class="doc-content" @click="onContentClick">
            <EmptyState
              v-if="sections.length === 0 && !loading"
              title="文档没有正文节"
              description="Section 尚未同步；请先运行 kgdoc_sync 或检查文档状态。"
            />

            <article
              v-for="item in rendered"
              :id="'sec-' + item.id"
              :key="item.id"
              class="section-block card"
              :class="{ 'section-archived': Boolean(item.archivedAt) }"
              :data-section-id="item.id"
            >
              <header class="section-head">
                <h2 class="section-title">{{ item.heading }}</h2>
                <div class="section-tools">
                  <span v-if="item.archivedAt" class="tag tag-archived">已归档</span>
                  <span v-if="item.startLine" class="mono section-line">L{{ item.startLine }}</span>
                  <span v-if="item.updatedAt" class="section-time">{{ formatDateTime(item.updatedAt) }}</span>
                  <NButton
                    v-if="isWebManaged && !isMobile"
                    size="tiny"
                    quaternary
                    @click.stop="openEditor(sections.find((s) => s.id === item.id) as DocSection)"
                  >
                    编辑
                  </NButton>
                </div>
              </header>

              <div class="md-body" v-html="item.html" />

            </article>
          </div>
        </div>
      </template>
    </NSpin>

    <NModal
      v-model:show="showEditor"
      preset="card"
      :title="'编辑 Section：' + (editingSection?.heading || '')"
      :style="{ width: 'min(760px, 94vw)' }"
      :mask-closable="!saving"
    >
      <div class="editor-form">
        <div class="editor-meta">
          <StatusBadge status="web" text="web 文档" size="sm" />
          <span class="mono">rev {{ editingSection ? currentRev(editingSection) : 1 }}</span>
          <span v-if="editingSection?.source_hash" class="mono muted">hash {{ editingSection.source_hash.slice(0, 12) }}…</span>
        </div>
        <NInput
          v-model:value="editText"
          type="textarea"
          :autosize="{ minRows: 12, maxRows: 26 }"
          placeholder="Section 正文（Markdown）"
        />
        <p v-if="editError" class="editor-error">{{ editError }}</p>

        <div class="revisions">
          <div class="revisions-head">
            <span class="revisions-title">修订历史</span>
            <span v-if="revisionsLoading" class="muted">加载中…</span>
            <span v-else class="muted">{{ revisions.length }} 个历史版本</span>
          </div>
          <p v-if="revisionError" class="editor-error">{{ revisionError }}</p>
          <ul v-if="revisions.length > 0" class="revision-list">
            <li v-for="revision in revisions" :key="revision.name" class="revision-item">
              <span class="mono revision-name">{{ revision.name }}</span>
              <span class="muted revision-size">{{ revision.size }} B</span>
              <span class="muted revision-time">{{ formatDateTime(revision.created_at) }}</span>
              <NButton size="tiny" quaternary @click="loadRevisionIntoEditor(revision)">载入</NButton>
            </li>
          </ul>
          <p v-else-if="!revisionsLoading" class="muted revision-empty">暂无修订记录（首次编辑前会保存当前正文为历史版本）。</p>
        </div>
      </div>
      <template #footer>
        <div class="editor-actions">
          <NButton :disabled="saving" @click="showEditor = false">取消</NButton>
          <NButton type="primary" :loading="saving" @click="saveEdit">保存（乐观锁）</NButton>
        </div>
      </template>
    </NModal>

    <ConfirmDialog
      v-model:show="showConvert"
      title="转为网页管理"
      message="转换后该文档将由网页工作台管理，kgdoc_sync 文件同步通道可能与之冲突。请确认已停止对该文件的同步，再执行转换。此操作会写入审计。"
      confirm-text="确认转换"
      danger
      :loading="converting"
      @confirm="confirmConvert"
      @cancel="showConvert = false"
    />
  </div>
</template>

<style scoped>
.page--doc {
  width: min(1280px, 100%);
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

.doc-header {
  padding: 16px 18px;
  margin-bottom: 12px;
}

.doc-title-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.doc-title-text {
  min-width: 0;
}

.doc-title {
  font-family: var(--font-serif);
  font-size: 22px;
  font-weight: 700;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.doc-path-line {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-top: 4px;
}

.doc-path {
  color: var(--text-3);
  font-size: 10.5px;
  overflow-wrap: anywhere;
}

.doc-tags {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  gap: 5px;
}

.tag {
  padding: 0 7px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  color: var(--text-3);
  font-size: 9.5px;
}

.tag-web {
  border-color: var(--success);
  color: var(--success);
}

.tag-archived {
  border-style: dashed;
}

.doc-meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 16px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--border-soft);
  color: var(--text-3);
  font-size: 11px;
}

.doc-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.doc-info-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  margin-top: 6px;
  color: var(--text-3);
  font-size: 11px;
}

.file-alert {
  margin-bottom: 12px;
}

.doc-layout {
  display: grid;
  grid-template-columns: 210px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.doc-toc {
  position: sticky;
  top: calc(var(--topbar-h) + 12px);
  max-height: calc(100dvh - var(--topbar-h) - 40px);
  overflow-y: auto;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--r-card);
  background: var(--surface-2);
}

.toc-title {
  margin-bottom: 6px;
  color: var(--text-3);
  font-size: 11px;
}

.toc-item {
  display: flex;
  gap: 6px;
  padding: 3px 0;
  color: var(--text-2);
  font-size: 11.5px;
  line-height: 1.5;
  text-decoration: none;
}

.toc-item:hover {
  color: var(--accent-deep);
  text-decoration: none;
}

.toc-index {
  flex: 0 0 16px;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 9.5px;
}

.toc-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-content {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.section-block {
  padding: 16px 20px 18px;
  scroll-margin-top: calc(var(--topbar-h) + 14px);
}

.section-archived {
  border-style: dashed;
}

.section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--border-soft);
}

.section-title {
  font-family: var(--font-serif);
  font-size: 17px;
  font-weight: 700;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.section-tools {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 8px;
  color: var(--text-3);
  font-size: 10px;
}

.section-line {
  font-family: var(--font-mono);
}

.md-body {
  color: var(--text-2);
  font-size: 13.5px;
  line-height: 1.85;
  overflow-wrap: anywhere;
}

.md-body :deep(h1),
.md-body :deep(h2),
.md-body :deep(h3),
.md-body :deep(h4) {
  margin: 14px 0 8px;
  color: var(--text);
  font-family: var(--font-serif);
  line-height: 1.45;
}

.md-body :deep(h1) {
  font-size: 19px;
}

.md-body :deep(h2) {
  font-size: 17px;
}

.md-body :deep(h3) {
  font-size: 15px;
}

.md-body :deep(p) {
  margin: 8px 0;
}

.md-body :deep(ul),
.md-body :deep(ol) {
  margin: 8px 0;
  padding-left: 22px;
}

.md-body :deep(li) {
  margin: 3px 0;
}

.md-body :deep(a) {
  color: var(--accent-deep);
}

.md-body :deep(blockquote) {
  margin: 10px 0;
  padding: 6px 14px;
  border-left: 3px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--text-2);
}

.md-body :deep(code) {
  padding: 1px 5px;
  border: 1px solid var(--border-soft);
  border-radius: 4px;
  background: var(--surface-2);
  font-size: 12px;
}

.md-body :deep(.code-block) {
  margin: 10px 0;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  overflow: hidden;
}

.md-body :deep(.code-head) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 10px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 10px;
}

.md-body :deep(.code-pre) {
  margin: 0;
  padding: 10px 12px;
  overflow-x: auto;
  background: var(--surface-raised);
  font-size: 12px;
  line-height: 1.65;
}

.md-body :deep(.code-pre code) {
  padding: 0;
  border: 0;
  background: transparent;
  font-size: inherit;
}

.md-body :deep(.code-copy) {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-size: 10px;
  cursor: pointer;
}

.md-body :deep(.code-copy:hover) {
  color: var(--accent-deep);
}

.md-body :deep(table) {
  width: 100%;
  margin: 10px 0;
  border-collapse: collapse;
  font-size: 12.5px;
}

.md-body :deep(th),
.md-body :deep(td) {
  padding: 6px 10px;
  border: 1px solid var(--border);
  text-align: left;
}

.md-body :deep(th) {
  background: var(--surface-2);
}

.md-body :deep(img),
.md-body :deep(.md-video) {
  max-width: 100%;
  border-radius: var(--r-sm);
}

.md-body :deep(hr) {
  margin: 16px 0;
  border: 0;
  border-top: 1px dashed var(--border);
}

.editor-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.editor-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--text-3);
  font-size: 11px;
}

.editor-error {
  color: var(--danger);
  font-size: 12px;
}

.revisions {
  margin-top: 6px;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
}

.revisions-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 4px;
}

.revisions-title {
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
}

.revision-list {
  margin: 0;
  padding: 0;
  max-height: 150px;
  overflow-y: auto;
  list-style: none;
}

.revision-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 3px 0;
  border-bottom: 1px dashed var(--border-soft);
  font-size: 11px;
}

.revision-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
}

.revision-size,
.revision-time {
  color: var(--text-3);
  font-size: 10.5px;
}

.revision-empty {
  font-size: 11.5px;
}

.editor-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.muted {
  color: var(--text-3);
}

.mono {
  font-family: var(--font-mono);
  font-size: 10.5px;
}

@media (max-width: 1023.98px) {
  .doc-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
