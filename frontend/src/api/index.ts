import axios, {isAxiosError} from 'axios'
import {ta} from '../i18n/accounts'
import type {TaskStatus, TaskTrace, UsageInfo} from '../types/types'

const request = axios.create({
    baseURL: '/api',
    headers: {'X-Requested-With': 'MultiAgent-Search'},
    timeout: 10_000,
})

request.interceptors.request.use(config => {
    config.headers['X-Timezone'] =
        Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Shanghai'
    return config
})

let refreshing: Promise<unknown> | undefined
request.interceptors.response.use(r => r, async error => {
    const config = error.config
    if (error.response?.status !== 401 || !config || config.retried ||
        ['/auth/login', '/auth/logout', '/auth/refresh'].includes(config.url)) throw error
    config.retried = true
    refreshing ??= request.post('/auth/refresh').finally(() => { refreshing = undefined })
    await refreshing
    return request(config)
})

// 账号
export interface Account {
  id: number
  email: string
  display_name: string
  role: 'admin' | 'user'
}

export interface ManagedUser extends Account {
  is_active: boolean
}

export function accountError(e: unknown): string {
  if (!isAxiosError(e)) return ta('failed')
  switch (e.response?.status) {
    case 409: return ta('duplicate')
    case 422: return ta('invalid')
    case 429: return ta('limited')
    case 403: return ta('forbidden')
    case 400: return ta('badCaptcha')
    default: return ta('failed')
  }
}

// 会话与任务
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
    id: number
    role: 'user' | 'assistant'
    content: string
    created_at: string
    task_id?: string | null
    task_status?: TaskStatus | null
    has_trace?: boolean
    reasoning?: string | null
    usage?: UsageInfo | null
    stopped?: boolean
}

export interface MessagePage {
    items: SessionMessage[]
    next_cursor: number | null
    has_more: boolean
}

export async function fetchMessages(sessionId: string, before?: number | null): Promise<MessagePage> {
    const {data} = await request.get<MessagePage>(`/session/${sessionId}/messages`, {
        params: before ? {before} : undefined,
    })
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

// 知识库
export interface KbDocumentItem {
    id: string
    title: string
    source: string | null
    created_at: string
    chunk_count: number        // 列表接口返回数量
}

export interface KbChunk {
    seq: number
    content: string
}

export interface KbDocumentDetail {
    id: string
    title: string
    source: string | null
    created_at: string
    chunks: KbChunk[]          // 详情接口返回数组
}

export interface KbUploadResult {
    id: string
    title: string
    chunks: number
}

export interface KbHit {
    chunk_id: number
    document_id: string
    title: string
    content: string
    score: number
}

export async function fetchDocuments(): Promise<KbDocumentItem[]> {
    const {data} = await request.get<KbDocumentItem[]>('/kb/documents')
    return data
}

export async function fetchDocument(docId: string): Promise<KbDocumentDetail> {
    const {data} = await request.get<KbDocumentDetail>(`/kb/documents/${docId}`)
    return data
}

export async function deleteDocument(docId: string): Promise<void> {
    await request.delete(`/kb/documents/${docId}`)
}

// ★ 上传必须是 FormData；不要手动设 Content-Type，浏览器要自己写 boundary
export async function uploadFile(file: File, title?: string): Promise<KbUploadResult> {
    const form = new FormData()
    form.append('file', file)
    if (title) form.append('title', title)
    const {data} = await request.post<KbUploadResult>('/kb/documents', form)
    return data
}

export async function uploadText(content: string, title?: string): Promise<KbUploadResult> {
    const form = new FormData()
    form.append('content', content)
    if (title) form.append('title', title)
    const {data} = await request.post<KbUploadResult>('/kb/documents', form)
    return data
}

export async function searchKb(query: string, topK = 5) {
    // ★ 这个接口是 POST + JSON，不是 GET
    const {data} = await request.post<{ query: string; hits: KbHit[] }>('/kb/search', {
        query,
        top_k: topK,
    })
    return data
}

export default request
