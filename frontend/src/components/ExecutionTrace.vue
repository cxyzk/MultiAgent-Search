<template>
  <div v-if="visible" class="trace" :class="{running: isRunning, open}">
    <button type="button" class="trace-toggle" :aria-expanded="open"
            :aria-label="t('trace.viewSummary', { title: headerTitle })" @click="toggle">
      <span v-if="isRunning" class="live-dot" aria-hidden="true"/>
      <TraceIcon v-else :name="failed ? 'error' : 'check'"/>
      <span class="trace-title-slot" role="status">
        <span class="trace-title" :class="{shimmer: isRunning, leaving: titleLeaving}">{{ shownTitle }}</span>
      </span>
      <TraceIcon name="chevron" class="chevron" :class="{open}"/>
    </button>

    <div class="trace-fold" :class="{open}" :inert="!open">
      <div class="trace-clip">
      <div class="trace-panel">
        <p v-if="trace?.requests && !rows.length" class="trace-note" role="status">{{ t('trace.loading') }}</p>
        <p v-else-if="trace?.failed" class="trace-note" role="alert">
          {{ t('trace.loadFailed') }}
          <button type="button" class="text-btn" @click="load">{{ t('common.retry') }}</button>
        </p>
        <p v-else-if="!rows.length && !msg.reasoning" class="trace-note" role="status">
          {{ isRunning ? headerTitle : t('trace.empty') }}
        </p>

        <div v-if="rootGroups.length" class="trace-steps">
          <div v-for="group in rootGroups" :key="group.key" class="trace-group" :class="{parallel: group.parallel}">
            <p v-if="group.parallel" class="parallel-label">{{ t('trace.parallel') }}</p>
            <TraceBranch v-for="node in group.nodes" :key="node.event.step_id"
                         :node="node" :starts="bounds.starts" :ends="bounds.ends"
                         :expanded="expanded" @toggle="toggleStep"/>
          </div>
        </div>

        <div v-if="reasoningText" class="reasoning-wrap">
          <slot :text="reasoningText"/>
        </div>
      </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import type {ChatMessage, TraceEvent} from '../types/types'
import type {TraceState} from '../composables/useTaskTrace'
import TraceIcon from './TraceIcon.vue'
import TraceBranch from './TraceBranch.vue'
import {t} from '../i18n'
import {
  buildTree, groupSiblings, liveTitle, mergeRows, stepBounds, summarizeTrace,
} from '../utils/traceView'

const props = defineProps<{msg: ChatMessage; trace?: TraceState; mobile: boolean}>()
const emit = defineEmits<{load: [taskId: string]; resizeThinking: []}>()

const open = ref(false)
const userToggled = ref(false)
const expanded = ref(new Set<string>())
const shownTitle = ref('')
const titleLeaving = ref(false)
let titleTimer: number | undefined

const rows = computed(() => props.trace
  ? mergeRows(props.trace.events.values(), props.trace.status === 'running' || Boolean(props.msg.streaming))
  : [])
const bounds = computed(() => stepBounds(props.trace?.events.values() ?? []))
const tree = computed(() => buildTree(rows.value))
const rootGroups = computed(() => groupSiblings(tree.value, bounds.value.starts, bounds.value.ends))
const reasoningText = computed(() => props.msg.reasoning ?? '')
const isRunning = computed(() => Boolean(props.msg.streaming) || props.trace?.status === 'running'
  || props.msg.taskStatus === 'running')
const failed = computed(() => {
  const status = props.msg.taskStatus ?? props.trace?.status
  return props.msg.kind === 'error' || status === 'error' || rows.value.some(row =>
    row.status === 'error' || row.status === 'timeout')
})
const visible = computed(() =>
  isRunning.value || Boolean(props.msg.reasoning) || Boolean(props.msg.hasTrace) || rows.value.length > 0)

const activeStep = computed(() => isRunning.value
  ? rows.value.reduce<TraceEvent | undefined>((latest, row) =>
      row.status === 'running' && (!latest || row.event.seq > latest.seq) ? row.event : latest, undefined)
  : undefined)

const totalDuration = computed(() => {
  const values = rows.value.filter(row => row.depth === 0 && row.event.duration_ms != null)
    .map(row => row.event.duration_ms!)
  return values.length ? values.reduce((sum, n) => sum + n, 0) : null
})

const summary = computed(() => {
  const stats = summarizeTrace(rows.value, props.msg.reasoningSeconds
    ? props.msg.reasoningSeconds * 1000 : totalDuration.value)
  const seconds = stats.durationMs != null ? Math.max(1, Math.round(stats.durationMs / 1000)) : props.msg.reasoningSeconds
  return {steps: stats.steps, agents: stats.agents, seconds}
})

const summaryParts = computed(() => ({
  steps: summary.value.steps || 0,
  agents: summary.value.agents || 1,
  time: summary.value.seconds ? t('trace.duration.compactS', {n: summary.value.seconds}) : t('trace.summary.noTime'),
}))

