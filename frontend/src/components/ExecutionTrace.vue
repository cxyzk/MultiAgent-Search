<template>
  <details class="execution-trace" @toggle="onToggle">
    <summary class="reasoning-toggle trace-toggle" @click="emit('toggle')">
      <span>执行轨迹</span>
      <span v-if="activeStep" class="active-step" role="status">{{ label(activeStep.step) }}中…</span>
      <svg class="trace-chevron" aria-hidden="true" viewBox="0 0 24 24" width="12" height="12"
           fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"
           stroke-linejoin="round">
        <path d="M9 6l6 6-6 6"/>
      </svg>
    </summary>
    <p v-if="loading && !events.size" role="status">正在加载执行轨迹…</p>
    <p v-if="failed">
      执行轨迹加载失败。<button type="button" @click="emit('load')">重试</button>
    </p>
    <ol v-if="rows.length" class="trace-steps">
      <li v-for="{event, depth, status} in rows" :key="event.step_id"
          :class="`status-${status}`" :style="{marginInlineStart: `${depth * 0.85}rem`}">
        <div class="step-label">
          <span>{{ label(event.step) }}</span>
          <span v-if="event.count != null" class="step-count">
            {{ event.count }} {{ event.step === 'kb_search' ? '条命中' : '个来源' }}
          </span>
        </div>
        <span class="step-status">{{ statusLabels[status] }}</span>
        <span class="step-duration">{{ event.duration_ms == null ? '' : duration(event.duration_ms) }}</span>
      </li>
    </ol>
  </details>
</template>

<script setup lang="ts">
import {computed} from 'vue'
import type {TaskStatus, TraceEvent, TraceStatus} from '../types/types'

const props = withDefaults(defineProps<{
  events?: ReadonlyMap<number, TraceEvent>
  status?: TaskStatus
  loading?: boolean
  failed?: boolean
}>(), {events: () => new Map<number, TraceEvent>(), status: 'running'})
const emit = defineEmits<{ load: []; toggle: [] }>()

const labels: Record<string, string> = {
  search_agent: '联网搜索',
  weather_agent: '天气智能体',
  get_weather: '查询天气',
  kb_search: '检索知识库',
  fetch_url: '读取网页正文',
  session_summary: '整理会话记忆',
  recall_evidence: '查找历史来源',
  load_skill: '加载技能',
  plan: '规划查询',
  search: '搜索网页',
  supplement: '补充搜索',
  assess: '评估证据',
}

const statusLabels: Record<TraceStatus, string> = {
  running: '进行中',
  done: '完成',
  partial: '部分完成',
  empty: '无结果',
  error: '失败',
  timeout: '超时',
  interrupted: '中断',
}

function label(step: string): string {
  return Object.prototype.hasOwnProperty.call(labels, step) ? labels[step] : '调用工具'
}

function duration(ms: number): string {
  return ms < 1000 ? `${ms} 毫秒` : `${(ms / 1000).toFixed(1)} 秒`
}

const rows = computed(() => {
  const latest = new Map<string, TraceEvent>()
  for (const event of [...props.events.values()].sort((a, b) => a.seq - b.seq)) {
    latest.set(event.step_id, event)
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
  append(null, 0, props.status === 'running')
  return result
})

const activeStep = computed(() => props.status === 'running'
  ? rows.value.reduce<TraceEvent | undefined>((latest, {event, status}) =>
      status === 'running' && (!latest || event.seq > latest.seq) ? event : latest, undefined)
  : undefined)

function onToggle(event: Event): void {
  if ((event.currentTarget as HTMLDetailsElement).open) emit('load')
}
</script>

<style scoped>
.execution-trace {
  color: var(--text-2);
  font-size: 13px;
  margin-inline: var(--assistant-content-inset, 8px);
  min-width: 0;
}

.trace-toggle {
  flex-wrap: wrap;
  max-width: 100%;
  min-height: 24px;
  list-style: none;
}

.trace-toggle::-webkit-details-marker {
  display: none;
}

.trace-chevron {
  flex: none;
}

.execution-trace[open] .trace-chevron {
  transform: rotate(90deg);
}

.active-step {
  margin-inline-start: 4px;
  color: var(--accent-ink);
  font-size: 12px;
}

.trace-steps {
  list-style: none;
  max-width: 34rem;
  margin: 6px 0 2px;
  padding: 2px 0 2px 10px;
  border-inline-start: 2px solid var(--border);
}

li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) max-content minmax(48px, max-content);
  align-items: baseline;
  gap: 4px 10px;
  padding: 4px 0;
  color: var(--text-1);
}

.step-label {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0 7px;
  min-width: 0;
  overflow-wrap: anywhere;
}

.step-count,
.step-status,
.step-duration {
  color: var(--text-2);
  font-size: 12px;
}

.step-duration {
  text-align: end;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.status-running .step-status {
  color: var(--accent-ink);
}

.status-error .step-status,
.status-timeout .step-status {
  color: var(--danger);
}

p {
  margin: 0.5rem 0 0;
}

button {
  margin-inline-start: 0.3rem;
  color: var(--accent-ink);
  cursor: pointer;
}

@media (max-width: 480px) {
  li {
    column-gap: 6px;
  }
}
</style>
