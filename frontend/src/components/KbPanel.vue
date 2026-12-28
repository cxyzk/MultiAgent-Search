<template>
  <div class="kb-panel">
    <!-- 上传区 -->
    <section class="kb-section">
      <div class="kb-tabs">
        <button :class="{ on: tab === 'file' }" @click="tab = 'file'">{{ t('kb.tab.file') }}</button>
        <button :class="{ on: tab === 'text' }" @click="tab = 'text'">{{ t('kb.tab.text') }}</button>
      </div>

      <template v-if="tab === 'file'">
        <label class="kb-drop" :class="{ busy: uploading }" @dragover.prevent @drop.prevent="onDrop">
          <input type="file" accept=".txt,.md,.pdf,.html,.htm" class="kb-file" :disabled="uploading" @change="onPickFile"/>
          <span class="drop-main">{{ uploading ? t('kb.uploading') : t('kb.dropHint') }}</span>
          <span class="drop-hint">{{ t('kb.dropFormats') }}</span>
        </label>
      </template>

      <template v-else>
        <input v-model="textTitle" class="kb-input" :placeholder="t('kb.titlePlaceholder')"/>
        <textarea v-model="textBody" class="kb-textarea" rows="5" :placeholder="t('kb.bodyPlaceholder')"></textarea>
        <button class="btn kb-submit" :disabled="!textBody.trim() || uploading" @click="onUploadText">
          {{ uploading ? t('kb.ingesting') : t('kb.ingest') }}
        </button>
      </template>

      <p v-if="error" class="kb-error" role="alert">{{ error }}</p>
      <p v-else-if="notice" class="kb-note" role="status">{{ notice }}</p>
    </section>

    <!-- 检索调试 -->
    <section class="kb-section">
      <h3>{{ t('kb.searchTitle') }}</h3>
      <div class="kb-search">
        <input
            v-model="q" class="kb-input" :aria-label="t('kb.searchTitle')" :placeholder="t('kb.searchPlaceholder')"
            @keydown.enter="onSearch"
        />
        <button class="btn ghost" :disabled="!q.trim()" @click="onSearch">{{ t('kb.searchBtn') }}</button>
      </div>
      <ul v-if="hits.length" class="kb-hits">
        <li v-for="h in hits" :key="h.chunk_id">
          <div class="hit-meta">《{{ h.title }}》 · score {{ h.score }}</div>
          <div class="hit-text">{{ h.content }}</div>
        </li>
      </ul>
      <p v-else-if="searched" class="kb-empty">{{ t('kb.noHits') }}</p>
    </section>

    <!-- 文档列表 -->
    <section class="kb-section kb-list-section">
      <div class="kb-list-head">
        <span>{{ t('kb.docCount', { n: docs.length }) }}</span>
        <RefreshButton :action="load" :disabled="loadingDocs"/>
      </div>
      <p v-if="listError" class="kb-error kb-list-error" role="alert">{{ listError }}</p>
      <p v-else-if="!docs.length && !error" class="kb-empty">{{ t('kb.emptyDocs') }}</p>
      <ul class="kb-docs">
        <li v-for="d in docs" :key="d.id">
          <div class="doc-row">
            <button type="button" class="doc-main" :aria-expanded="detail?.id === d.id" @click="toggleDetail(d.id)">
              <span class="doc-title">{{ d.title }}</span>
              <span class="doc-meta">
                <span class="doc-type">{{ typeLabel(d.source) }}</span>
                {{ t('kb.chunks', { n: d.chunk_count }) }} · {{ formatCreatedAt(d.created_at) }}
              </span>
            </button>
            <button class="doc-del" :aria-label="t('kb.deleteDocAria', { title: d.title })" :title="t('kb.deleteDocTitle')" @click="onDelete(d)">
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
                   stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M4 7h16"/>
                <path d="M10 4h4"/>
                <path d="M6 7l1 13h10l1-13"/>
                <path d="M10 11v6M14 11v6"/>
              </svg>
            </button>
          </div>
          <ul v-if="detail?.id === d.id" class="doc-chunks">
            <li v-for="c in detail.chunks" :key="c.seq">
              <span class="seq">#{{ c.seq }}</span>{{ c.content }}
            </li>
          </ul>
        </li>
      </ul>
    </section>

    <dialog ref="confirmDelete" class="dlg" aria-labelledby="kb-delete-title" @keydown.esc.stop>
      <h3 class="dlg-title" id="kb-delete-title">{{ t('kb.deleteDocTitle') }}</h3>
      <p class="dlg-msg">{{ t('kb.deleteDocMsg', { title: pendingDelete?.title ?? '' }) }}</p>
      <div class="dlg-actions">
        <button class="btn ghost" autofocus @click="confirmDelete?.close()">{{ t('common.cancel') }}</button>
        <button class="btn danger" @click="onDeleteConfirm">{{ t('common.delete') }}</button>
      </div>
    </dialog>
  </div>
