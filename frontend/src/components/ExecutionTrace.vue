<template>
  <button v-if="(msg.streaming && !msg.text) || hasSummary" type="button" class="thinking-toggle"
          :aria-haspopup="mobile ? 'dialog' : undefined" :aria-expanded="mobile ? undefined : open"
          :aria-label="t('trace.viewSummary', { title })" @click="toggle">
    <TraceIcon :name="activeStep?.step ?? 'clock'"/>
    <span role="status">{{ title }}</span>
    <TraceIcon name="arrow" class="arrow"/>
  </button>
  <component v-if="open" :is="mobile ? 'dialog' : 'div'" ref="panel" :autofocus="mobile || undefined"
             :class="{'inline-thinking': !mobile}" :aria-label="t('trace.summaryAria')"
             @click.self="closeDialog" @close="open = false">
    <section :class="mobile ? 'sheet' : 'inline-sheet'" @click.capture="closeForPreview">
      <header v-if="mobile" @pointerdown="startSwipe" @pointerup="endSwipe" @pointercancel="swipeY = undefined">
        <button type="button" :aria-label="t('trace.closeSummary')" @click="closeDialog()">
          <TraceIcon name="close"/>
        </button>
        <h2>{{ t('trace.summaryTitle') }}</h2>
      </header>
      <button v-if="!mobile && (overflows || expanded)" class="expand" type="button"
              :aria-expanded="expanded" @click="toggleHeight">
        {{ expanded ? t('trace.restoreScroll') : t('trace.expandAll') }}
      </button>
      <div ref="body" :class="mobile ? 'sheet-body' : ['inline-body', {expanded}]">
        <div ref="content" class="thought-flow">
          <template v-for="group in groups" :key="group.end">
            <slot v-if="group.text.trim()" :text="group.text"/>
            <ol v-if="group.rows.length" class="trace-steps">
              <li v-for="{event, depth, status} in group.rows" :key="event.step_id"
                  :class="['status-' + status, {substep: depth > 0}]">
                <TraceIcon :name="event.step"/>
                <div class="step-label">
                  <span>{{ label(event.step) }}</span>
                  <small v-if="event.count != null">
                    {{ event.count }} {{ event.step === 'kb_search' ? t('trace.hits') : t('trace.sources') }}
                  </small>
                </div>
                <small class="step-status">{{ statusLabel(status) }}</small>
                <small v-if="event.duration_ms != null">{{ duration(event.duration_ms) }}</small>
              </li>
            </ol>
          </template>
          <p v-if="trace?.requests && !rows.length" role="status">{{ t('trace.loading') }}</p>
          <p v-else-if="trace?.failed" role="alert">
            {{ t('trace.loadFailed') }} <button type="button" @click="load">{{ t('common.retry') }}</button>
          </p>
          <p v-else-if="!rows.length && !msg.reasoning" role="status">
            {{ msg.streaming ? title : t('trace.empty') }}
          </p>
        </div>
      </div>
    </section>
  </component>
</template>

<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import type {ChatMessage, TraceEvent, TraceStatus} from '../types/types'
import type {TraceState} from '../composables/useTaskTrace'
import TraceIcon from './TraceIcon.vue'
import {t, type MessageKey} from '../i18n'

const props = defineProps<{msg: ChatMessage; trace?: TraceState; mobile: boolean}>()
const emit = defineEmits<{load: [taskId: string]; resizeThinking: []}>()
const panel = ref<HTMLElement>()
const body = ref<HTMLElement>()
const content = ref<HTMLElement>()
const expanded = ref(false)
const overflows = ref(false)
const open = ref(false)
const hasSummary = computed(() => props.msg.reasoning || props.msg.hasTrace || props.trace?.events.size)

function closeForPreview(event: MouseEvent) {
  if ((event.target as Element).closest('button.code-run')) closeDialog()
}

function load() {
  if (props.msg.taskId) emit('load', props.msg.taskId)
}

function closeDialog() {
  if (panel.value instanceof HTMLDialogElement) panel.value.close()
}

let stickToBottom = true

function toggle() {
  if (!open.value && (props.msg.hasTrace || props.trace?.failed)) load()
  expanded.value = false
  stickToBottom = true
  open.value = !open.value
  if (!props.mobile) emit('resizeThinking')
}

function toggleHeight() {
  expanded.value = !expanded.value
  if (!expanded.value) stickToBottom = true
  emit('resizeThinking')
}

watch(panel, el => {
  if (el instanceof HTMLDialogElement) el.showModal()
}, {flush: 'post'})

watch([body, content], ([viewport, flow], _, cleanup) => {
  if (!viewport || !flow) return
  const onScroll = () => {
    stickToBottom = viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight <= 24
  }
  const syncOverflowAndScroll = () => {
    if (!props.mobile) {
      overflows.value = viewport.scrollHeight > viewport.clientHeight + 1
    }
    if (props.msg.streaming && stickToBottom && !expanded.value) {
      viewport.scrollTop = viewport.scrollHeight
    }
  }
  viewport.addEventListener('scroll', onScroll, {passive: true})
  const observer = new ResizeObserver(syncOverflowAndScroll)
  observer.observe(viewport)
  observer.observe(flow)
  syncOverflowAndScroll()
  cleanup(() => {
    viewport.removeEventListener('scroll', onScroll)
    observer.disconnect()
  })
}, {flush: 'post'})

