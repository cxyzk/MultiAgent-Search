<template>
  <button class="refresh-button" type="button" :disabled="disabled || state === 'loading'"
          :aria-busy="state === 'loading'" :data-state="state" @click="refresh">
    <svg v-if="state === 'success'" class="success-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d="m5 12 4.5 4.5L19 7"/>
    </svg>
    <svg v-else-if="state === 'error'" class="error-icon" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5h.01"/>
    </svg>
    <svg v-else :class="{spinning: state === 'loading'}" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M20 11a8 8 0 1 0-2.34 5.66M20 4v7h-7"/>
    </svg>
    <span class="labels" aria-live="polite">
      <span v-for="item in labels" :key="item.state" :class="{hidden: item.state !== state}"
            :aria-hidden="item.state !== state">{{ item.text }}</span>
    </span>
  </button>
</template>

<script setup lang="ts">
import {computed, onBeforeUnmount, ref} from 'vue'
import {t} from '../i18n'

const props = defineProps<{action: () => Promise<boolean>; disabled?: boolean}>()
type State = 'idle' | 'loading' | 'success' | 'error'
const state = ref<State>('idle')
let timer: number | undefined
let disposed = false

const labels = computed(() => [
  {state: 'idle', text: t('common.refresh')},
  {state: 'loading', text: t('common.refreshing')},
  {state: 'success', text: t('common.refreshed')},
  {state: 'error', text: t('common.refreshFailed')},
])

async function refresh() {
  if (props.disabled || state.value === 'loading') return
  window.clearTimeout(timer)
  state.value = 'loading'
  const started = Date.now()
  let ok = false
  try {
    ok = await props.action()
  } catch {
    ok = false
  }
  const remaining = 400 - (Date.now() - started)
  if (remaining > 0) await new Promise(resolve => window.setTimeout(resolve, remaining))
  if (disposed) return
  state.value = ok ? 'success' : 'error'
  timer = window.setTimeout(() => { state.value = 'idle' }, 1500)
}

onBeforeUnmount(() => {
  disposed = true
  window.clearTimeout(timer)
})
</script>

<style scoped>
.refresh-button {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 6px 12px;
  border: 0;
  border-radius: 20px;
  background: var(--bg-hover);
  color: var(--text-1);
  font: inherit;
  font-size: 13px;
  line-height: 1.5;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.15s ease, transform 0.15s ease;
}
.refresh-button:hover:not(:disabled) { background: var(--bg-hover-strong); }
.refresh-button:active:not(:disabled) { transform: scale(0.97); }
.refresh-button:disabled { cursor: default; opacity: .75; }
.refresh-button:focus-visible { outline: 2px solid var(--text-2); outline-offset: 2px; }
svg {
  width: 14px;
  height: 14px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.labels { display: grid; }
.labels > span { grid-area: 1 / 1; text-align: left; }
.labels > .hidden { visibility: hidden; }
.success-icon { color: var(--success-text); }
.error-icon { color: var(--danger-text); }
.spinning { animation: refresh-spin .7s linear infinite; }
@keyframes refresh-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .spinning { animation: none; }
  .refresh-button { transition: none; }
}
</style>