</template>

<script setup lang="ts">
import {onMounted, ref} from 'vue'
import {
  fetchDocuments, fetchDocument, deleteDocument, uploadFile, uploadText, searchKb,
} from '../api'
import type {KbDocumentItem, KbDocumentDetail, KbHit} from '../api'
import {locale, t} from '../i18n'
import RefreshButton from './RefreshButton.vue'

function formatCreatedAt(value: string): string {
  const date = new Date(value.replace(' ', 'T'))
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale.value, {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).format(date)
}

const tab = ref<'file' | 'text'>('file')
const docs = ref<KbDocumentItem[]>([])
const detail = ref<KbDocumentDetail | null>(null)
const hits = ref<KbHit[]>([])
const q = ref('')
const searched = ref(false)
const textTitle = ref('')
const textBody = ref('')
const uploading = ref(false)
const error = ref('')
const notice = ref('')
const confirmDelete = ref<HTMLDialogElement>()
const pendingDelete = ref<KbDocumentItem>()

const loadingDocs = ref(false)
const listError = ref('')
let loadSequence = 0

async function load(): Promise<boolean> {
  const current = ++loadSequence
  loadingDocs.value = true
  try {
    const result = await fetchDocuments()
    if (current !== loadSequence) return false
    docs.value = result
    listError.value = ''
    error.value = ''
    return true
  } catch {
    if (current === loadSequence) listError.value = t('kb.loadListFailed')
    return false
  } finally {
    if (current === loadSequence) loadingDocs.value = false
  }
}

onMounted(load)

async function onPickFile(ev: Event): Promise<void> {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''          // ★ 立即清空：否则选同一个文件不触发 change
  if (file) await uploadOne(file)
}

async function onDrop(ev: DragEvent): Promise<void> {
  const file = ev.dataTransfer?.files?.[0]
  if (file) await uploadOne(file)
}

async function uploadOne(file: File): Promise<void> {
  if (uploading.value) return
  notice.value = ''
  uploading.value = true
  error.value = ''
  try {
    await uploadFile(file)
    await load()
    notice.value = t('kb.fileIngested')
  } catch (e: any) {
    // 后端 413 / 400 的 detail 在 e.response.data.detail
    error.value = e?.response?.data?.detail ?? t('kb.uploadFailed')
  } finally {
    uploading.value = false
  }
}

/** 从 source 文件名推断类型标签（粘贴文本没有 source） */
function typeLabel(source: string | null): string {
  if (!source) return t('kb.typeText')
  const ext = source.slice(source.lastIndexOf('.') + 1).toLowerCase()
  const labels: Record<string, string> = {
    md: 'MD', markdown: 'MD', txt: 'TXT', pdf: 'PDF', html: 'HTML', htm: 'HTML',
  }
  return labels[ext] ?? 'FILE'
}

async function onUploadText(): Promise<void> {
  notice.value = ''
  uploading.value = true
  error.value = ''
  try {
    await uploadText(textBody.value, textTitle.value || undefined)
    textBody.value = ''
    textTitle.value = ''
    await load()
    notice.value = t('kb.textIngested')
  } catch (e: any) {
    error.value = e?.response?.data?.detail ?? t('kb.ingestFailed')
  } finally {
    uploading.value = false
  }
}

async function toggleDetail(id: string): Promise<void> {
  if (detail.value?.id === id) {
    detail.value = null;
    return
  }
  try {
    detail.value = await fetchDocument(id)
  } catch (e) {
    error.value = t('kb.loadDetailFailed')
  }
}

// 点删除按钮：只打开确认弹窗，不动数据
function onDelete(d: KbDocumentItem): void {
  pendingDelete.value = d
  confirmDelete.value?.showModal()
}

// 弹窗里点"删除"才真正执行
async function onDeleteConfirm(): Promise<void> {
  const d = pendingDelete.value
  confirmDelete.value?.close()
  pendingDelete.value = undefined
  if (!d) return
  try {
    await deleteDocument(d.id)
    if (detail.value?.id === d.id) detail.value = null
    await load()
    hits.value = hits.value.filter(hit => hit.document_id !== d.id)
    notice.value = t('kb.docDeleted')
  } catch (e) {
    error.value = t('kb.deleteFailed')
  }
}

async function onSearch(): Promise<void> {
  if (!q.value.trim()) return
  error.value = ''
  notice.value = ''
  try {
    hits.value = (await searchKb(q.value, 5)).hits
    searched.value = true
  } catch (e) {
    error.value = t('kb.searchFailed')
  }
}
</script>

<style scoped>
.kb-panel {
  min-width: 0;
  overflow-wrap: anywhere;
}

.dlg {
  border: 0;
  margin: auto;
}

.dlg::backdrop {
  background: var(--mask);
}

