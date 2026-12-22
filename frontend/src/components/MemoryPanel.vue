<script setup lang="ts">
import {onBeforeRouteLeave} from 'vue-router'
import {computed, nextTick, onBeforeUnmount, onMounted, ref} from 'vue'
import {isAxiosError} from 'axios'
import request from '../api'

const emit = defineEmits<{close: []}>()
const dialog = ref<HTMLDialogElement>()
const editor = ref<HTMLTextAreaElement>()
const editing = ref(false)
const busy = ref(false)
const loading = ref(false)
const error = ref('')
type Summary = {text: string; revision: string; updated_at?: string | null}
const saved = ref<Summary>({text: '', revision: ''})
const draft = ref('')
const dirty = computed(() => saved.value.text !== draft.value)
const limit = computed(() => Math.max(32000, saved.value.text.length))

// 摘要既可以是自由文本，也可以包含服务端生成的分组标题。
const sections = computed(() => saved.value.text.split(/\n{2,}/).filter(Boolean).map(block => {
  const [first, ...lines] = block.split('\n')
  const heading = first.match(/^#{1,4}\s+(.+)$/)?.[1]
  if (heading || (lines.length && ['交流偏好', '关于你', '项目背景', '概览'].includes(first))) {
    return {title: heading ?? first, content: lines.join('\n')}
  }
  return {title: '', content: block}
}))
const updated = computed(() => {
  if (!saved.value.updated_at) return ''
  const date = new Date(saved.value.updated_at)
  const minutes = Math.floor((Date.now() - date.getTime()) / 60000)
  if (minutes < 1) return '刚刚更新'
  if (minutes < 60) return '更新于 ' + minutes + ' 分钟前'
  if (minutes < 1440) return '更新于 ' + Math.floor(minutes / 60) + ' 小时前'
  return '更新于 ' + date.toLocaleDateString('zh-CN')
})

async function edit() {
  editing.value = true
  await nextTick()
  editor.value?.focus()
}

function cancelEdit() {
  if (!canLeave()) return
  draft.value = saved.value.text
  editing.value = false
  error.value = ''
}

function canLeave() {
  if (busy.value && !loading.value) return false
  return !dirty.value || window.confirm('放弃未保存的修改？')
}

onBeforeRouteLeave(canLeave)

async function sync(save = false) {
  if (busy.value) return
  if (save && !draft.value.trim() && !window.confirm('清空全部长期记忆？历史聊天仍会保留。')) return
  if (!save && dirty.value && !window.confirm('重新加载将放弃草稿，继续吗？')) return
  busy.value = true
  error.value = ''
  try {
    if (save) {
      saved.value = (await request.put<Summary>('/memories/summary', {revision: saved.value.revision, text: draft.value})).data
    } else {
      loading.value = true
      saved.value = (await request.get<Summary>('/memories/summary')).data
    }
    draft.value = saved.value.text
    editing.value = false
  } catch (e) {
    error.value = isAxiosError(e) && e.response?.status === 409
      ? '记忆已在其他地方更新。请先复制草稿，再重新加载。' : '操作失败，请重试。'
  } finally {
    loading.value = false
    busy.value = false
  }
}

onMounted(() => {
  dialog.value?.showModal()
  void sync()
})
onBeforeUnmount(() => dialog.value?.close())
</script>

<template>
  <dialog ref="dialog" aria-labelledby="summary-title" @cancel.prevent.stop="emit('close')">
    <header>
      <h2 id="summary-title">记忆摘要</h2>
      <small v-if="updated">{{ updated }}</small>
      <button v-if="!editing && saved.revision" :disabled="busy" @click="edit">编辑</button>
      <button class="close" aria-label="关闭记忆摘要" @click="emit('close')">
        <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
          <path d="m5 5 14 14M19 5 5 19" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>
        </svg>
      </button>
    </header>
    <div v-if="error" role="alert">{{ error }} <button :disabled="busy" @click="sync()">重新加载</button></div>
    <template v-if="editing">
      <textarea ref="editor" v-model="draft" aria-label="记忆摘要全文" :readonly="busy" :maxlength="limit"
                placeholder="写下希望助手记住的内容…"
                @keydown.ctrl.enter.prevent="dirty && sync(true)" @keydown.meta.enter.prevent="dirty && sync(true)"/>
      <footer>
        <small>{{ dirty ? '尚未保存 · ' : '' }}{{ draft.length }} 字</small>
        <button :disabled="busy" @click="cancelEdit">取消</button>
        <button class="save" :disabled="busy || !dirty" @click="sync(true)">
          {{ busy && !loading ? '保存中…' : '保存' }}
        </button>
      </footer>
    </template>
    <article v-else tabindex="0" aria-label="已保存的记忆" :aria-busy="loading">
      <p v-if="loading" role="status">正在读取记忆…</p>
      <template v-else-if="saved.text">
        <section v-for="(section, index) in sections" :key="index">
          <h3 v-if="section.title || index === 0">{{ section.title || '概览' }}</h3>
          <p>{{ section.content }}</p>
        </section>
      </template>
      <p v-else-if="!error">还没有保存的记忆。点击「编辑」添加你的偏好或项目背景。</p>
    </article>
  </dialog>
</template>

<style scoped>
dialog {
  --space: 22px;
  position: fixed; inset: 0; margin: auto; padding: 0;
  width: min(680px, 92vw); height: min(640px, 84dvh); max-width: none; max-height: none;
  overflow: hidden; border: 1px solid var(--border); border-radius: 18px;
  background: var(--bg-raised); color: var(--text-1); box-shadow: 0 12px 36px var(--shadow-color-2);
  font: inherit; font-size: 14px; line-height: 1.65;
}
dialog[open] { display: flex; flex-direction: column; }
dialog::backdrop { background: color-mix(in srgb, var(--mask) 58%, transparent); }
header, footer {
  display: flex; align-items: center; gap: 10px; flex: none;
  padding: 12px var(--space); border-bottom: 1px solid var(--border);
}
h2, h3, p { margin: 0; }
h2 { font-size: 16px; font-weight: 550; white-space: nowrap; }
h3 { font-size: 15px; margin-bottom: 5px; }
small { font-size: 12px; color: var(--text-2); }
header small { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
header button:first-of-type { margin-left: auto; }
article, textarea {
  flex: 1; min-height: 0; overflow: auto; overscroll-behavior: contain;
  padding: 18px var(--space); overflow-wrap: anywhere; scrollbar-width: thin;
}
article:focus-visible, textarea:focus-visible { outline: 2px solid var(--accent-ring); outline-offset: -2px; }
section + section { margin-top: 18px; }
section p { white-space: pre-wrap; }
textarea { width: 100%; resize: none; font: inherit; background: transparent; color: inherit; border: none; }
footer { border-top: 1px solid var(--border); border-bottom: 0; flex-wrap: wrap; }
footer small { margin-right: auto; }
button {
  flex: none; font: inherit; font-size: 13px; color: inherit; background: var(--bg-hover);
  padding: 6px 13px; border: 0; border-radius: 20px; cursor: pointer;
}
.close { display: grid; place-items: center; background: none; padding: 7px; }
button:hover { background: var(--bg-hover-strong); }
button:disabled { opacity: .5; cursor: default; }
.save { color: var(--on-accent); background: var(--accent-brand); }
.save:enabled:hover { background: var(--accent-hover); }
[role=alert] { padding: 12px var(--space); color: var(--danger-text); font-size: 13px; }
@media (max-width: 768px), (max-height: 500px) and (pointer: coarse) {
  dialog {
    --space: 15px;
    top: var(--chat-top, 0px); bottom: auto; margin: 0; width: 100%;
    height: var(--chat-height, 100dvh); border: 0; border-radius: 0;
    padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
  }
  header, footer { gap: 5px; padding-block: 9px; }
  button { min-height: 40px; }
  .close { width: 40px; }
  textarea { font-size: 16px; } /* 防止 iOS 聚焦时自动放大。 */
}
</style>