let swipeY: number | undefined
function startSwipe(event: PointerEvent) {
  if (event.pointerType !== 'touch' || (event.target as Element).closest('button')) return
  swipeY = event.clientY
  const header = event.currentTarget as HTMLElement
  header.setPointerCapture(event.pointerId)
}
function endSwipe(event: PointerEvent) {
  if (swipeY != null && event.clientY - swipeY > 55) closeDialog()
  swipeY = undefined
}

const stepKeys: Record<string, MessageKey> = {
  tavily_search: 'trace.step.tavily_search',
  search_agent: 'trace.step.search_agent',
  weather_agent: 'trace.step.weather_agent',
  get_weather: 'trace.step.get_weather',
  kb_search: 'trace.step.kb_search',
  fetch_url: 'trace.step.fetch_url',
  session_summary: 'trace.step.session_summary',
  manage_memory: 'trace.step.manage_memory',
  recall_research: 'trace.step.recall_research',
  recall_evidence: 'trace.step.recall_evidence',
  load_skill: 'trace.step.load_skill',
  plan: 'trace.step.plan',
  search: 'trace.step.search',
  supplement: 'trace.step.supplement',
  assess: 'trace.step.assess',
}

const statusKeys: Record<TraceStatus, MessageKey> = {
  running: 'trace.status.running',
  done: 'trace.status.done',
  partial: 'trace.status.partial',
  empty: 'trace.status.empty',
  error: 'trace.status.error',
  timeout: 'trace.status.timeout',
  interrupted: 'trace.status.interrupted',
}

function label(step: string): string {
  return Object.prototype.hasOwnProperty.call(stepKeys, step) ? t(stepKeys[step]!) : t('trace.step.default')
}

function statusLabel(status: TraceStatus): string {
  return t(statusKeys[status])
}

function duration(ms: number): string {
  return ms < 1000 ? t('trace.duration.ms', { n: ms }) : t('trace.duration.s', { n: (ms / 1000).toFixed(1) })
}

const rows = computed(() => {
  if (!props.trace) return []
  const latest = new Map<string, TraceEvent>()
  for (const event of [...props.trace.events.values()].sort((a, b) => a.seq - b.seq)) {
    // 结束事件只更新状态，步骤仍放在调用开始的位置。
    const start = latest.get(event.step_id)
    latest.set(event.step_id, start ? {...event, reasoning_offset: start.reasoning_offset} : event)
  }

  const children = new Map<string | null, TraceEvent[]>()
  for (const event of latest.values()) {
    const parent = event.parent_step_id && latest.has(event.parent_step_id)
      ? event.parent_step_id : null
    const siblings = children.get(parent) ?? []
    siblings.push(event)
    children.set(parent, siblings)
  }
  const result: {event: TraceEvent; depth: number; status: TraceStatus}[] = []
  function append(parent: string | null, depth: number, parentRunning: boolean) {
    for (const event of children.get(parent) ?? []) {
      const status = event.status === 'running' && !parentRunning ? 'interrupted' : event.status
      result.push({event, depth, status})
      append(event.step_id, depth + 1, status === 'running')
    }
  }
  append(null, 0, props.trace.status === 'running')
  return result
})

// 同一个位置的并行调用共用一段文字。旧记录缺少位置时保留在全文之后。
const groups = computed(() => {
  const text = props.msg.reasoning ?? ''
  const byOffset = new Map<number, typeof rows.value>()
  for (const row of rows.value) {
    const offset = Math.min(text.length, Math.max(0, row.event.reasoning_offset ?? text.length))
    const steps = byOffset.get(offset) ?? []
    steps.push(row)
    byOffset.set(offset, steps)
  }
  if (!byOffset.has(text.length)) byOffset.set(text.length, [])
  let start = 0
  return [...byOffset.keys()].sort((a, b) => a - b).map(end => {
    const group = {end, text: text.slice(start, end), rows: byOffset.get(end)!}
    start = end
    return group
  })
})

const activeStep = computed(() => props.msg.streaming && props.trace?.status === 'running'
  ? rows.value.reduce<TraceEvent | undefined>((latest, {event, status}) =>
      status === 'running' && (!latest || event.seq > latest.seq) ? event : latest, undefined)
  : undefined)

const title = computed(() => {
  const {streaming, text, stopped, kind, reasoningSeconds} = props.msg
  if (activeStep.value) return t('trace.title.active', { step: label(activeStep.value.step) })
  if (streaming && !text) return rows.value.length ? t('trace.title.preparing') : t('trace.title.thinking')
  const status = props.msg.taskStatus ?? props.trace?.status
  if (stopped || status === 'interrupted') return t('trace.title.interrupted')
  if (kind === 'error') return t('trace.title.viewProcess')
  if (status === 'error') return t('trace.title.incomplete')
  return reasoningSeconds ? t('trace.title.thoughtFor', { n: reasoningSeconds }) : t('trace.title.thought')
})
</script>

