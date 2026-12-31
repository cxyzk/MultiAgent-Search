import type {TraceEvent, TraceStatus} from '../types/types'
import {t, type MessageKey} from '../i18n'

export interface TraceRow {
  event: TraceEvent
  depth: number
  status: TraceStatus
}

export interface TraceNode extends TraceRow {
  children: TraceNode[]
}

export interface TraceGroup {
  key: string
  parallel: boolean
  nodes: TraceNode[]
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

const liveKeys: Record<string, MessageKey> = {
  tavily_search: 'trace.live.search',
  search: 'trace.live.search',
  supplement: 'trace.live.search',
  search_agent: 'trace.live.research',
  weather_agent: 'trace.live.weather',
  get_weather: 'trace.live.weather',
  kb_search: 'trace.live.kb',
  fetch_url: 'trace.live.fetch',
  plan: 'trace.live.plan',
  assess: 'trace.live.assess',
}

const agentKeys: Record<string, MessageKey> = {
  main_agent: 'trace.agent.main',
  search_agent: 'trace.agent.search',
  weather_agent: 'trace.agent.weather',
}

export function stepLabel(step: string): string {
  return Object.prototype.hasOwnProperty.call(stepKeys, step) ? t(stepKeys[step]!) : t('trace.step.default')
}

export function agentLabel(agent: string): string {
  return Object.prototype.hasOwnProperty.call(agentKeys, agent) ? t(agentKeys[agent]!) : agent
}

export function durationLabel(ms: number): string {
  return ms < 1000 ? t('trace.duration.compactMs', {n: ms}) : t('trace.duration.compactS', {n: (ms / 1000).toFixed(ms >= 10000 ? 0 : 1)})
}

export function hostnameOf(url: string): string {
  try {
    const host = new URL(url).hostname.replace(/^www\./i, '')
    return host
  } catch {
    return url
  }
}

export function rowTitle(event: TraceEvent): string {
  const action = stepLabel(event.step)
  const detail = event.detail?.trim()
  if (!detail) return action
  if (event.step === 'fetch_url' || event.step === 'get_weather') return `${action} ${detail}`
  return `${action} “${detail}”`
}

export function liveTitle(event: TraceEvent | undefined, fallback: string): string {
  if (!event) return fallback
  const detail = event.detail?.trim()
  const key = liveKeys[event.step]
  if (key && detail) return t(key, {q: detail})
  if (detail) return t('trace.live.genericDetail', {step: stepLabel(event.step), q: detail})
  return t('trace.live.generic', {step: stepLabel(event.step)})
}

export function resultSummary(event: TraceEvent, status: TraceStatus): string | null {
  if (status === 'running') return null
  if (event.error) return event.error
  if (event.count != null) {
    if (event.step === 'kb_search') return t('trace.result.hits', {n: event.count})
    return t('trace.result.found', {n: event.count})
  }
  if (status === 'empty') return t('trace.status.empty')
  if (status === 'error' || status === 'timeout') return t(status === 'timeout' ? 'trace.status.timeout' : 'trace.status.error')
  return null
}

export function mergeRows(events: Iterable<TraceEvent>, taskRunning: boolean): TraceRow[] {
  const latest = new Map<string, TraceEvent>()
  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    const start = latest.get(event.step_id)
    latest.set(event.step_id, start ? {
      ...start,
      ...event,
      reasoning_offset: start.reasoning_offset,
      detail: event.detail ?? start.detail,
      args: event.args ?? start.args,
      output: event.output ?? start.output,
      sources: event.sources ?? start.sources,
      error: event.error ?? start.error,
    } : event)
  }

  const children = new Map<string | null, TraceEvent[]>()
  for (const event of latest.values()) {
    const parent = event.parent_step_id && latest.has(event.parent_step_id)
      ? event.parent_step_id : null
    const siblings = children.get(parent) ?? []
    siblings.push(event)
    children.set(parent, siblings)
  }

  const result: TraceRow[] = []
  function append(parent: string | null, depth: number, parentRunning: boolean) {
    for (const event of children.get(parent) ?? []) {
      const status = event.status === 'running' && !parentRunning ? 'interrupted' : event.status
      result.push({event, depth, status})
      append(event.step_id, depth + 1, status === 'running')
    }
  }
  append(null, 0, taskRunning)
  return result
}

export function buildTree(rows: TraceRow[]): TraceNode[] {
  const nodes = new Map<string, TraceNode>()
  for (const row of rows) nodes.set(row.event.step_id, {...row, children: []})
  const roots: TraceNode[] = []
  for (const row of rows) {
    const node = nodes.get(row.event.step_id)!
    const parent = row.event.parent_step_id ? nodes.get(row.event.parent_step_id) : undefined
    if (parent) parent.children.push(node)
    else roots.push(node)
  }
  return roots
}

export function groupSiblings(nodes: TraceNode[], starts: Map<string, number>, ends: Map<string, number>): TraceGroup[] {
  const groups: TraceGroup[] = []
  let i = 0
  while (i < nodes.length) {
    const batch = [nodes[i]!]
    let end = ends.get(nodes[i]!.event.step_id) ?? Number.POSITIVE_INFINITY
    let j = i + 1
    while (j < nodes.length) {
      const nextStart = starts.get(nodes[j]!.event.step_id) ?? nodes[j]!.event.seq
      if (nextStart > end) break
      batch.push(nodes[j]!)
      end = Math.max(end, ends.get(nodes[j]!.event.step_id) ?? Number.POSITIVE_INFINITY)
      j++
    }
    groups.push({
      key: batch.map(node => node.event.step_id).join('+'),
      parallel: batch.length > 1,
      nodes: batch,
    })
    i = j
  }
  return groups
}

export function stepBounds(events: Iterable<TraceEvent>): {starts: Map<string, number>; ends: Map<string, number>} {
  const starts = new Map<string, number>()
  const ends = new Map<string, number>()
  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    if (!starts.has(event.step_id)) starts.set(event.step_id, event.seq)
    if (event.status !== 'running') ends.set(event.step_id, event.seq)
  }
  return {starts, ends}
}

export function summarizeTrace(rows: TraceRow[], durationMs?: number | null) {
  const steps = rows.length
  const agents = new Set(rows.map(row => row.event.agent).filter(Boolean)).size
  return {steps, agents, durationMs: durationMs ?? null}
}
