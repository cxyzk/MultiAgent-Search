<template>
  <div class="trace-node" :class="['depth-' + Math.min(node.depth, 3), 'status-' + node.status]">
    <button type="button" class="trace-row" :aria-expanded="canExpand ? opened : undefined"
            @click="canExpand && emit('toggle', node.event.step_id)">
      <span class="trace-icon"><TraceIcon :name="node.event.step"/></span>
      <span class="trace-main">
        <span class="trace-label">
          <span v-if="node.depth > 0" class="trace-agent">{{ agentLabel(node.event.agent) }}</span>
          <span>{{ rowTitle(node.event) }}</span>
        </span>
        <span v-if="summaryText || sources.length" class="trace-result">
          <span v-if="summaryText">{{ summaryText }}</span>
          <span v-for="source in sources.slice(0, 5)" :key="source.url" class="source-chip"
                :title="source.title || source.url">
            <FaviconMark :url="source.url"/>
            {{ hostnameOf(source.url) }}
          </span>
        </span>
      </span>
      <span class="trace-meta">
        <span class="state-slot">
          <span class="spinner" :class="{hide: node.status !== 'running'}"
                :aria-label="node.status === 'running' ? t('trace.status.running') : undefined"/>
          <TraceIcon :name="failed ? 'error' : 'check'" class="state-icon" :class="{show: node.status !== 'running'}"/>
        </span>
        <span v-if="node.event.duration_ms != null" class="trace-duration">{{ durationLabel(node.event.duration_ms) }}</span>
      </span>
    </button>
    <Transition name="trace-detail">
      <div v-if="opened && canExpand" class="trace-detail">
        <pre class="trace-raw">{{ rawText }}</pre>
      </div>
    </Transition>
    <div v-if="childGroups.length" class="trace-children">
      <div v-for="group in childGroups" :key="group.key" class="trace-group" :class="{parallel: group.parallel}">
        <p v-if="group.parallel" class="parallel-label">{{ t('trace.parallel') }}</p>
        <TraceBranch v-for="child in group.nodes" :key="child.event.step_id"
                     :node="child" :starts="starts" :ends="ends" :expanded="expanded"
                     @toggle="emit('toggle', $event)"/>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import {computed} from 'vue'
import FaviconMark from './FaviconMark.vue'
import TraceIcon from './TraceIcon.vue'
import {t} from '../i18n'
import {
  agentLabel, durationLabel, groupSiblings, hostnameOf, resultSummary, rowTitle, type TraceNode,
} from '../utils/traceView'

const props = defineProps<{
  node: TraceNode
  starts: Map<string, number>
  ends: Map<string, number>
  expanded: Set<string>
}>()
const emit = defineEmits<{toggle: [stepId: string]}>()

const sources = computed(() => props.node.event.sources ?? [])
const summaryText = computed(() => resultSummary(props.node.event, props.node.status))
const canExpand = computed(() => Boolean(props.node.event.args || props.node.event.output))
const opened = computed(() => props.expanded.has(props.node.event.step_id))
const failed = computed(() => props.node.status === 'error' || props.node.status === 'timeout')
const childGroups = computed(() => groupSiblings(props.node.children, props.starts, props.ends))
const rawText = computed(() => {
  const parts: string[] = []
  if (props.node.event.args) parts.push(`${t('trace.raw.args')}\n${props.node.event.args}`)
  if (props.node.event.output) parts.push(`${t('trace.raw.output')}\n${props.node.event.output}`)
  return parts.join('\n\n')
})

</script>

<style scoped>
.trace-node + .trace-node {
  margin-top: 2px;
}

.trace-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  padding: 5px 6px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--trace-fg);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.trace-icon, .state-icon {
  flex: none;
  color: var(--trace-icon);
}

.trace-icon {
  margin-top: 2px;
}

.trace-main {
  flex: 1;
  min-width: 0;
}

.trace-label {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
  line-height: 20px;
  overflow-wrap: anywhere;
}

.trace-agent {
  color: var(--trace-muted);
}

.trace-result {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 3px;
  color: var(--trace-muted);
  font-size: 12px;
  line-height: 18px;
}

.source-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 140px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--trace-chip-bg);
  color: var(--trace-chip-fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.trace-meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: none;
  min-height: 20px;
  color: var(--trace-muted);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
}

.trace-duration {
  min-width: 40px;
  text-align: right;
}

.state-slot {
  position: relative;
  width: 14px;
  height: 14px;
  flex: none;
}

.spinner,
.state-icon {
  position: absolute;
  inset: 0;
  margin: auto;
}

.spinner {
  width: 12px;
  height: 12px;
  border: 1.5px solid var(--trace-line);
  border-top-color: var(--trace-running);
  border-radius: 50%;
}

.state-icon {
  opacity: 0;
  transform: scale(0.72);
}

.state-icon.show {
  opacity: 1;
  transform: scale(1);
}

.spinner.hide {
  animation: none;
  opacity: 0;
  transform: scale(0.7);
}

.trace-detail {
  display: grid;
  grid-template-rows: 1fr;
}

.trace-detail .trace-raw {
  min-height: 0;
  overflow: auto;
}

.status-error .state-icon,
.status-timeout .state-icon {
  color: var(--trace-error);
}

.trace-raw {
  margin: 0 6px 8px 30px;
  padding: 8px 10px;
  overflow: auto;
  max-height: 180px;
  border: 1px solid var(--trace-code-border);
  border-radius: 8px;
  background: var(--trace-code-bg);
  color: var(--trace-muted);
  font: 12px/1.5 Consolas, ui-monospace, monospace;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.trace-children {
  margin: 2px 0 4px 18px;
}

.trace-group + .trace-group {
  margin-top: 2px;
}

.parallel {
  padding: 4px 0 4px 8px;
  border-left: 2px solid var(--trace-line);
}

.parallel-label {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--trace-muted);
}

@media (hover: hover) {
  .trace-row:hover {
    background: var(--trace-hover);
  }
}

@media (max-width: 768px) {
  .trace-row {
    padding: 8px 4px;
  }

  .trace-children {
    margin-left: 10px;
  }
}

@media (prefers-reduced-motion: no-preference) {
  .spinner {
    animation: spin 0.75s linear infinite;
    transition: opacity 0.18s ease, transform 0.18s ease;
  }

  .state-icon {
    transition: opacity 0.18s ease, transform 0.18s ease;
  }

  .trace-node {
    animation: appear 0.18s ease-out;
  }

  .trace-detail-enter-active,
  .trace-detail-leave-active {
    transition: grid-template-rows 0.18s ease-out, opacity 0.16s ease-out;
  }

  .trace-detail-enter-from,
  .trace-detail-leave-to {
    grid-template-rows: 0fr;
    opacity: 0;
  }

  @keyframes spin {
    to { transform: rotate(360deg); }
  }

  @keyframes appear {
    from { opacity: 0; transform: translateY(6px); }
    to { opacity: 1; transform: translateY(0); }
  }
}

@media (prefers-reduced-motion: reduce) {
  .spinner,
  .state-icon,
  .trace-detail-enter-active,
  .trace-detail-leave-active {
    transition: none;
    animation: none;
  }

  .state-icon,
  .spinner.hide {
    transform: none;
  }
}
</style>
