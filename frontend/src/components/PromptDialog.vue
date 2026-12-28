<template>
  <Teleport to="body">
    <div v-if="open" class="dlg-mask" @click.self="$emit('cancel')">
      <form class="dlg" role="dialog" aria-modal="true" aria-labelledby="rename-heading"
            @submit.prevent="submit" @keydown.esc.stop="$emit('cancel')">
        <h3 id="rename-heading" class="dlg-title">{{ title }}</h3>
        <input
            ref="inputEl"
            v-model="value"
            class="dlg-input"
            :maxlength="limit"
            :aria-label="t('chat.renamePlaceholderAria')"
            aria-describedby="rename-count"
            autocomplete="off"
        />
        <div id="rename-count">{{ value.length }}/{{ limit }}</div>
        <div class="dlg-actions">
          <button type="button" @click="$emit('cancel')">{{ t('common.cancel') }}</button>
          <button type="submit" :disabled="!canSubmit">
            {{ confirmText || t('common.confirm') }}
          </button>
        </div>
      </form>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import {computed, nextTick, ref, watch} from 'vue'
import {t} from '../i18n'

const props = defineProps<{
  open: boolean
  title: string
  initial?: string
  confirmText?: string
}>()
const emit = defineEmits<{ confirm: [value: string]; cancel: [] }>()

const limit = 30
const value = ref('')
const canSubmit = computed(() => {
  const name = value.value.trim()
  return name.length > 0 && value.value.length <= limit && name !== props.initial?.trim()
})
const inputEl = ref<HTMLInputElement | null>(null)

watch(() => props.open, async (v) => {
  if (!v) return
  value.value = props.initial ?? ''      // ★ 每次打开都重置（否则会带着上次的输入）
  await nextTick()                        // ★ 等 v-if 把 DOM 挂上
  inputEl.value?.focus()
})

function submit() {
  if (canSubmit.value) emit('confirm', value.value.trim())
}
</script>

<style scoped>
.dlg-mask {
  background: color-mix(in srgb, var(--mask) 76%, transparent);
}
.dlg {
  width: 512px;
  max-height: calc(100dvh - 32px);
  overflow-y: auto;
  padding: 24px 24px 16px;
  border-radius: 32px;
  box-shadow: 0 6px 22px var(--shadow-color-2);
}
.dlg-title {
  margin: 0 0 40px;
  font-size: 20px;
  font-weight: 600;
  line-height: 28px;
}
.dlg-input {
  height: 48px;
  margin: 0;
  padding: 0 16px;
  border-radius: 16px;
  font: inherit;
  font-size: 16px;
  color: var(--text-1);
  background: transparent;
}
.dlg-input:focus {
  border-color: var(--text-2);
  box-shadow: none;
}
#rename-count {
  margin: 9px 12px 18px;
  color: var(--text-2);
  font-size: 13px;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.dlg-actions { margin-right: -8px; }
button {
  padding: 0 13px;
  min-height: 36px;
  border: 0;
  border-radius: 99px;
  background: transparent;
  color: var(--text-1);
  font: inherit;
  font-size: 15px;
  cursor: pointer;
}
button[type="submit"] {
  background: var(--text-1);
  color: var(--bg-raised);
}
button:disabled {
  background: var(--bg-active);
  color: var(--text-2);
  cursor: not-allowed;
}
@media (hover: hover) {
  button[type="button"]:hover { background: var(--bg-hover); }
  button[type="submit"]:enabled:hover { opacity: .85; }
}
@media (max-width: 540px) {
  .dlg { padding: 21px 20px 14px; border-radius: 26px; }
  .dlg-title { font-size: 18px; margin-bottom: 28px; }
  button { min-height: 42px; }
}
</style>
