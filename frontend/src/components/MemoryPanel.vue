<script setup lang="ts">
import {onBeforeRouteLeave} from 'vue-router'
import {computed, onMounted, ref} from 'vue'
import {isAxiosError} from 'axios'
import request from '../api'
import {theme, setTheme} from '../theme'

const modes = [
  {id: 'system', label: '系统', path: 'M4 4h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6q0-2 2-2M12 17v4M8 21h8'},
  {id: 'dark', label: '暗色', path: 'M21 13A9 9 0 1 1 11 3a7.5 7.5 0 0 0 10 10Z'},
  {id: 'light', label: '亮色', path: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M5 19l1-1M18 6l1-1'},
] as const

const props = defineProps<{initialSettings?: Promise<boolean>}>()
defineEmits(['close'])
const dialog = ref<HTMLDialogElement>()
const enabled = ref<boolean>()
const updatingMemory = ref(false)
const settingsError = ref('')
const page = ref<'settings' | 'summary'>('settings')
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const saved = ref({text: '', revision: ''})
const draft = ref('')
const dirty = computed(() => saved.value.text !== draft.value)
const limit = computed(() => Math.max(32000, saved.value.text.length))

onBeforeRouteLeave(() => !dirty.value || window.confirm('放弃未保存的修改？'))

function leave(close = false) {
  if ((busy.value && !loading.value) || (dirty.value && !window.confirm('放弃未保存的修改？'))) return
  draft.value = saved.value.text
  error.value = ''
  if (close) dialog.value?.close()
  else page.value = 'settings'
}

async function toggle() {
  if (updatingMemory.value || enabled.value === undefined) return
  updatingMemory.value = true
  settingsError.value = ''
  try {
    enabled.value = (await request.put('/memories/settings', {enabled: !enabled.value})).data.enabled
  } catch {
    settingsError.value = '未能更新记忆设置，请重试。'
  } finally {
    updatingMemory.value = false
  }
}


async function sync(save = false) {
  if (busy.value) return
  if (save && !draft.value.trim() && !window.confirm('清空全部长期记忆？历史聊天仍会保留。')) return
  if (!save && dirty.value && !window.confirm('重新加载将放弃草稿，继续吗？')) return
  busy.value = true
  error.value = ''
  try {
    if (save) {
      saved.value = (await request.put('/memories/summary', {revision: saved.value.revision, text: draft.value})).data
    } else {
      loading.value = true
      saved.value = (await request.get('/memories/summary')).data
      page.value = 'summary'
    }
    draft.value = saved.value.text
  } catch (e) {
    error.value = isAxiosError(e) && e.response?.status === 409
      ? '记忆已在其他地方更新。请先复制草稿，再重新加载。' : '操作失败，请重试。'
  } finally {
    loading.value = false
    busy.value = false
  }
}

async function loadSettings(initial?: Promise<boolean>) {
  settingsError.value = ''
  try {
    enabled.value = initial ? await initial : (await request.get('/memories/settings')).data.enabled
  } catch {
    settingsError.value = '未能读取记忆设置。'
  }
}

onMounted(() => {
  dialog.value?.showModal()
  void loadSettings(props.initialSettings)
})
</script>

<template>
  <dialog ref="dialog" aria-labelledby="memory-title" @close="$emit('close')" @cancel.prevent="leave(true)">
    <header class="top">
      <button v-if="page === 'summary'" aria-label="返回" @click="leave()">‹</button>
      <h2 id="memory-title">{{ page === 'settings' ? '设置' : '记忆摘要' }}</h2>
      <button aria-label="关闭" @click="leave(true)">✕</button>
    </header>
    <p v-if="error" role="alert">{{ error }} <button @click="sync()">重新加载</button></p>
    <section v-if="page === 'settings'" class="settings">
      <fieldset>
        <legend>外观</legend>
        <div class="themes">
          <label v-for="mode in modes" :key="mode.id">
            <input type="radio" name="theme" :value="mode.id" :checked="theme === mode.id" @change="setTheme(mode.id)">
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none"
                 stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path :d="mode.path"/>
            </svg>
            {{ mode.label }}
          </label>
        </div>
      </fieldset>
      <header>
        <strong>长期记忆</strong>
        <span v-if="enabled === undefined">{{ settingsError ? '暂不可用' : '加载中…' }}</span>
        <button v-else role="switch" aria-label="长期记忆" :aria-checked="enabled" :disabled="updatingMemory" @click="toggle"><i/></button>
      </header>
      <p>开启后，助手可以记住你的偏好和项目背景，并在其他会话中参考过去的研究。</p>
      <button class="link" :disabled="busy" @click="sync()">
        <b>记忆摘要</b><small>{{ loading ? '正在读取…' : '查看和编辑' }}　›</small>
      </button>
      <p>关闭记忆会保留已有内容。你可以随时在摘要中编辑或删除。</p>
      <p v-if="settingsError" role="alert">{{ settingsError }}
        <button @click="enabled === undefined ? loadSettings() : toggle()">重试</button>
      </p>
    </section>

    <template v-else>
      <textarea v-model="draft" class="summary" aria-label="记忆摘要全文" :readonly="busy" :maxlength="limit"
                placeholder="直接写下希望助手记住的内容…" @keydown.ctrl.enter.prevent="dirty && sync(true)"
                @keydown.meta.enter.prevent="dirty && sync(true)"/>
      <footer>
        <small>{{ dirty ? '尚未保存' : '已同步' }} · {{ draft.length }} 字</small>
        <button :disabled="busy || !dirty" @click="draft = saved.text">撤销修改</button>
        <button class="save" :disabled="busy || !dirty" @click="sync(true)">{{ busy ? '保存中…' : '保存' }}</button>
      </footer>
    </template>
  </dialog>
</template>

<style scoped>
dialog { width: min(540px, 94vw); max-height: 85dvh; box-sizing: border-box; margin: auto; padding: 22px;
  border: 1px solid var(--border); border-radius: 18px; color: var(--text-1); background: var(--bg-raised); }
dialog[open] { display: flex; flex-direction: column; gap: 12px; }
dialog::backdrop { background: var(--mask); }
header, footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
footer { justify-content: flex-end; margin-top: 8px; }
h2 { margin: 0; font-size: 19px; }
p, small { color: var(--text-2); margin: 0; font-size: 13px; line-height: 1.65; }
section { overflow: auto; overscroll-behavior: contain; }


strong { display: block; margin: 9px 0 4px; }

input, textarea, button { font: inherit; font-size: 14px; border-radius: 9px; color: inherit; }
input, textarea { width: 100%; padding: 10px; box-sizing: border-box; border: 1px solid var(--border-strong); background: var(--bg); }
button { padding: 7px 12px; cursor: pointer; border: none; background: var(--bg-inset); }
button:hover { background: var(--bg-hover-strong); }
button:disabled { opacity: .5; cursor: default; }
.danger, [role=alert] { color: var(--danger-text); }
.save { color: var(--on-accent); background: var(--accent-brand); }
.top { border-bottom: 1px solid var(--border); padding-bottom: 14px; }
.top h2 { flex: 1; }
.top button { background: transparent; font-size: 16px; }
.top button:hover { background: var(--bg-hover); }
.top button[aria-label="返回"] { font-size: 24px; line-height: 1; }
fieldset { margin: 4px 0 20px; border: 0; border-bottom: 1px solid var(--border); padding: 0 0 20px; min-width: 0; }
legend { padding: 0; font-weight: 600; margin-bottom: 12px; }
.themes { display: flex; gap: 4px; padding: 4px; border-radius: 14px; background: var(--bg-sunken); }
.themes label {
  position: relative; display: flex; align-items: center; justify-content: center;
  flex: 1; gap: 7px; min-height: 42px; border-radius: 11px;
  color: var(--text-2); cursor: pointer; font-size: 14px;
}
.themes input { position: absolute; inset: 0; margin: 0; height: 100%; opacity: 0; cursor: pointer; }
.themes label:hover { color: var(--text-1); }
.themes label:has(:checked) {
  background: var(--bg-raised); color: var(--accent-brand); font-weight: 600;
  box-shadow: 0 1px 4px var(--shadow-color-2), inset 0 0 0 1px var(--border);
}
.themes label:has(:focus-visible) { outline: 2px solid var(--accent-brand); outline-offset: -2px; }
.settings p { margin: 8px 0 16px; font-size: 14px; }
.settings strong { margin: 0; }
.link { display: flex; align-items: center; justify-content: space-between; padding: 16px; width: 100%; font-size: 15px; }
[role=switch] { box-sizing: border-box; width: 44px; height: 26px; padding: 3px; border-radius: 18px; }
[role=switch] { background: var(--border-strong); }
[role=switch]:disabled { opacity: 1; }
[role=switch][aria-checked=true] { background: var(--accent-brand); }
i { display: block; width: 20px; height: 20px; background: var(--on-accent); border-radius: 50%; transition: transform .15s; }
[aria-checked=true] i { transform: translateX(18px); }
dialog:has(.summary) { width: min(680px, 94vw); }
.summary { min-height: 120px; height: 54dvh; resize: none; border: none; line-height: 1.85; font-size: 16px; padding: 8px; }
.summary:focus { outline: 2px solid var(--accent-ring); }
footer small { margin-right: auto; }
footer button { white-space: nowrap; }
</style>
