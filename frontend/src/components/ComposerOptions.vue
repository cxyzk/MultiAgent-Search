<script setup lang="ts">
import {computed, nextTick, onUnmounted, ref} from 'vue'
import {hapticTap} from '../utils/haptic'
import ThinkingIcon from './ThinkingIcon.vue'
import SearchIcon from './SearchIcon.vue'
import {t} from '../i18n'

const deepThink = defineModel<boolean>('deepThink', {required: true})
const preferWebSearch = defineModel<boolean>('preferWebSearch', {required: true})
const root = ref<HTMLElement>()
const toolsButton = ref<HTMLButtonElement>()
const panel = ref<HTMLElement>()
const open = ref<'tools' | 'mode' | null>(null)
const availableHeight = ref(0)
let trigger: HTMLButtonElement | null = null

const options = computed(() => open.value === 'tools'
  ? [{id: 'search', title: t('composer.webSearch'), detail: t('composer.webSearchDesc'), checked: preferWebSearch.value}]
  : [
    {id: 'deep', title: t('composer.mode.deep'), detail: t('composer.mode.deepDesc'), checked: deepThink.value},
    {id: 'fast', title: t('composer.mode.fast'), detail: t('composer.mode.fastDesc'), checked: !deepThink.value},
  ])

function measure() {
  if (root.value) availableHeight.value = root.value.getBoundingClientRect().top - 16
}

function outside(event: Event) {
  if (!root.value?.contains(event.target as Node)) close()
}

function editingMessage() {
  const input = document.activeElement
  return input instanceof HTMLTextAreaElement && input.form === root.value?.closest('form')
}

// 触屏浏览器还可能在轻触后派发 mousedown，避免按钮接管输入焦点。
function keepInputFocus(event: MouseEvent) {
  if (editingMessage() && event.button === 0) event.preventDefault()
}

function close(restoreFocus = false) {
  open.value = null
  document.removeEventListener('pointerdown', outside, true)
  document.removeEventListener('focusin', outside)
  document.removeEventListener('input', outside)
  document.removeEventListener('keydown', onEditingKey)
  window.removeEventListener('resize', measure)
  if (restoreFocus && !editingMessage()) trigger?.focus({preventScroll: true})
}

function onEditingKey(event: KeyboardEvent) {
  if (editingMessage() && !event.isComposing && ['Escape', 'Enter'].includes(event.key)) close()
}

onUnmounted(close)

async function toggle(menu: 'tools' | 'mode', event: MouseEvent) {
  if (open.value === menu) return close(true)
  trigger = event.currentTarget as HTMLButtonElement
  measure()
  open.value = menu
  document.addEventListener('pointerdown', outside, true)
  document.addEventListener('focusin', outside)
  document.addEventListener('input', outside)
  document.addEventListener('keydown', onEditingKey)
  window.addEventListener('resize', measure)
  if (editingMessage()) return
  await nextTick()
  const selected = panel.value?.querySelector<HTMLButtonElement>('[aria-pressed="true"], [role="switch"]')
  selected?.focus({preventScroll: true})
}

function choose(id: string) {
  if (id === 'search') preferWebSearch.value = !preferWebSearch.value
  else deepThink.value = id === 'deep'
  hapticTap()
  close(true)
}

function clearSearchPreference() {
  preferWebSearch.value = false
  close()
  if (!editingMessage()) toolsButton.value?.focus({preventScroll: true})
  hapticTap()
}
</script>

<template>
  <div ref="root" class="options" @keydown.esc.stop="close(true)"
       @pointerdown="keepInputFocus" @mousedown="keepInputFocus">
    <button ref="toolsButton" type="button" class="trigger"
            :aria-expanded="open === 'tools'" :aria-label="t('composer.tools')" :title="t('composer.tools')"
            @click="toggle('tools', $event)">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M3 7h2m7 0h9M3 17h9m7 0h2"/>
        <circle cx="8.5" cy="7" r="3.5"/><circle cx="15.5" cy="17" r="3.5"/>
      </svg>
      <span v-if="!preferWebSearch">{{ t('composer.tools') }}</span>
    </button>
    <div v-if="preferWebSearch" class="search-chip">
      <SearchIcon aria-hidden="true"/>
      {{ t('composer.webSearch') }}
      <button type="button" :aria-label="t('composer.resetSearch')" :title="t('composer.resetSearch')" @click="clearSearchPreference">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 5 14 14M19 5 5 19"/></svg>
      </button>
    </div>
    <button type="button" class="trigger mode-button" :aria-expanded="open === 'mode'"
            :aria-label="deepThink ? t('composer.mode.deepAria') : t('composer.mode.fastAria')"
            :title="deepThink ? t('composer.mode.deep') : t('composer.mode.fast')"
            @click="toggle('mode', $event)">
      <ThinkingIcon v-if="deepThink" aria-hidden="true"/>
      <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2 4 14h7l-.5 8L20 10h-7Z"/></svg>
      <span>{{ deepThink ? t('composer.mode.deep') : t('composer.mode.fast') }}</span>
    </button>

    <div v-if="open" ref="panel" class="panel" :class="open" role="group"
         :aria-label="open === 'mode' ? t('composer.mode') : t('composer.tools')"
         :style="{maxHeight: availableHeight + 'px'}">
      <div v-if="open === 'mode'" class="hint">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>
        </svg>
        {{ t('composer.mode.hint') }}
      </div>
      <button v-for="item in options" :key="item.id" type="button" class="choice"
              :role="item.id === 'search' ? 'switch' : undefined"
              :aria-checked="item.id === 'search' ? item.checked : undefined"
              :aria-pressed="item.id === 'search' ? undefined : item.checked"
              @click="choose(item.id)">
        <SearchIcon v-if="item.id === 'search'" aria-hidden="true"/>
        <ThinkingIcon v-else-if="item.id === 'deep'" aria-hidden="true"/>
        <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2 4 14h7l-.5 8L20 10h-7Z"/></svg>
        <span><strong>{{ item.title }}</strong>{{ item.detail }}</span>
        <svg v-if="item.checked && item.id !== 'search'" class="check" viewBox="0 0 24 24" aria-hidden="true">
          <path d="m6 12 4 4 8-8"/>
        </svg>
      </button>
    </div>
  </div>
