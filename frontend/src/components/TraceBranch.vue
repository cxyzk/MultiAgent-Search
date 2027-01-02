<template>
  <div class="trace-node" :class="['depth-' + Math.min(node.depth, 3), 'status-' + node.status]">
    <div class="trace-row">
      <span class="trace-icon"><TraceIcon :name="node.event.step"/></span>
      <span class="trace-label">
        <span v-if="node.depth > 0" class="trace-agent">{{ agentLabel(node.event.agent) }}</span>
        <span>{{ stepLabel(node.event.step) }}</span>
      </span>
      <span class="trace-meta">
        <span class="state-slot">
          <span class="spinner" :class="{hide: node.status !== 'running'}"
                :aria-label="node.status === 'running' ? t('trace.status.running') : undefined"/>
          <TraceIcon :name="failed ? 'error' : 'check'" class="state-icon" :class="{show: node.status !== 'running'}"/>
        </span>
        <span v-if="node.event.duration_ms != null" class="trace-duration">{{ durationLabel(node.event.duration_ms) }}</span>
      </span>
      <span v-if="summaryText || sources.length" class="trace-result">
        <span v-if="summaryText">{{ summaryText }}</span>
        <span v-for="source in sources.slice(0, 5)" :key="source.url" class="source-chip"
              :title="source.title || source.url">
          <FaviconMark :url="source.url"/>
          <span class="source-host">{{ hostnameOf(source.url) }}</span>
        </span>
      </span>
    </div>
    <div v-if="childGroups.length" class="trace-children">
      <div v-for="group in childGroups" :key="group.key" class="trace-group" :class="{parallel: group.parallel}">
        <p v-if="group.parallel" class="parallel-label">{{ t('trace.parallel') }}</p>
        <TraceBranch v-for="child in group.nodes" :key="child.event.step_id"
                     :node="child" :starts="starts" :ends="ends"/>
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
  agentLabel, durationLabel, groupSiblings, hostnameOf, resultSummary, stepLabel, type TraceNode,
} from '../utils/traceView'

const props = defineProps<{
  node: TraceNode
  starts: Map<string, number>
  ends: Map<string, number>
}>()

const sources = computed(() => props.node.event.sources ?? [])
const summaryText = computed(() => resultSummary(props.node.event, props.node.status))
const failed = computed(() => props.node.status === 'error' || props.node.status === 'timeout')
const childGroups = computed(() => groupSiblings(props.node.children, props.starts, props.ends))

</script>

<style scoped>
.trace-node + .trace-node {
  margin-top: 2px;
}

.trace-row {
  display: grid;
  grid-template-columns: 16px minmax(0, 1fr) auto;
  align-items: start;
  column-gap: 8px;
  padding: 5px 6px;
  color: var(--trace-fg);
}

.trace-icon, .state-icon {
  flex: none;
  color: var(--trace-icon);
}

.trace-icon {
  display: flex;
  margin-top: 2px;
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
  grid-column: 2 / -1;
  min-width: 0;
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
  max-width: 100%;
  padding: 2px 7px;
  border-radius: 11px;
  background: var(--trace-chip-bg);
  color: var(--trace-chip-fg);
}

.source-host {
  min-width: 0;
  overflow-wrap: anywhere;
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

.status-error .state-icon,
.status-timeout .state-icon {
  color: var(--trace-error);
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
  .state-icon {
    transition: none;
    animation: none;
  }

  .state-icon,
  .spinner.hide {
    transform: none;
  }
}
</style>