const headerTitle = computed(() => {
  if (isRunning.value) {
    return liveTitle(activeStep.value, rows.value.length ? t('trace.title.preparing') : t('trace.title.thinking'))
  }
  const status = props.msg.taskStatus ?? props.trace?.status
  if (props.msg.stopped || status === 'interrupted') {
    return t('trace.summary.interrupted', summaryParts.value)
  }
  if (failed.value) return t('trace.summary.failed', summaryParts.value)
  return t('trace.summary.done', summaryParts.value)
})

function load() {
  if (props.msg.taskId) emit('load', props.msg.taskId)
}

function toggle() {
  if (!open.value && (props.msg.hasTrace || props.trace?.failed || rows.value.length)) load()
  userToggled.value = true
  open.value = !open.value
  emit('resizeThinking')
}

function reduceMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

watch(headerTitle, (next) => {
  if (!shownTitle.value || next === shownTitle.value || reduceMotion()) {
    shownTitle.value = next
    titleLeaving.value = false
    window.clearTimeout(titleTimer)
    return
  }
  titleLeaving.value = true
  window.clearTimeout(titleTimer)
  titleTimer = window.setTimeout(() => {
    shownTitle.value = headerTitle.value
    titleLeaving.value = false
  }, 140)
}, {immediate: true})

function toggleStep(stepId: string) {
  const next = new Set(expanded.value)
  if (next.has(stepId)) next.delete(stepId)
  else next.add(stepId)
  expanded.value = next
}

watch(() => [props.msg.taskId, isRunning.value, props.msg.hasTrace] as const, ([taskId, running], previous) => {
  if (!previous || previous[0] !== taskId) {
    userToggled.value = false
    expanded.value = new Set()
  }
  if (running) {
    open.value = true
    if (taskId && (props.msg.hasTrace || props.trace?.failed)) load()
    return
  }
  if (!userToggled.value) open.value = false
}, {immediate: true})

watch(() => props.msg.hasTrace, has => {
  if (has && props.msg.taskId) load()
}, {immediate: true})
</script>

<style scoped>
.trace {
  width: 100%;
  margin: 0 0 8px;
  color: var(--trace-muted);
}

.trace-toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  max-width: 100%;
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: var(--trace-muted);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  border-radius: 6px;
}

.trace-title-slot {
  position: relative;
  display: inline-grid;
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
}

.trace-title {
  grid-area: 1 / 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.trace-title.shimmer {
  color: var(--trace-muted);
}

.trace-title.leaving {
  opacity: 0.28;
  transform: translateY(-3px);
}

.chevron {
  flex: none;
  transition: transform 0.18s ease;
}

.chevron.open {
  transform: rotate(180deg);
}

.live-dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: var(--trace-running);
}

.trace-fold {
  display: grid;
  grid-template-rows: 0fr;
}

.trace-fold.open {
  grid-template-rows: 1fr;
}

.trace-clip {
  min-height: 0;
  overflow: hidden;
  opacity: 0;
}

.trace-fold.open .trace-clip {
  opacity: 1;
}

.trace-panel {
  padding: 14px 0 2px;
  border-top: 1px solid var(--trace-line);
}

.trace-group + .trace-group {
  margin-top: 2px;
}

.parallel {
  padding: 4px 0 4px 8px;
  border-left: 2px solid var(--trace-line);
}

.parallel-label, .trace-note, .text-btn {
  margin: 0;
  font-size: 12px;
  color: var(--trace-muted);
}

.trace-note, .text-btn {
  font-size: 13px;
}

.text-btn {
  border: 0;
  background: none;
  color: var(--trace-running);
  cursor: pointer;
}

.reasoning-wrap {
  margin-top: 8px;
}

@media (hover: hover) {
  .trace-toggle:hover {
    color: var(--trace-fg);
  }
}

@media (max-width: 768px) {
  .trace-toggle {
    min-height: 44px;
    font-size: 14px;
  }
}

@media (prefers-reduced-motion: no-preference) {
  .trace-title.shimmer {
    background-image: linear-gradient(
      90deg,
      var(--trace-muted) 0%,
      var(--trace-muted) 36%,
      var(--text-1) 50%,
      var(--trace-muted) 64%,
      var(--trace-muted) 100%
    );
    background-size: 220% 100%;
    background-clip: text;
    -webkit-background-clip: text;
    color: transparent;
    animation: shimmer 1.8s linear infinite;
  }

  .trace-title {
    transition: opacity 0.14s ease, transform 0.14s ease;
  }

  .trace-fold {
    transition: grid-template-rows 0.28s ease-in-out;
  }

  .trace-clip {
    transition: opacity 0.24s ease-in-out;
  }

  @keyframes shimmer {
    from { background-position: 100% 0; }
    to { background-position: -100% 0; }
  }
}

@media (prefers-reduced-motion: reduce) {
  .chevron,
  .trace-title,
  .trace-fold,
  .trace-clip {
    transition: none;
  }
}
</style>
