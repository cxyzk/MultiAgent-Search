// 前端消息列表里的一条
export type MessageKind = 'user' | 'assistant' | 'error'

// 知识库检索命中的片段来源（后端 kb_search 的 citations 字段）
export interface Citation {
  title: string
  chunk_id: number
  score: number
}

export interface MemoryUpdate {
  action: string
  kind: string
  name: string
  value: string
}

export interface UsageInfo {
  memories?: {kind: string; name: string; value: string; date: string; urls?: string[]; session_id?: string}[] | null
  memory_updates?: MemoryUpdate[] | null
  calls: number             // 本任务 LLM 调用次数
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cache_hit_tokens: number  // 上下文缓存命中（计费更低）
  llm_latency_ms: number    // 本任务累计 LLM 耗时（毫秒，含工具轮）
  reasoning_latency_ms?: number  // 其中有思考的调用耗时
  thinking_ms?: number     // 开始 → 首个回答 token（"已思考（用时 N 秒）"，比 LLM 总耗时短）
}

export interface ChatMessage {
  id: number
  messageId?: number
  kind: MessageKind
  text: string
  taskId?: string
  hasTrace?: boolean
  taskStatus?: TaskStatus
  streaming?: boolean
  stopped?: boolean
  citations?: Citation[]   // 仅 assistant 消息可能带，渲染"参考片段"
  usage?: UsageInfo        // 仅 assistant 最终回答可能带，渲染用量小字
  reasoning?: string       // 本次回答的思考过程（reasoning_content），折叠展示在气泡上方
  reasoningSeconds?: number // 本次任务的 LLM 耗时（秒），用于"已思考（用时 N 秒）"
}

export type TaskStatus = 'running' | 'done' | 'error' | 'interrupted'
export type TraceStatus = TaskStatus | 'partial' | 'empty' | 'timeout'

export interface TraceEvent {
  type: 'trace'
  task_id: string
  seq: number
  reasoning_offset?: number | null
  step_id: string
  parent_step_id: string | null
  agent: string
  step: string
  status: TraceStatus
  duration_ms?: number | null
  count?: number | null
  detail?: string | null
  args?: string | null
  output?: string | null
  sources?: {title?: string; url: string; domain?: string}[] | null
  error?: string | null
}

export interface TaskTrace {
  status: TaskStatus
  events: TraceEvent[]
}

// 后端 sse 推送的事件：按 type 可辨识的联合类型，和后端协议一一对应
export type ServerEvent =
  | { type: 'started'; query: string; task_id: string; last_id?: string }
  | { type: 'checkpoint'; task_id: string; content: string; reasoning: string; citations: Citation[] }
  | TraceEvent
  | { type: 'progress'; round: number; tools: string[]; args?: string[]; task_id: string }
  | { type: 'tool_result'; tool: string; task_id: string }
  | { type: 'citations'; tool: string; items: Citation[]; task_id: string }
  | { type: 'result'; content: string; task_id: string; usage?: UsageInfo }
  | { type: 'stopped'; content: string; task_id: string }
  | { type: 'error'; error: string; task_id: string }
  | { type: 'token'; delta: string; task_id: string }
  | { type: 'reasoning'; delta: string; task_id: string }