<style scoped>
button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 0;
  border: 0;
  background: transparent;
  font: inherit;
  color: inherit;
  cursor: pointer;
  border-radius: 6px;
}

.thinking-toggle {
  min-height: 36px;
  color: var(--text-2);
  font-size: 14px;
}

.arrow {
  width: 16px;
  height: 16px;
}

dialog {
  position: fixed;
  inset: 0;
  width: 100%;
  max-width: none;
  height: 100%;
  max-height: none;
  padding: 0;
  border: 0;
  margin: 0;
  background: transparent;
  color: var(--text-1);
  /* 入场时关闭按钮还在屏幕外，避免自动聚焦滚动外层，只有正文可滚动。 */
  overflow: clip;
}

dialog[open] {
  display: grid;
  place-items: center;
}

dialog::backdrop {
  background: var(--mask);
}

.sheet {
  display: flex;
  flex-direction: column;
  width: min(520px, 100%);
  max-height: 76dvh;
  background: var(--bg-raised);
  border-radius: 22px;
  box-shadow: 0 12px 48px var(--shadow-color-3);
  overflow: hidden;
}

header {
  flex: none;
  display: grid;
  place-items: center;
  position: relative;
  height: 64px;
  user-select: none;
  touch-action: none;
}

h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
}

header button {
  position: absolute;
  left: 10px;
  width: 44px;
  height: 44px;
  justify-content: center;
  border-radius: 50%;
}

header svg {
  width: 24px;
  height: 24px;
}

.sheet-body {
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  padding: 8px 24px calc(24px + env(safe-area-inset-bottom));
}

.trace-steps {
  margin: 0;
  padding: 0;
  list-style: none;
}

li {
  display: flex;
  position: relative;
  align-items: flex-start;
  gap: 10px;
  line-height: 24px;
  font-size: 15px;
}

li:not(:last-child) {
  padding-bottom: 22px;
}

li:not(:last-child)::before {
  content: '';
  position: absolute;
  top: 27px;
  left: 9px;
  bottom: 3px;
  width: 2px;
  border-radius: 1px;
  background: var(--border);
}

li svg {
  flex: none;
  margin-top: 2px;
}

.step-label {
  display: flex;
  flex-wrap: wrap;
  gap: 0 8px;
  flex: 1;
  overflow-wrap: anywhere;
}

.substep .step-label {
  padding-left: 8px;
}

small, p {
  font-size: 13px;
  color: var(--text-2);
}

small {
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

li > small:last-child:not(.step-status) {
  min-width: 62px;
  text-align: right;
}

.status-running .step-status, p button {
  color: var(--accent-brand);
}

.status-error .step-status, .status-timeout .step-status {
  color: var(--danger-text);
}

.status-partial .step-status {
  color: var(--partial-text);
}

.thinking-toggle[aria-expanded="true"] .arrow {
  transform: rotate(90deg);
}

.inline-thinking {
  width: 100%;
  position: relative;
  color: var(--text-2);
}

.expand {
  position: absolute;
  right: 0;
  bottom: 100%;
  min-height: 36px;
  font-size: 13px;
}

.inline-body {
  max-height: min(340px, 45vh);
  overflow: auto;
  padding: 3px 14px;
  border-left: 2px solid var(--border);
}

.inline-body.expanded {
  max-height: none;
  overflow: visible;
}

.thought-flow {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
}

.inline-body .trace-steps {
  max-width: 560px;
}

.inline-body li {
  font-size: 14px;
  color: var(--text-1);
}

.inline-body li:not(:last-child) {
  padding-bottom: 10px;
}

@media (hover: hover) {
  .thinking-toggle:hover, .expand:hover {
    color: var(--text-1);
  }

  header button:hover {
    background: var(--bg-hover);
  }
}

@media (max-width: 768px) {
  dialog[open] {
    align-items: end;
  }

  .sheet {
    width: 100%;
    height: 55dvh;
    min-height: min(340px, 80dvh);
    max-height: 80dvh;
    border-radius: 28px 28px 0 0;
  }

  header {
    padding-top: 12px;
  }

  header::before {
    content: '';
    position: absolute;
    top: 7px;
    width: 40px;
    height: 5px;
    border-radius: 4px;
    background: var(--border-strong);
  }

  header button {
    top: 16px;
  }

  .sheet-body {
    padding-inline: 20px;
  }

  .thinking-toggle {
    min-height: 44px;
    font-size: 15px;
  }

  li {
    gap: 8px;
  }
}

@media (prefers-reduced-motion: no-preference) and (max-width: 768px) {
  .sheet {
    animation: rise 180ms ease-out;
  }

  @keyframes rise {
    from { transform: translateY(100%); }
  }
}
</style>