.kb-section:first-child {
  border: 0;
  padding-top: 0;
}

.kb-section h3 {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 550;
}

.kb-panel button:focus-visible {
  outline: 2px solid var(--text-2);
  outline-offset: 2px;
}

.kb-file {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
}

.kb-section {
  border-top: 1px solid var(--border-subtle);
  padding: 14px 0;
}

.kb-tabs {
  display: flex;
  gap: 6px;
  margin-bottom: 10px;
}

.kb-tabs button {
  padding: 5px 12px;
  border: 1px solid var(--border-strong);
  border-radius: 99px;
  background: transparent;
  font-size: 13px;
  color: var(--text-2);
  cursor: pointer;
}

.kb-tabs button.on {
  background: var(--bg-active);
  border-color: transparent;
  color: var(--text-1);
}

.kb-submit {
  border-radius: 99px;
  background: var(--text-1);
  color: var(--bg-raised);
}

.kb-submit:disabled {
  background: var(--bg-active);
  color: var(--text-2);
  opacity: 1;
}

.kb-drop {
  display: flex;
  flex-direction: column;     /* 主文案 + 格式提示分两行 */
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 92px;
  border: 1px solid var(--border-strong);
  border-radius: 16px;
  color: var(--text-1);
  font-size: 13px;
  cursor: pointer;
  transition: 0.15s;
}

.drop-hint {
  font-size: 12px;
  color: var(--text-2);
}

@media (hover: hover) {
  .kb-drop:hover { border-color: var(--text-2); }
  .kb-tabs button:not(.on):hover { background: var(--bg-hover); }
  .kb-submit:enabled:hover { opacity: .85; }
}

.kb-drop.busy {
  opacity: 0.6;
  cursor: progress;
}

.kb-input, .kb-textarea {
  width: 100%;
  padding: 8px 12px;
  margin-bottom: 8px;
  border: 1px solid var(--border-strong);
  border-radius: 16px;
  background: transparent;
  color: var(--text-1);
  font-size: 13px;
  font-family: inherit;
  outline: none;
}

.kb-drop:focus-within, .kb-input:focus, .kb-textarea:focus {
  border-color: var(--text-2);
  box-shadow: none;
}

.kb-textarea {
  resize: vertical;
}

.kb-error {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--danger-text);
}

.kb-search {
  display: flex;
  gap: 8px;
}

.kb-search button {
  flex: none;
}

.kb-search .kb-input {
  min-width: 0;
  margin-bottom: 0;
}

.kb-hits {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
}

.kb-hits li {
  padding: 8px 10px;
  margin-bottom: 6px;
  background: var(--bg-sunken);
  border-radius: 8px;
}

.hit-meta {
  font-size: 12px;
  color: var(--text-2);
  margin-bottom: 3px;
}

.hit-text {
  font-size: 13px;
  line-height: 1.6;
  /* 颜色继承全局 body 的 #0f1115 */
  white-space: pre-wrap;
}

.kb-note,
.kb-empty {
  margin: 10px 0 0;
  font-size: 13px;
  color: var(--text-2);
}

.kb-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  color: var(--text-2);
}

.kb-list-error {
  margin-bottom: 8px;
}

.kb-docs {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
}

.kb-docs > li {
  margin-bottom: 6px;
}

.doc-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-radius: 9px;
}

.doc-row:hover {
  background: var(--bg-inset);
}

.doc-main {
  text-align: left;
  color: inherit;
  background: none;
  padding: 0;
  border: 0;
  font: inherit;
  flex: 1;
  min-width: 0;
  cursor: pointer;
}

.doc-title, .doc-meta {
  display: block;
}

.doc-title {
  font-size: 14px;
  /* 颜色继承全局 body 的 #0f1115 */
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-meta {
  font-size: 12px;
  color: var(--text-2);
  margin-top: 2px;
}

.doc-type {
  display: inline-block;
  padding: 0 5px;
  margin-right: 4px;
  border-radius: 4px;
  background: var(--bg-hover);
  color: var(--text-2);
  font-size: 11px;
  line-height: 16px;
  vertical-align: 1px;
}

.doc-del {
  flex-shrink: 0;
  width: 28px;                 /* 触摸区域比图标大一圈，手机上也好点 */
  height: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.doc-del:hover {
  background: var(--danger-wash);
  color: var(--danger);
}

.doc-chunks {
  list-style: none;
  margin: 4px 0 8px;
  padding: 0 10px;
}

.doc-chunks li {
  font-size: 12px;
  line-height: 1.6;
  /* 颜色继承全局 body 的 #0f1115 */
  padding: 6px 8px;
  margin-bottom: 4px;
  background: var(--bg-sunken);
  border-radius: 7px;
  white-space: pre-wrap;
}

.seq {
  color: var(--text-2);
  margin-right: 6px;
  font-family: Consolas, monospace;
}
</style>