</template>

<style scoped>
.options {
  position: relative;
  display: flex;
  flex: 1;
  container-type: inline-size;
  align-items: center;
  gap: 5px;
}
button, .hint {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--text-1);
  font: inherit;
  font-size: 15px;
  line-height: 1.45;
  text-align: left;
}
button {
  background: transparent;
  border: 0;
  cursor: pointer;
  touch-action: manipulation;
}
.options svg {
  flex: none;
  width: 18px;
  height: 18px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.trigger, .search-chip {
  font-size: 14px;
  white-space: nowrap;
  padding: 0 13px;
  height: 34px;
  gap: 8px;
  font-weight: 600;
  border-radius: 99px;
}
.trigger[aria-expanded=true], .choice[aria-pressed=true], .choice[aria-checked=true], .search-chip {
  background: var(--composer-menu-hover);
}
.mode-button { margin-left: auto; }
.trigger {
  flex: none;
  padding-inline: 10px;
}
.search-chip {
  display: flex;
  align-items: center;
  padding-right: 4px;
  gap: 6px;
  color: var(--text-1);
}
.search-chip button {
  border-radius: 50%;
  padding: 6px;
}
@media (max-width: 768px) {
  .trigger > span { display: none; }
  /* 输入框两侧的圆形按钮 */
  .options .trigger {
    width: 36px;
    height: 36px;
    padding: 0;
    justify-content: center;
    border-radius: 50%;
  }
  .options .trigger > svg {
    width: 20px;
    height: 20px;
  }
  .options .trigger:first-child { margin-left: -8px; }
}
@container (max-width: 280px) {
  .trigger > span { display: none; }
  .search-chip {
    font-size: 14px;
    gap: 4px;
    padding-inline: 6px;
  }
  .search-chip { padding-right: 0; }
}
.panel {
  position: absolute;
  bottom: calc(100% + 6px);
  z-index: 5;
  box-sizing: border-box;
  overflow-y: auto;
  max-width: calc(100% + 46px);
  background: var(--bg-raised);
  box-shadow: 0 4px 12px var(--shadow-color-2), 0 16px 40px var(--shadow-color-2);
  border: 1px solid var(--border-subtle);
  width: 236px;
  border-radius: 24px;
  padding: 7px;
}
.tools { left: 0; }
.mode { right: clamp(-46px, 100% - 236px, 0px); }
.hint, .choice {
  width: 100%;
  box-sizing: border-box;
  border-radius: 16px;
  padding: 6px 12px;
}
.choice {
  min-height: 52px;
  font-size: 14px;
  line-height: 20px;
  gap: 11px;
}
.choice > svg:first-child { width: 17px; height: 17px; stroke-width: 1.5; }
.hint {
  gap: 8px;
  color: var(--text-2);
  background: var(--bg-sunken);
  border: 1px solid var(--border-subtle);
  font-size: 12px;
}
.mode .choice { margin-top: 5px; }
strong { display: block; }
.options .check {
  margin-left: auto;
  width: 18px;
  height: 18px;
  background: var(--accent-hover);
  color: var(--on-accent);
  border-radius: 50%;
  stroke-width: 2;
}
@media (max-width: 768px) {
  .panel {
    bottom: calc(100% + 4px);
    width: 216px;
    padding: 6px;
    border: 0;
    border-radius: 20px;
    box-shadow: 0 4px 18px var(--shadow-color-2);
  }
  .tools { left: -11px; }
  .mode { right: clamp(-46px, 100% - 216px, 0px); }
  .mode .hint {
    gap: 8px;
    padding: 7px 10px;
    border-radius: 14px;
    font-size: 12px;
    line-height: 17px;
  }
  .mode .choice { margin-top: 3px; }
  .panel .choice {
    gap: 10px;
    padding: 7px 10px;
    border-radius: 15px;
    font-size: 13px;
    line-height: 19px;
  }
  .panel .choice > svg:first-child, .mode .hint svg { width: 16px; height: 16px; }
}
@media (hover: hover) {
  .trigger:hover, .choice:hover { background: var(--composer-menu-hover); }
  .search-chip button:hover { background: var(--bg-hover); }
}
button:focus-visible { outline: 2px solid var(--accent); }
</style>
