<template>
  <dialog ref="dialog" aria-labelledby="confirm-title" :aria-describedby="message ? 'confirm-message' : undefined"
          @cancel.prevent="$emit('cancel')" @click.self="$emit('cancel')">
    <div class="content">
      <h3 id="confirm-title">{{ title }}</h3>
      <p v-if="message" id="confirm-message">{{ message }}</p>
      <div class="dlg-actions">
        <button type="button" autofocus @click="$emit('cancel')">{{ t('common.cancel') }}</button>
        <button type="button" @click="$emit('confirm')">{{ confirmText || t('common.confirm') }}</button>
      </div>
    </div>
  </dialog>
</template>

<script setup lang="ts">
import {ref, watchPostEffect} from 'vue'
import {t} from '../i18n'

const props = defineProps<{
  open: boolean
  title: string
  message?: string
  confirmText?: string
}>()
defineEmits<{ confirm: []; cancel: [] }>()

const dialog = ref<HTMLDialogElement | null>(null)
watchPostEffect(() => {
  if (props.open) dialog.value?.showModal()
  else dialog.value?.close()
})
</script>

<style scoped>
dialog {
  width: 600px;
  max-width: calc(100vw - 32px);
  max-height: calc(100dvh - 32px);
  padding: 0;
  border: 0;
  border-radius: 32px;
  background: var(--bg-raised);
  color: var(--text-1);
  box-shadow: 0 6px 22px var(--shadow-color-2);
  overscroll-behavior: contain;
}
dialog::backdrop {
  background: color-mix(in srgb, var(--mask) 76%, transparent);
}
.content { padding: 24px 24px 16px; }
h3 { margin: 0; font-size: 20px; font-weight: 500; line-height: 28px; }
p { margin: 18px 0 0; font-size: 15px; line-height: 24px; white-space: pre-line; overflow-wrap: anywhere; }
.dlg-actions { margin: 18px -8px 0 0; }
button {
  padding: 0 12px;
  min-height: 36px;
  border: 0;
  border-radius: 99px;
  background: color-mix(in srgb, currentColor 6%, var(--bg-raised));
  color: inherit;
  font: inherit;
  font-size: 15px;
  cursor: pointer;
}
button:focus-visible { outline: 2px solid var(--text-2); outline-offset: 2px; }
@media (hover: hover) {
  button:hover { background: color-mix(in srgb, currentColor 12%, var(--bg-raised)); }
}
button:active { background: color-mix(in srgb, currentColor 18%, var(--bg-raised)); }
@media (max-width: 540px) {
  dialog { border-radius: 26px; }
  .content { padding: 21px 20px 14px; }
  h3 { font-size: 18px; }
  button { min-height: 44px; padding-inline: 16px; }
}
</style>
