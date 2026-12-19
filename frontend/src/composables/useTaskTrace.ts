import {reactive} from 'vue'
import {fetchTaskTrace} from '../api/session'
import type {TaskStatus, TraceEvent} from '../types/types'

export interface TraceState {
  events: Map<number, TraceEvent>
  status: TaskStatus
  requests: number
  complete: boolean
  failed: boolean
}

export function useTaskTrace() {
  const traces = reactive(new Map<string, TraceState>())

  function forTask(taskId: string): TraceState {
    if (!traces.has(taskId)) {
      traces.set(taskId, {
        events: new Map(), status: 'running', requests: 0, complete: false, failed: false,
      })
    }
    return traces.get(taskId)!
  }

  function receive(event: TraceEvent): void {
    forTask(event.task_id).events.set(event.seq, event)
  }

  async function load(sessionId: string, taskId: string, terminal?: TaskStatus): Promise<void> {
    const trace = forTask(taskId)
    if (terminal) trace.status = terminal
    if (trace.complete || (trace.requests && !terminal)) return
    trace.requests++
    trace.failed = false
    try {
      const snapshot = await fetchTaskTrace(sessionId, taskId)
      for (const event of snapshot.events) {
        // 旧服务的快照没有位置，保留实时收到的同一事件。
        if (event.reasoning_offset != null || !trace.events.has(event.seq)) trace.events.set(event.seq, event)
      }
      if (snapshot.status !== 'running') {
        trace.status = snapshot.status
        trace.complete = true
        trace.failed = false
      }
    } catch {
      if (!trace.complete) trace.failed = true
    } finally {
      trace.requests--
    }
  }

  return {traces, receive, load}
}
