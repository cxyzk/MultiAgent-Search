<template>
  <div v-if="visible" class="trace" :class="{running: isRunning, open, reviewing: userToggled && !isRunning}">
    <button type="button" class="trace-toggle" :aria-expanded="open"
            :aria-label="t('trace.viewSummary', { title: headerTitle })" @click="toggle">
      <span v-if="isRunning" class="live-dot" aria-hidden="true"/>
      <TraceIcon v-else :name="failed ? 'error' : 'check'"/>
      <span class="trace-title-slot" role="status">
        <span class="trace-title" :class="{shimmer: isRunning, leaving: titleLeaving}">{{ shownTitle }}</span>
      </span>
      <TraceIcon name="chevron" class="chevron" :class="{open}"/>
    </button>

    <div ref="fold" class="trace-fold" :inert="!open">
      <div class="trace-clip">
        <div v-if="panel" class="trace-panel">
          <p v-if="panel.loading" class="trace-note" role="status">{{ t('trace.loading') }}</p>
          <p v-else-if="panel.failed" class="trace-note" role="alert">
            {{ t('trace.loadFailed') }}
            <button type="button" class="text-btn" @click="load">{{ t('common.retry') }}</button>
          </p>
          <p v-else-if="panel.note" class="trace-note" role="status">{{ panel.note }}</p>

          <div v-if="panel.groups.length" class="trace-steps">
            <div v-for="group in panel.groups" :key="group.key" class="trace-group" :class="{parallel: group.parallel}">
              <p v-if="group.parallel" class="parallel-label">{{ t('trace.parallel') }}</p>
              <TraceBranch v-for="node in group.nodes" :key="node.event.step_id"
                           :node="node" :starts="panel.bounds.starts" :ends="panel.bounds.ends"/>
            </div>
          </div>

          <div v-if="panel.reasoning" class="reasoning-wrap">
            <slot :text="panel.reasoning"/>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import {computed, onUnmounted, ref, watch} from 'vue'
import type {ChatMessage, TraceEvent} from '../types/types'
import type {TraceState} from '../composables/useTaskTrace'
import TraceIcon from './TraceIcon.vue'
import TraceBranch from './TraceBranch.vue'
import {t} from '../i18n'
import {
  buildTree, groupSiblings, liveTitle, mergeRows, stepBounds, summarizeTrace,
} from '../utils/traceView'

const props = defineProps<{msg: ChatMessage; trace?: TraceState; mobile: boolean}>()
const emit = defineEmits<{load: [taskId: string]; resizeThinking: [fold: HTMLElement, opening: boolean]}>()

const open = ref(false)
const userToggled = ref(false)
const fold = ref<HTMLElement>()
const shownTitle = ref('')
const titleLeaving = ref(false)
let titleTimer: number | undefined

// 历史轨迹加载前的临时 running 状态不能触发自动展开。
const isRunning = computed(() => Boolean(props.msg.streaming) || props.msg.taskStatus === 'running'
  || (!props.msg.taskStatus && props.trace?.status === 'running' && !props.trace.requests && !props.trace.failed))
const rows = computed(() => props.trace ? mergeRows(props.trace.events.values(), isRunning.value) : [])
const bounds = computed(() => stepBounds(props.trace?.events.values() ?? []))
const tree = computed(() => buildTree(rows.value))
const rootGroups = computed(() => groupSiblings(tree.value, bounds.value.starts, bounds.value.ends))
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

function panelContent() {
  const empty = !rows.value.length
  return {
    loading: empty && props.trace?.requests,
    failed: props.trace?.failed,
    note: empty && !props.msg.reasoning ? (isRunning.value ? headerTitle.value : t('trace.empty')) : '',
    groups: rootGroups.value,
    bounds: bounds.value,
    reasoning: props.msg.reasoning,
  }
}

// 首次展开才渲染。收起期间冻结可见内容，复用图标和 Markdown，反向切换时沿用当前高度。
const panel = computed<ReturnType<typeof panelContent> | undefined>(previous =>
  open.value ? panelContent() : previous)

function load() {
  if (props.msg.taskId) emit('load', props.msg.taskId)
}

function toggle() {
  if (!open.value && (props.msg.hasTrace || props.trace?.failed)) load()
  userToggled.value = true
  open.value = !open.value
  if (fold.value) emit('resizeThinking', fold.value, open.value)
}

onUnmounted(() => window.clearTimeout(titleTimer))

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

watch(isRunning, (running, previous) => {
  // 只在「开始运行」这一刻自动展开；流式期间 props.msg 每帧换新对象，不能借此反复重开
  if (running && !previous) open.value = true
  // 结束且用户没手动动过 → 保持原来的自动收起行为
  else if (!running && !userToggled.value) open.value = false
}, {immediate: true})

watch(() => props.msg.taskId, (taskId, previous) => {
  // 同一任务从 undefined 补成真实 id 不算换任务，不能清掉用户的手动折叠
  if (taskId && previous && taskId !== previous) {
    userToggled.value = false
  }
  if (taskId && (props.msg.hasTrace || props.trace?.failed)) load()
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
}

.chevron {
  flex: none;
  transform: rotate(-90deg);
  transition: transform 0.24s ease-in-out;
}

.chevron.open {
  transform: rotate(0deg);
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
  opacity: 0;
}

.trace.open .trace-fold {
  grid-template-rows: 1fr;
  opacity: 1;
}

.trace-clip {
  min-height: 0;
  overflow: hidden;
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
    transition: opacity 0.14s ease;
  }

  .trace-fold {
    transition: grid-template-rows 0.26s cubic-bezier(0.4, 0, 0.2, 1), opacity 0.18s ease;
  }

  /* 回看时放缓中段，收起末尾再淡出，避免面板仍在移动时内容已经消失。 */
  .reviewing .trace-fold,
  .reviewing .chevron {
    transition-duration: 0.3s;
    transition-timing-function: cubic-bezier(0.33, 0.08, 0.3, 1);
  }

  .reviewing:not(.open) .trace-fold {
    transition-timing-function: cubic-bezier(0.33, 0.08, 0.3, 1), ease-in;
  }

  @keyframes shimmer {
    from { background-position: 100% 0; }
    to { background-position: -100% 0; }
  }
}

@media (prefers-reduced-motion: reduce) {
  .chevron,
  .trace-title {
    transition: none;
  }
}
</style>
