import request from './index'
import type {TaskStatus, TaskTrace, UsageInfo} from '../types/types'

export interface TaskSubmitResponse {
    task_id: string,
    session_id: string
}

export interface TaskOptions {
    deep_think?: boolean
    search_preference?: 'prefer_search'
}

export async function submitTask(query: string, sessionId: string | null,
                                 options: TaskOptions = {}): Promise<TaskSubmitResponse> {
    const {data} = await request.post<TaskSubmitResponse>('/task', {
        query,
        session_id: sessionId ?? undefined,
        ...options,
    })
    return data
}

export interface SessionMessage {
    role: 'user' | 'assistant'
    content: string
    created_at: string
    task_id?: string | null
    has_trace?: boolean
    reasoning?: string | null
    usage?: UsageInfo | null
    stopped?: boolean
}

export async function fetchMessages(sessionId: string): Promise<SessionMessage[]> {
    const {data} = await request.get<SessionMessage[]>(`/session/${sessionId}/messages`)
    return data
}


export interface SessionItem {
    id: string
    title: string
    updated_at: string
}

export async function fetchSessions(): Promise<SessionItem[]> {
    const {data} = await request.get<SessionItem[]>('/session')
    return data
}

export async function deleteSession(sessionId: string): Promise<void> {
    await request.delete(`/session/${sessionId}`)
}

//重命名会话
export async function renameSession(sessionId: string, title: string): Promise<string> {
    const {data} = await request.patch<{ok: boolean; title: string}>(`/session/${sessionId}`, {title})
    return data.title
}

export interface TaskItem {
    id: string
    status: TaskStatus
    query: string
    error: string | null
    created_at: string
    finished_at: string | null
    deep_think: boolean | null
    interrupt_reason: string | null
}

export async function fetchTasks(sessionId: string): Promise<TaskItem[]> {
    const {data} = await request.get<TaskItem[]>(`/session/${sessionId}/tasks`)
    return data
}

export async function fetchTaskTrace(sessionId: string, taskId: string): Promise<TaskTrace> {
    const {data} = await request.get<TaskTrace>(`/session/${sessionId}/tasks/${taskId}/trace`)
    return data
}

export async function retryTask(sessionId: string, lastId: string): Promise<TaskSubmitResponse> {
    const {data} = await request.post<TaskSubmitResponse>(`/session/${sessionId}/tasks/${lastId}/retry`)
    return data
}

export async function stopTask(sessionId: string, taskId: string): Promise<TaskItem['status']> {
    const {data} = await request.post<{task_id: string; status: TaskItem['status']}>(
        `/session/${sessionId}/tasks/${taskId}/stop`,
    )
    return data.status
}
