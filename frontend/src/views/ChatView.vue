<template>
  <div ref="shellEl" class="app-shell" :class="{ 'is-mobile': isMobile }">

    <!-- 移动端抽屉遮罩：点一下收起侧边栏 -->
    <div
        v-if="isMobile && drawerOpen"
        class="drawer-mask"
        @click="onDrawerMask"
    ></div>

    <aside
        class="sidebar"
        :inert="isMobile && !drawerOpen"
        :class="{ collapsed: !isMobile && sidebarCollapsed, 'drawer-open': drawerOpen }"
    >
      <!-- 内层锁死 261px：折叠动画期间只被外层裁切，子元素完全不重排 -->
      <div class="sidebar-inner">
        <div class="sider-title">
          <span>MultiAgent-Search</span>
        </div>

        <div
            ref="sessionListEl"
            class="session-scroll"
            @scroll.passive="onSessionListScroll"
        >
          <div v-for="g in sessionGroups" :key="g.label" class="session-group">
            <div class="session-group-label">{{ g.label }}</div>
            <ul class="session-list">
              <li
                  v-for="s in g.items"
                  :key="s.id"
                  class="session-item"
                  :class="{ active: s.id === sessionId }"
                  @click="onSessionClick($event, s.id)"
                  @touchstart.passive="onItemTouchStart($event, s)"
                  @touchmove.passive="onItemTouchMove"
                  @touchend.passive="onItemTouchEnd"
                  @touchcancel.passive="onItemTouchEnd"
              >
                <span class="session-title">{{ s.title || t('chat.newSession') }}</span>
                <button
                    class="more-btn"
                    type="button"
                    :aria-label="t('chat.moreActions')"
                    aria-haspopup="menu"
                    :aria-expanded="menu.visible && menu.session?.id === s.id"
                    @click.stop="toggleMenu($event, s)"
                >
                  <svg class="more-icon" viewBox="0 0 24 24" fill="currentColor">
                    <circle cx="5" cy="12" r="2"/>
                    <circle cx="12" cy="12" r="2"/>
                    <circle cx="19" cy="12" r="2"/>
                  </svg>
                </button>
              </li>
            </ul>
          </div>
        </div>
      </div>

      <div class="account-bar">
        <Transition name="account-pop">
          <div v-if="accountMenu" class="account-popover" role="menu" @click.stop @keydown.escape="accountMenu = false">
            <button class="account-menu-item personalize" type="button" role="menuitem" @click="openSettings">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
                <path d="M3 7h4m5 0h9M3 17h9m5 0h4"/><circle cx="9.5" cy="7" r="2.5"/><circle cx="14.5" cy="17" r="2.5"/>
              </svg>
              <span>{{ t('chat.settings') }}</span>
            </button>
            <button class="account-menu-item" type="button" role="menuitem" @click="onLogout">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M9 4H6.5A2.5 2.5 0 0 0 4 6.5v11A2.5 2.5 0 0 0 6.5 20H9"/>
                <path d="M15.5 8.5 19 12l-3.5 3.5"/>
                <path d="M19 12H9.5"/>
              </svg>
              <span>{{ t('chat.logout') }}</span>
            </button>
          </div>
        </Transition>
        <button
            class="account-card"
            :aria-label="t('chat.accountMenu', { name: account.display_name })"
            type="button"
            aria-haspopup="menu"
            :aria-expanded="accountMenu"
            @click.stop="toggleAccountMenu"
            @keydown.escape="accountMenu = false"
        >
          <span class="account-avatar" aria-hidden="true">{{ account.display_name.slice(0, 1).toUpperCase() }}</span>
          <span class="account-meta">
            <span class="account-name" :title="account.display_name">{{ account.display_name }}</span>
          </span>
          <svg class="account-more" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <circle cx="5" cy="12" r="1.7"/>
            <circle cx="12" cy="12" r="1.7"/>
            <circle cx="19" cy="12" r="1.7"/>
          </svg>
        </button>
        <button class="compose-btn" type="button" :title="t('chat.createSession')" :aria-label="t('chat.createSession')" @click="createSession">
          <NewChatIcon/>
        </button>
      </div>

      <!-- 桌面端折叠时内层不可交互，展开按钮保留在外层。 -->
      <button
          v-if="!isMobile"
          class="collapse-btn"
          type="button"
          :title="sidebarCollapsed ? t('chat.expandSidebar') : t('chat.collapseSidebar')"
          @click="sidebarCollapsed = !sidebarCollapsed"
      >
        <ViewBoxIcon/>
      </button>

      <Teleport to="body">
        <div
            v-if="menu.visible"
            ref="menuEl"
            class="context-menu"
            role="menu"
            :style="{ left: menu.x + 'px', top: menu.y + 'px' }"
            @click.stop
            @contextmenu.prevent
        >
          <div class="menu-item" role="menuitem" @click="onRename">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
                 stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>
            </svg>
            <span>{{ t('chat.rename') }}</span>
          </div>
          <div class="menu-item danger" role="menuitem" @click="onDelete">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
                 stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M4 7h16"/>
              <path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>
              <path d="M6.5 7 7.4 19.1A1.5 1.5 0 0 0 8.9 20.5h6.2a1.5 1.5 0 0 0 1.5-1.4L17.5 7"/>
              <path d="M10 11v6"/>
              <path d="M14 11v6"/>
            </svg>
            <span>{{ t('common.delete') }}</span>
          </div>
        </div>
      </Teleport>
    </aside>

    <div class="app-body" :inert="isMobile && (drawerOpen || !!route.meta.settings)">
      <header class="app-header">
        <!-- 移动端：悬浮毛玻璃菜单按钮 -->
        <button
            v-if="isMobile"
            class="drawer-toggle glass-pill"
            type="button"
            :aria-label="t('chat.openMenu')"
            @click="drawerOpen = true"
        >
          <MobileMenuIcon/>
        </button>
        <div v-if="!isMobile" class="session-title">{{ sessionTitle }}</div>
        <div v-if="!isMobile && sessionId" class="header-meta">
          <span class="status-dot" :class="connected ? 'on' : 'off'"></span>
          <span>{{ connected ? t('chat.connected') : t('chat.disconnected') }}</span>
          <span class="session-id">#{{ sessionId }}</span>
        </div>
        <!-- 移动端：右侧悬浮毛玻璃胶囊（新建会话 + 当前会话操作） -->
        <div v-if="isMobile" class="mobile-top-actions glass-pill">
          <button
              class="mobile-top-btn"
              type="button"
              :title="t('chat.createSession')"
              :aria-label="t('chat.createSession')"
              @click="createSession"
          >
            <NewChatIcon/>
          </button>
          <button
              v-if="currentSession"
              class="mobile-top-btn"
              type="button"
              :aria-label="t('chat.moreActions')"
              aria-haspopup="menu"
              :aria-expanded="menu.visible && menu.session?.id === currentSession.id"
              @click.stop="toggleMenu($event, currentSession)"
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <circle cx="12" cy="5.5" r="1.8"/>
              <circle cx="12" cy="12" r="1.8"/>
              <circle cx="12" cy="18.5" r="1.8"/>
            </svg>
          </button>
        </div>
      </header>
      <div class="chat-app" :class="{'chat-app-empty': emptyChat}">
        <main ref="listEl" class="message-list" :class="{folding: !!foldScroll}"
              @wheel.passive="cancelFoldScroll" @touchmove.passive="cancelFoldScroll">
          <div ref="innerEl" class="message-inner">
            <p v-if="loadingOlder" class="history-status" role="status">{{ t('chat.loadingOlder') }}</p>
            <p v-else-if="olderError" class="history-status" role="alert">
              {{ t('chat.loadOlderFailed') }}
              <button type="button" @click="loadOlder">{{ t('common.retry') }}</button>
            </p>
            <ChatBubble v-for="m in visibleMessages" :key="m.id" :msg="m" :mobile="isMobile"
                        :trace="m.taskId && m.kind !== 'user' ? taskTraces.get(m.taskId) : undefined"
                        @preview="onPreview" @load-trace="loadTrace" @resize-thinking="preserveReadingPosition">
              <template #retry>
                <button v-if="retryId && m.taskId === retryId && !running" type="button" class="retry-answer"
                        :disabled="!connected || retrying" @click="retryLast">
                  <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor"
                       stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path d="M3 5v6h6M3 11a9 9 0 1 1 2.4 7.2"/>
                  </svg>
                  {{ retrying ? t('chat.retrying') : connected ? t('chat.regenerate') : t('chat.waitingConnection') }}
                </button>
              </template>
            </ChatBubble>
            <div v-if="notice" class="notice" role="status">{{ notice }}</div>
            <h1 v-if="emptyChat" class="empty-hint">
              {{ emptyHint }}
            </h1>
          </div>
        </main>

        <form class="input-bar" :style="{'--scroll-gutter': scrollGutter + 'px'}" @submit.prevent="handleSend">
          <button v-if="!stickToBottom && !emptyChat" type="button" class="jump-bottom"
                  :class="{ 'is-running': running }"
                  :title="t('chat.scrollToBottom')" :aria-label="t('chat.scrollToBottom')" @click="scrollToBottom">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="m6 9 6 6 6-6" stroke="currentColor" stroke-width="1.8"
                    stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </button>
          <textarea
              v-model="input"
              class="chat-input"
              :placeholder="t('chat.inputPlaceholder')"
              :disabled="!!sessionId && !connected"
              rows="2"
              @keydown.enter="onComposerEnter"
          ></textarea>

          <div class="input-toolbar">
            <ComposerOptions v-model:deep-think="deepThink" v-model:prefer-web-search="preferWebSearch"/>

            <button v-if="running"
                class="send-btn"
                type="button"
                :aria-label="stopping ? t('chat.stopping') : t('chat.stopGenerating')"
                :title="stopping ? t('chat.stopping') : t('chat.stopGenerating')"
                :disabled="stopping || !activeTask"
                @click="handleStop"
            >
              <span class="stop-symbol" aria-hidden="true"></span>
            </button>
            <button v-else
                class="send-btn"
                type="submit"
                :aria-label="t('chat.send')"
                :disabled="!input.trim() || (!!sessionId && !connected)"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true"
                   stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 20.75V3.25M5.6 9.65 12 3.25l6.4 6.4"/>
              </svg>
            </button>
          </div>
        </form>

      </div>
    </div>
    <PromptDialog
        :open="renameDialog.open"
        :title="t('chat.renameDialogTitle')"
        :initial="renameDialog.session?.title || ''"
        :confirm-text="t('chat.rename')"
        @confirm="onRenameConfirm"
        @cancel="renameDialog.open = false"
    />
    <ConfirmDialog
        :open="deleteDialog.open"
        :title="t('chat.deleteDialogTitle')"
        :message="t('chat.deleteDialogMsg', { title: deleteDialog.session?.title || t('chat.newSession') })"
        :confirm-text="t('common.delete')"
        @confirm="onDeleteConfirm"
        @cancel="deleteDialog.open = false"
    />
    <RouterView v-if="route.meta.settings" :account="account" :mobile="isMobile" :drawer-open="drawerOpen"
                @open-menu="drawerOpen = true"/>
    <HtmlPreview :open="preview.open" :code="preview.code" @close="preview.open = false"/>

  </div>
  <Toast/>
</template>


<script setup lang="ts">
import type {Account} from '../api'
const props = defineProps<{account: Account}>()
const emit = defineEmits<{logout: []}>()
import {ref, shallowRef, computed, watch, nextTick, onMounted, onUnmounted} from 'vue'
import {t} from '../i18n'
import {fetchMessages, fetchSessions, fetchTasks, submitTask, deleteSession, renameSession, retryTask, stopTask} from '../api'
import type {SessionMessage} from '../api'
import type {SessionItem} from '../api'
import Toast from '../components/Toast.vue'
import {toast} from '../composables/useToast'
import {useChatStream} from '../composables/useChatStream'
import {useTaskTrace} from '../composables/useTaskTrace'
import {hapticTap} from '../utils/haptic'
import {isAxiosError} from 'axios'
import type {ChatMessage, Citation, ServerEvent, TaskStatus} from '../types/types'
import ChatBubble from '../components/ChatBubble.vue'
import HtmlPreview from '../components/HtmlPreview.vue'
import NewChatIcon from '../components/NewChatIcon.vue'
import MobileMenuIcon from '../components/MobileMenuIcon.vue'
import {useRoute, useRouter} from 'vue-router'
import {ctrlEnter, settingsMobileQuery} from '../config/settings'
import ComposerOptions from '../components/ComposerOptions.vue'

const messages = ref<ChatMessage[]>([])
const input = ref('')
const running = ref(false)
const reasoningText = ref('')
const deepThink = ref(localStorage.getItem('tool_deep_think') === '1')
watch(deepThink, (v) => localStorage.setItem('tool_deep_think', v ? '1' : '0'))

const preferWebSearch = ref(false)

function onComposerEnter(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229 || event.shiftKey || event.altKey) return
  if ((event.ctrlKey || event.metaKey) !== ctrlEnter.value) return
  event.preventDefault()
  if (!event.repeat) void handleSend()
}

const listEl = ref<HTMLElement | null>(null)
const scrollGutter = ref(0)
const innerEl = ref<HTMLElement | null>(null)
const streamingText = ref('')
let pendingText = ''
let pendingReasoning = ''
let streamUpdate: number | undefined

function clearStreamUpdate(): void {
  if (streamUpdate !== undefined) window.cancelAnimationFrame(streamUpdate)
  streamUpdate = undefined
  pendingText = ''
  pendingReasoning = ''
}

function flushStreamUpdate(): void {
  streamingText.value += pendingText
  reasoningText.value += pendingReasoning
  clearStreamUpdate()
}

function queueStreamUpdate(): void {
  if (streamUpdate === undefined) {
    // 同一帧收到的增量一起渲染，避免固定等待造成文字成批跳出。
    streamUpdate = window.requestAnimationFrame(flushStreamUpdate)
  }
}

// 保留同一个气泡实例，流结束时只替换正文和元数据。
const draftId = ref(-1)
const visibleMessages = computed<ChatMessage[]>(() => running.value ? [
  ...messages.value,
  {
    id: draftId.value,
    kind: 'assistant',
    taskId: activeTask.value || undefined,
    text: streamingText.value,
    reasoning: reasoningText.value || undefined,
    streaming: true,
  },
] : messages.value)
// ★ 新增：中断提示（用 ref 而不是 push 消息——重连时幂等，不会累积）
const notice = ref('')
const retryId = ref('')
const retrying = ref(false)
// 已有会话的历史还在加载：此时不能当成空白新会话（否则刷新会闪一下欢迎页）
const historyLoading = ref(false)
const emptyChat = computed(() => !historyLoading.value && visibleMessages.value.length === 0 && !notice.value)
// 空会话欢迎语：每次新建 / 切换会话随机换一句，且不与上一句重复
const EMPTY_HINT_KEYS = ['chat.empty.0', 'chat.empty.1', 'chat.empty.2', 'chat.empty.3'] as const
const emptyHintIdx = ref(Math.floor(Math.random() * EMPTY_HINT_KEYS.length))
const emptyHint = computed(() => t(EMPTY_HINT_KEYS[emptyHintIdx.value]!))
function pickEmptyHint(): void {
  const next = (emptyHintIdx.value + 1 + Math.floor(Math.random() * (EMPTY_HINT_KEYS.length - 1))) % EMPTY_HINT_KEYS.length
  emptyHintIdx.value = next
}
const route = useRoute()
const router = useRouter()

function openSettings() {
  accountMenu.value = false
  drawerOpen.value = false
  if (route.meta.settings) return
  void router.push({name: 'settings', params: {section: isMobile.value ? '' : 'general'}, state: {fromChat: true}})
}
function onGlobalKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key === ',') {
    e.preventDefault()
    openSettings()
  }
}
const accountMenu = ref(false)
// ★ HTML 预览抽屉：哪段代码在跑。code 为空 = 从没打开过
const preview = ref<{ open: boolean; code: string }>({open: false, code: ''})

function onPreview(code: string): void {
  preview.value = {open: true, code}
}
// ★ 本轮累积的知识库引用，等 result 到达时挂到那条 assistant 消息上
let pendingCitations: Citation[] = []

const sessionPath = /^\/c\/([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})\/?$/i

function readSessionId(): string | null {
  return sessionPath.exec(route.path)?.[1]?.toLowerCase() ?? null
}

function writeSessionPath(id: string | null, replace: boolean): void {
  const path = id ? '/c/' + id : '/'
  if (route.meta.settings || route.path === path) return
  const target = {path, query: route.query, hash: route.hash}
  void (replace ? router.replace(target) : router.push(target))
}

// 每个标签页通过自己的 URL 恢复会话。
const sessionId = ref(readSessionId())
historyLoading.value = Boolean(sessionId.value)
writeSessionPath(sessionId.value, true)
localStorage.removeItem('session_id')

function onHistoryChange(): void {
  if (!route.meta.settings && readSessionId() !== sessionId.value) {
    switchSession(readSessionId(), true)
  }
}

// ★ 侧边栏的会话列表
const sessions = ref<SessionItem[]>([])
// 已有会话在列表还没拉回来 / 历史还没加载时不要显示"新会话"，避免刷新时闪错标题
const currentSession = computed(() =>
  sessionId.value ? sessions.value.find(s => s.id === sessionId.value) ?? null : null
)
const sessionTitle = computed(() => {
  if (!sessionId.value) return t('chat.newSession')
  return sessions.value.find(s => s.id === sessionId.value)?.title || ''
})

/** 会话按时间分组：今天 / 昨天 / 7天内 / 30天内 / 更早按年月（2026-09） */
const sessionGroups = computed(() => {
  const now = new Date()
  const dayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const yesterday = new Date(dayStart)
  yesterday.setDate(dayStart.getDate() - 1)
  const weekAgo = new Date(dayStart)
  weekAgo.setDate(dayStart.getDate() - 7)
  const monthAgo = new Date(dayStart)
  monthAgo.setDate(dayStart.getDate() - 30)

  // ISO 时间按浏览器本地日期分组，同时兼容升级前的空格分隔格式。
  const parse = (v: string): Date => new Date(v.includes('T') ? v : v.replace(' ', 'T'))

  // Map 保持插入顺序 —— sessions 本身已按 updated_at 倒序，分组不会乱
  const buckets = new Map<string, SessionItem[]>()
  for (const s of sessions.value) {
    const date = parse(s.updated_at)
    let label: string
    if (Number.isNaN(date.getTime())) label = t('chat.group.earlier')
    else if (date >= dayStart) label = t('chat.group.today')
    else if (date >= yesterday) label = t('chat.group.yesterday')
    else if (date >= weekAgo) label = t('chat.group.week')
    else if (date >= monthAgo) label = t('chat.group.month')
    else label = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`

    const arr = buckets.get(label)
    if (arr) arr.push(s)
    else buckets.set(label, [s])
  }
  return Array.from(buckets, ([label, items]) => ({label, items}))
})

const menu = ref<{ visible: boolean; x: number; y: number; session: SessionItem | null }>({
  visible: false,
  x: 0,
  y: 0,
  session: null,
})

// 菜单 DOM：渲染后量实际尺寸再做位置校正（手机上防止菜单超出屏幕）
const menuEl = ref<HTMLElement | null>(null)

// 会话列表滚动条：滚动时显现，停下 800ms 后隐藏（只控制显隐，颜色走全局变量）
const sessionListEl = ref<HTMLElement | null>(null)
let sessionListScrollTimer: number | undefined

function onSessionListScroll(): void {
  const el = sessionListEl.value
  if (!el) return
  el.style.setProperty('--session-top-opacity', String(Math.min(1, Math.max(0, el.scrollTop / 32))))
  el.classList.add('scrolling')
  window.clearTimeout(sessionListScrollTimer)
  sessionListScrollTimer = window.setTimeout(() => {
    el.classList.remove('scrolling')
  }, 800)
}


function closeMenu(): void {
  menu.value.visible = false
  accountMenu.value = false
}

/** 账号区：点击展开/收起退出登录菜单（与会话右键菜单互斥） */
function toggleAccountMenu(): void {
  menu.value.visible = false
  accountMenu.value = !accountMenu.value
}

function onLogout(): void {
  accountMenu.value = false
  emit('logout')
}

import ConfirmDialog from '../components/ConfirmDialog.vue'
import PromptDialog from '../components/PromptDialog.vue'

// 弹窗状态
const renameDialog = ref<{ open: boolean; session: SessionItem | null }>({open: false, session: null})
const deleteDialog = ref<{ open: boolean; session: SessionItem | null }>({open: false, session: null})

/** 把菜单定位到某个元素旁边（三点按钮和手机长按共用） */
async function openMenuAt(anchorEl: HTMLElement, session: SessionItem): Promise<void> {
  const anchor = anchorEl.getBoundingClientRect()
  const MARGIN = 8   // 距屏幕边缘的最小安全距离
  accountMenu.value = false

  // 先按"按钮下方左对齐"渲染，再测量实际宽高校正（菜单宽高随字体/内容变化，不能写死）
  menu.value = {
    visible: true,
    x: anchor.left,
    y: anchor.bottom + 4,
    session: session,
  }
  await nextTick()
  const menuElement = menuEl.value
  if (!menuElement) return
  const {width, height} = menuElement.getBoundingClientRect()

  // 右边界：超出就往左收
  let x = anchor.left
  if (x + width > window.innerWidth - MARGIN) {
    x = Math.max(MARGIN, window.innerWidth - width - MARGIN)
  }

  // 下方放不下：翻到按钮上方；上方也放不下：贴底边（保证整体可见）
  let y = anchor.bottom + 4
  if (y + height > window.innerHeight - MARGIN) {
    const above = anchor.top - height - 4
    y = above >= MARGIN ? above : window.innerHeight - height - MARGIN
  }

  menu.value.x = x
  menu.value.y = y
}

/** 桌面端：点三点按钮开关菜单 */
async function toggleMenu(event: MouseEvent, session: SessionItem): Promise<void> {
  if (menu.value.visible && menu.value.session?.id === session.id) {
    menu.value.visible = false
    return
  }
  await openMenuAt(event.currentTarget as HTMLElement, session)
}

// ===== 手机端长按会话：弹出重命名/删除 =====
const LONG_PRESS_MS = 500      // 按住多久算长按
const LONG_PRESS_MOVE = 10     // 手指移动超过这个距离就当成在滚动，取消长按

let longPressTimer: number | undefined
let longPressOrigin = {x: 0, y: 0}
// 长按已经弹过菜单，紧随其后的 click 要吃掉，否则会顺带切换会话/关掉菜单
let longPressFired = false

function onItemTouchStart(event: TouchEvent, session: SessionItem): void {
  if (!isMobile.value) return
  const touch = event.touches[0]
  if (!touch) return
  const el = event.currentTarget as HTMLElement

  longPressOrigin = {x: touch.clientX, y: touch.clientY}
  longPressFired = false
  window.clearTimeout(longPressTimer)
  longPressTimer = window.setTimeout(() => {
    longPressFired = true
    hapticTap(30)             // 复用 utils/haptic.ts，iOS 没有 Web 触觉 API 会静默跳过
    // ★ 用三点按钮做锚点，而不是整个 li —— 点按钮时菜单贴在按钮下方，
    //   长按如果拿 li 的 rect 会跑到左边去，两处位置就对不上。
    //   按钮在手机上虽然 opacity:0，但仍在布局里，rect 有效。
    const anchorEl = el.querySelector<HTMLElement>('.more-btn') ?? el
    void openMenuAt(anchorEl, session)
  }, LONG_PRESS_MS)
}

function onItemTouchMove(event: TouchEvent): void {
  const touch = event.touches[0]
  if (!touch) return
  const dx = Math.abs(touch.clientX - longPressOrigin.x)
  const dy = Math.abs(touch.clientY - longPressOrigin.y)
  if (dx > LONG_PRESS_MOVE || dy > LONG_PRESS_MOVE) {
    window.clearTimeout(longPressTimer)   // 在滚动列表，不是长按
  }
}

function onItemTouchEnd(): void {
  window.clearTimeout(longPressTimer)
}

function onSessionClick(event: MouseEvent, id: string): void {
  if (longPressFired) {
    longPressFired = false
    // 别让它冒泡到 document —— 那里的 closeMenu 会立刻把刚弹出的菜单关掉
    event.stopPropagation()
    return
  }
  if (isMobile.value) drawerOpen.value = false
  if (route.meta.settings) {
    // 主动选中会话才离开设置。路由变化后由 onHistoryChange 恢复会话。
    void router.push('/c/' + id)
    return
  }
  switchSession(id)
}


function onRename(): void {
  const s = menu.value.session
  menu.value.visible = false
  if (!s) return
  renameDialog.value = {open: true, session: s}
}

async function onRenameConfirm(title: string): Promise<void> {
  const s = renameDialog.value.session
  renameDialog.value.open = false
  if (!s) return
  try {
    const savedTitle = await renameSession(s.id, title)
    sessions.value = sessions.value.map((item) =>
      item.id === s.id ? {...item, title: savedTitle} : item,
    )
    toast.success(t('chat.toast.renamed'))
  } catch (e) {
    console.error('重命名失败', e)
    toast.error(t('chat.toast.renameFailed'))
  }
}

function onDelete(): void {
  const s = menu.value.session
  menu.value.visible = false
  if (!s) return
  deleteDialog.value = {open: true, session: s}
}

async function onDeleteConfirm(): Promise<void> {
  const s = deleteDialog.value.session
  deleteDialog.value.open = false
  if (!s) return
  try {
    await deleteSession(s.id)
  } catch (e) {
    console.error('删除会话失败', e)
    toast.error(t('chat.toast.deleteFailed'))
    return
  }
  sessions.value = sessions.value.filter((x) => x.id !== s.id)
  toast.success(t('chat.toast.deleted'))
  if (s.id === sessionId.value) {
    const next = sessions.value[0]
    switchSession(next?.id ?? null, true)
  }
}


import ViewBoxIcon from '../components/ViewBoxIcon.vue'

// 侧边栏折叠状态（读 localStorage，刷新后保持）
const sidebarCollapsed = ref(localStorage.getItem('sidebar_collapsed') === '1')
watch(sidebarCollapsed, (v) => {
  localStorage.setItem('sidebar_collapsed', v ? '1' : '0')
  if (v) accountMenu.value = false
})

// ★ 移动端：侧边栏做成抽屉。isMobile 决定是"抽屉"还是"常驻栏"的交互模型
const mobileQuery = window.matchMedia(settingsMobileQuery)
const isMobile = ref(mobileQuery.matches)
// ★ 抽屉是否打开（仅移动端生效）
const drawerOpen = ref(false)
const shellEl = ref<HTMLElement | null>(null)

// 部分浏览器只缩小可视视口，并在聚焦输入框时平移视口。
function syncViewport(): void {
  const shell = shellEl.value
  const viewport = window.visualViewport
  if (!shell || !viewport) return
  if (!isMobile.value || viewport.scale !== 1) {
    shell.style.removeProperty('--chat-height')
    shell.style.removeProperty('--chat-top')
    return
  }
  shell.style.setProperty('--chat-height', viewport.height + 'px')
  shell.style.setProperty('--chat-top', viewport.offsetTop + 'px')
}

function syncMobile(e: { matches: boolean }): void {
  isMobile.value = e.matches
  syncViewport()
  if (!e.matches) drawerOpen.value = false   // 切回桌面端时收起抽屉，避免遮罩残留
}

function onDrawerMask(): void {
  drawerOpen.value = false
}

// 移动端选中会话后自动收起抽屉（否则挡住聊天区）
// 切会话时顺手关掉预览：否则右边还跑着上一个会话的代码，容易看错
watch(sessionId, () => {
  if (isMobile.value) drawerOpen.value = false
  preview.value.open = false
})


function push(kind: 'user' | 'error', text: string, taskId?: string): void {
  messages.value.push({id: Date.now() + Math.random(), kind, text, taskId})
}

// 事件 → UI 的映射留在 App（和界面一起改最方便）；连接本身在 useChatStream 里
const activeTask = ref('')
const {traces: taskTraces, receive: receiveTrace, load: fetchTrace} = useTaskTrace()

function loadTrace(taskId: string, terminal?: TaskStatus): void {
  if (sessionId.value) void fetchTrace(sessionId.value, taskId, terminal)
}

const stopping = ref(false)
let lastFinishedTask = ''
let historyVersion = 0
let restoreRequest = 0   // 只让最新一次 restoreHistory 负责收尾加载态
function handleEvent(msg: ServerEvent): void {
  if (msg.task_id === lastFinishedTask) return
  if (msg.type === 'checkpoint') {
    if (activeTask.value && activeTask.value !== msg.task_id) return
    activeTask.value = msg.task_id
    running.value = true
    clearStreamUpdate()
    streamingText.value = msg.content
    reasoningText.value = msg.reasoning
    pendingCitations = msg.citations
    notice.value = ''
    retryId.value = ''
    return
  }
  if (msg.type === 'started') {
    if (activeTask.value === msg.task_id) return
    activeTask.value = msg.task_id
    historyVersion++
    running.value = true
    clearStreamUpdate()
    streamingText.value = ''
    reasoningText.value = ''
    pendingCitations = []
    notice.value = ''
    retryId.value = ''
    if (msg.last_id) {
      // 所有标签页复用同一条提问，只替换上一次生成的内容。
      const question = messages.value.find(m => m.taskId === msg.last_id && m.kind === 'user')
      messages.value = messages.value.filter(m => m.taskId !== msg.last_id || m === question)
      if (question) question.taskId = msg.task_id
      taskTraces.delete(msg.last_id)
    }
    if (!msg.last_id || !messages.value.some(m => m.kind === 'user' && m.taskId === msg.task_id)) {
      push('user', msg.query, msg.task_id)
    }
    return
  }
  if (activeTask.value && activeTask.value !== msg.task_id) return
  if (msg.type === 'result' || msg.type === 'error' || msg.type === 'stopped') {
    historyVersion++
    lastFinishedTask = msg.task_id
    activeTask.value = ''
    stopping.value = false
    const status: TaskStatus = msg.type === 'result' ? 'done' : msg.type === 'stopped' ? 'interrupted' : 'error'
    loadTrace(msg.task_id, status)
  }
  switch (msg.type) {
    case 'trace':
      // 在工具事件前提交同一帧内尚未显示的思考文本。
      if (pendingReasoning) flushStreamUpdate()
      receiveTrace({...msg, reasoning_offset: msg.reasoning_offset ?? reasoningText.value.length})
      if (msg.seq > 1 && !taskTraces.get(msg.task_id)?.events.has(msg.seq - 1)) {
        loadTrace(msg.task_id)
      }
      break
    case 'progress':
    case 'tool_result':
      break
    case 'citations':
      // 只暂存，等 result 时随最终回答一起展示；按 chunk_id 去重（多轮检索可能重复命中）
      for (const citation of msg.items) {
        if (!pendingCitations.some((item) => item.chunk_id === citation.chunk_id)) {
          pendingCitations.push(citation)
        }
      }
      break
    case 'reasoning':
      pendingReasoning += msg.delta
      if (!reasoningText.value) flushStreamUpdate()
      else queueStreamUpdate()
      break
    case 'token':
      pendingText += msg.delta
      // 首段正文立即显示，后续增量合并渲染。
      if (!streamingText.value) flushStreamUpdate()
      else queueStreamUpdate()
      break
    case 'result':
    case 'stopped':
      flushStreamUpdate()
      const usage = msg.type === 'result' ? msg.usage : undefined
      messages.value.push({
        id: draftId.value,
        kind: 'assistant',
        taskId: msg.task_id,
        taskStatus: msg.type === 'stopped' ? 'interrupted' : 'done',
        hasTrace: Boolean(taskTraces.get(msg.task_id)?.events.size) || Boolean(reasoningText.value),
        text: msg.content,
        citations: pendingCitations.length ? pendingCitations : undefined,
        usage,
        stopped: msg.type === 'stopped',
        reasoning: reasoningText.value || undefined,
        reasoningSeconds: usage?.thinking_ms
            ? Math.max(1, Math.round(usage.thinking_ms / 1000))
            : undefined,
      })
      draftId.value--
      pendingCitations = []
      reasoningText.value = ''
      streamingText.value = ''
      running.value = false
      void loadSessions()   // 标题/排序变了，刷新侧边栏
      break
    case 'error':
      retryId.value = msg.task_id
      notice.value = ''
      flushStreamUpdate()
      messages.value.push({
        id: draftId.value, kind: 'error', text: msg.error,
        taskId: msg.task_id, taskStatus: msg.error === '任务已中断' ? 'interrupted' : 'error',
        hasTrace: Boolean(taskTraces.get(msg.task_id)?.events.size) || Boolean(reasoningText.value),
        reasoning: reasoningText.value || undefined,
      })
      draftId.value--
      pendingCitations = []
      reasoningText.value = ''
      streamingText.value = ''
      running.value = false
      break
  }
}

const {connected, connect, disconnect} = useChatStream({
  onOpen: restoreHistory,   // 每次（重）连成功都对齐一次历史
  onEvent: handleEvent,     // 解析后的事件原样交回来
})

// ★ 拉会话列表
async function loadSessions(): Promise<void> {
  try {
    sessions.value = await fetchSessions()
  } catch (e) {
    console.error('加载会话列表失败', e)
  }
}

function createSession(): void {
  drawerOpen.value = false
  input.value = ''
  if (route.meta.settings) {
    void router.push('/')
    return
  }
  switchSession(null)
}

let navigation = 0
function switchSession(id: string | null, replace = false): void {
  writeSessionPath(id, replace)
  if (id === sessionId.value && id !== null) return
  foldScroll.value = undefined
  pickEmptyHint()
  restoreRequest++   // 作废上一个会话仍在途的历史请求，避免误清新会话的加载态
  navigation++
  stickToBottom.value = true
  clearStreamUpdate()
  activeTask.value = ''
  stopping.value = false
  lastFinishedTask = ''
  retryId.value = ''
  retrying.value = false
  sessionId.value = id
  historyLoading.value = Boolean(id)
  historyCursor.value = null
  historyHasMore.value = false
  loadingOlder.value = false
  olderError.value = false
  // 立刻清掉上一个会话的界面状态。否则在 restoreHistory 返回之前，
  // 旧会话的消息还挂在屏幕上，看起来像"切不过去"。
  messages.value = []
  taskTraces.clear()
  streamingText.value = ''
  reasoningText.value = ''
  notice.value = ''
  pendingCitations = []
  running.value = false
  if (id) connect(id)
  else disconnect()
}

const historyCursor = ref<number | null>(null)
const historyHasMore = ref(false)
const loadingOlder = ref(false)
const olderError = ref(false)

function toChatMessages(data: SessionMessage[], options: {
  activeTask?: string
  failedTask?: string
} = {}): ChatMessage[] {
  const traced = new Set(data.filter(m => m.has_trace && m.task_id).map(m => m.task_id))
  const answered = new Set(data.filter(m => m.role === 'assistant').map(m => m.task_id))
  const history: ChatMessage[] = []
  for (const m of data) {
    // 回答落库早于任务完成，运行中只显示流式气泡。
    if (m.role === 'assistant' && m.task_id === options.activeTask) continue
    const hasTrace = Boolean(m.task_id && traced.has(m.task_id))
    const taskStatus = m.task_status ?? undefined
    history.push({
      id: m.id,
      messageId: m.id,
      kind: m.role,
      text: m.content,
      taskId: m.task_id ?? undefined,
      taskStatus,
      hasTrace: m.role === 'assistant' && hasTrace,
      reasoning: m.reasoning || undefined,
      reasoningSeconds: m.usage?.thinking_ms
          ? Math.max(1, Math.round(m.usage.thinking_ms / 1000))
          : undefined,
      usage: m.usage || undefined,
      stopped: m.stopped,
    })
    if (m.role === 'user' && m.task_id && hasTrace && !answered.has(m.task_id)
        && m.task_id !== options.activeTask && m.task_id !== options.failedTask) {
      history.push({
        id: -m.id, kind: 'assistant', text: '', taskId: m.task_id, hasTrace, taskStatus,
      })
    }
  }
  return history
}

async function restoreHistory() {
  const version = ++historyVersion
  const request = ++restoreRequest
  const target = sessionId.value        // 拍下本次请求对应的会话
  if (!target) return
  try {
    // 历史和任务状态一起查
    const [initial, tasks] = await Promise.all([
      fetchMessages(target),
      fetchTasks(target),
    ])
    // 任务可能在两次查询之间刚完成，补取缺失的最终回答。
    const latest = tasks[0]
    const missingAnswer = latest?.status === 'done'
        && !initial.items.some(m => m.task_id === latest.id && m.role === 'assistant')
    const missingQuestion = latest && !initial.items.some(m => m.task_id === latest.id && m.role === 'user')
    const page = missingAnswer || missingQuestion ? await fetchMessages(target) : initial
    const data = page.items
    // 期间又切了会话 → 这次结果作废，否则会用旧会话的内容覆盖新会话
    if (target !== sessionId.value || version !== historyVersion || request !== restoreRequest) return
    activeTask.value = tasks.find(t => t.status === 'running')?.id ?? ''
    running.value = Boolean(activeTask.value)
    const stopped = latest?.status === 'interrupted'
        && (latest.interrupt_reason === 'user_stop' || latest.error === '已停止')
    const failed = latest?.status === 'error' || (latest?.status === 'interrupted' && !stopped)
    const traced = new Set(data.filter(m => m.has_trace && m.task_id).map(m => m.task_id))
    const answered = new Set(data.filter(m => m.role === 'assistant').map(m => m.task_id))
    const history = toChatMessages(data, {
      activeTask: activeTask.value,
      failedTask: failed ? latest.id : undefined,
    })
    if (failed) {
      history.push({
        id: -1, kind: 'error', text: latest.error ?? '', taskId: latest.id,
        taskStatus: latest.status, hasTrace: traced.has(latest.id) && !answered.has(latest.id),
      })
    }
    // 重连时保留已经上拉出来的更早消息，只替换最近这一页。
    const oldest = data[0]?.id
    const kept = oldest == null ? [] : messages.value.filter(m =>
      m.messageId != null && m.messageId < oldest && m.kind !== 'error')
    messages.value = [...kept, ...history]
    if (!kept.length) {
      historyCursor.value = page.next_cursor
      historyHasMore.value = page.has_more
    }
    olderError.value = false
    for (const task of tasks) {
      if (task.status === 'running') loadTrace(task.id)
      else if (taskTraces.has(task.id)) loadTrace(task.id, task.status)
    }
    // 只允许手动重试最近一次意外中断或失败的任务。
    if (!running.value) {
      stopping.value = false
      lastFinishedTask = latest?.id ?? ''
      clearStreamUpdate()
      streamingText.value = ''
      reasoningText.value = ''
    }
    notice.value = stopped && !data[data.length - 1]?.stopped ? t('common.stopped') : ''
    retryId.value = failed ? latest.id : ''
    // messages 被整体替换、高度已变，重新贴底
    stickToBottom.value = true
    await nextTick()
    scrollToBottom()
  } finally {
    // 即使请求失败 / 被新的事件作废，也要退出加载态，否则页面会一直空白；
    // 但切走会话或已有更新的恢复请求时，由它们自己收尾
    if (request === restoreRequest && target === sessionId.value) {
      historyLoading.value = false
      await fillHistory()
    }
  }
}

async function loadOlder() {
  const target = sessionId.value
  const cursor = historyCursor.value
  if (!target || cursor == null || !historyHasMore.value || loadingOlder.value || historyLoading.value) return
  loadingOlder.value = true
  olderError.value = false
  const list = listEl.value
  const previousHeight = list?.scrollHeight ?? 0
  const previousTop = list?.scrollTop ?? 0
  try {
    const page = await fetchMessages(target, cursor)
    if (target !== sessionId.value) return
    const known = new Set(messages.value.map(m => m.messageId).filter(id => id != null))
    const older = toChatMessages(page.items.filter(m => !known.has(m.id)))
    // 上一页末尾若是未完成的提问，而这一页已经有对应回答，就去掉占位回答。
    const answered = new Set(messages.value.filter(m => m.kind === 'assistant' && m.text).map(m => m.taskId))
    messages.value = [
      ...older.filter(m => !(m.kind === 'assistant' && !m.text && answered.has(m.taskId))),
      ...messages.value,
    ]
    historyCursor.value = page.next_cursor
    historyHasMore.value = page.has_more
    await nextTick()
    if (list) list.scrollTop = previousTop + (list.scrollHeight - previousHeight)
  } catch {
    if (target === sessionId.value) olderError.value = true
  } finally {
    if (target === sessionId.value) loadingOlder.value = false
  }
  if (target === sessionId.value && !olderError.value) await fillHistory()
}

async function fillHistory() {
  const list = listEl.value
  if (!list || !historyHasMore.value || loadingOlder.value) return
  if (list.scrollHeight <= list.clientHeight + 80) await loadOlder()
}

// 只重提当前会话的最后一次失败请求，保留输入框里尚未发送的草稿。
async function retryLast(): Promise<void> {
  const session = sessionId.value
  const id = retryId.value
  const page = navigation
  if (!session || !id || running.value || retrying.value || !connected.value) return
  retrying.value = true
  try {
    stickToBottom.value = true
    await retryTask(session, id)
  } catch (error) {
    if (page !== navigation) return
    if (isAxiosError(error) && error.response?.status === 409) await restoreHistory()
    else toast.error(t('chat.toast.retryFailed'))
  } finally {
    if (page === navigation) retrying.value = false
  }
}

// 前端点击发送
async function handleSend(): Promise<void> {
  const query = input.value.trim()
  if (!query || running.value || retrying.value || (sessionId.value && !connected.value)) return
  const page = navigation
  hapticTap()                    // 提交成功才震（手机上给一次轻触反馈）
  stickToBottom.value = true           // 自己发的消息，一定贴底
  const target = sessionId.value
  input.value = ''
  running.value = true
  pendingCitations = []          // ★ 新一轮开始，清掉上一轮残留的引用
  reasoningText.value = ''       // 新一轮的思考过程
  try {
    const task = await submitTask(query, target, {
      deep_think: deepThink.value,
      search_preference: preferWebSearch.value ? 'prefer_search' : undefined,
    })
    if (!target) {
      void loadSessions()
      if (page !== navigation) return
      sessionId.value = task.session_id
      writeSessionPath(task.session_id, true)
      activeTask.value = task.task_id
      push('user', query, task.task_id)
      connect(task.session_id, task.task_id)
    }
  } catch (e) {
    if (page !== navigation) return
    const missingSession = isAxiosError(e) && e.response?.status === 404
    if (missingSession) {
      switchSession(null, true)
      void loadSessions()
    }
    if (!input.value) input.value = query
    if (missingSession) {
      toast.error(t('chat.toast.sessionMissing'))
      return
    }
    if (isAxiosError(e) && e.response?.status === 409) {
      toast.error(t('chat.toast.sessionBusy'))
      if (!activeTask.value) await restoreHistory()
      return
    }
    running.value = Boolean(activeTask.value)
    push('error', t('chat.toast.submitFailed'))
  }
}

async function handleStop(): Promise<void> {
  const session = sessionId.value
  const task = activeTask.value
  const page = navigation
  if (!session || !task || stopping.value) return
  stopping.value = true
  try {
    await stopTask(session, task)
    if (page === navigation && activeTask.value === task) await restoreHistory()
  } catch (e) {
    if (page === navigation && activeTask.value === task) {
      console.error('停止失败', e)
      toast.error(t('chat.toast.stopFailed'))
    }
  } finally {
    if (page === navigation && activeTask.value === task) stopping.value = false
  }
}

// ===== 自动滚到底 =====
// 只监听 messages.length 不够：流式输出时变长的是 streamingText，
// 而 messages 要等 result 事件才 push，条数从头到尾不变 → 打字期间一次都不会滚。
// 改为观察内容容器的实际高度，高度一变就贴底：
// 覆盖流式追加、图片加载、代码块渲染等全部情况，且每帧最多触发一次。
const stickToBottom = ref(true)            // 用户是否贴着底部
let pinnedScrollTop = 0
let ro: ResizeObserver | null = null

// 距底部 80px 以内算贴底；超出就当作在翻历史，不再强行拉回
function updateStick(): void {
  const el = listEl.value
  if (!el) return
  stickToBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight <= 80
}

function onListScroll(): void {
  const el = listEl.value
  if (!el || foldScroll.value) return
  // 收起思考产生的 scroll 可能晚于下一段正文到达。只有位置确实上移才退出贴底。
  if (!stickToBottom.value || el.scrollTop < pinnedScrollTop) updateStick()
  if (el.scrollTop < 80) void loadOlder()
}

// 折叠过程中由面板的实际高度驱动滚动，避免贴底逻辑与动画相互拉扯。
const foldScroll = shallowRef<() => void>()

function cancelFoldScroll() {
  if (!foldScroll.value) return
  foldScroll.value = undefined
  pinnedScrollTop = listEl.value?.scrollTop ?? 0
  updateStick()
}

// 收起期间正文可能继续换行。短暂平滑追上最新内容，滚轮、触摸或下一次切换均可打断。
async function resumeFollowing(list: HTMLElement) {
  let bottom = list.scrollHeight - list.clientHeight
  if (bottom - list.scrollTop > 1 && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const measure = () => { bottom = list.scrollHeight - list.clientHeight }
    foldScroll.value = measure
    let last = performance.now()
    const end = last + 200
    while (last < end && bottom - list.scrollTop > 1) {
      const now = await new Promise<number>(requestAnimationFrame)
      if (foldScroll.value !== measure) return
      if (now <= last) continue
      const remaining = Math.max(0, end - now) / (end - last)
      list.scrollTop += (bottom - list.scrollTop) * (1 - remaining ** 2)
      last = now
    }
  }
  scrollToBottom()
}

async function preserveReadingPosition(fold: HTMLElement, opening: boolean) {
  const list = listEl.value
  const inner = innerEl.value
  const clip = fold.firstElementChild
  if (!list || !inner || !(clip instanceof HTMLElement)) return
  const follow = stickToBottom.value
  const top = list.scrollTop
  const rect = fold.getBoundingClientRect()
  const height = rect.height
  const viewport = list.getBoundingClientRect()
  const safeTop = viewport.top + parseFloat(getComputedStyle(inner).paddingTop)
  const room = Math.max(0, fold.parentElement!.getBoundingClientRect().top - safeTop)
  // 只对屏幕内能看到的高度做过渡，避免几屏长的轨迹在最后几帧突然收完。
  const visible = viewport.bottom - rect.top
  // 动画途中反向点击时沿用同一个高度上限，避免起点突变。
  const limit = parseFloat(clip.style.maxHeight)
    || Math.max(1, visible + (opening && follow ? room : 0))
  // 已完成的回答高度固定。先算收起后的滚动范围，让标题和正文同步移动，
  // 避免面板缩到触底才突然带动标题。屏幕外被裁掉的部分不计入进度。
  const collapsedBottom = Math.max(0, inner.getBoundingClientRect().height - height - list.clientHeight)
  const travel = Math.max(0, top - collapsedBottom)
  const startHeight = Math.min(height, limit)
  const stable = !running.value
  clip.style.maxHeight = limit + 'px'
  let lastTop = top
  const sync = () => {
    if (!fold.isConnected) return
    if (!opening) {
      if (stable && startHeight > 0) {
        const progress = 1 - Math.min(1, fold.getBoundingClientRect().height / startHeight)
        list.scrollTop = top - travel * progress
        return
      }
      // 收起时仅允许列表随可滚动范围缩小，抵消同时到达的正文换行。
      lastTop = Math.min(lastTop, list.scrollTop, list.scrollHeight - list.clientHeight)
      list.scrollTop = lastTop
      return
    }
    if (!follow) return
    // 面板很长时，只滚到标题抵达可视区上沿，保留收起入口。
    const full = Math.min(limit, clip.scrollHeight) - height
    if (full > 0) list.scrollTop = top + (fold.getBoundingClientRect().height - height) * Math.min(1, room / full)
  }
  foldScroll.value = sync
  await nextTick()
  await Promise.allSettled(fold.getAnimations().map(animation => animation.finished))
  if (foldScroll.value !== sync) {
    if (!fold.getAnimations().length) clip.style.removeProperty('max-height')
    return
  }
  sync()
  clip.style.removeProperty('max-height')
  if (!fold.isConnected) {
    foldScroll.value = undefined
    return
  }
  if (!opening && follow) return resumeFollowing(list)
  foldScroll.value = undefined
  stickToBottom.value = list.scrollHeight - list.clientHeight - list.scrollTop <= 1
  pinnedScrollTop = list.scrollTop
}

function scrollToBottom(): void {
  foldScroll.value = undefined
  stickToBottom.value = true
  const el = listEl.value
  if (!el) return
  el.scrollTop = el.scrollHeight
  pinnedScrollTop = el.scrollTop
}

onMounted(() => {
  // 内容高度一变就贴底
  if (innerEl.value) {
    ro = new ResizeObserver(entries => {
      const list = listEl.value
      if (list && entries.some(entry => entry.target === list)) {
        // 两侧预留的滚动条空间由系统决定，浮动滚动条为 0。
        scrollGutter.value = (list.offsetWidth - list.clientWidth) / 2
      }
      if (foldScroll.value) foldScroll.value()
      else if (stickToBottom.value) scrollToBottom()
      else updateStick()
    })
    ro.observe(innerEl.value)
    if (listEl.value) ro.observe(listEl.value)
  }
  document.addEventListener('scroll', closeMenu, true)
  listEl.value?.addEventListener('scroll', onListScroll, {passive: true})

  syncMobile(mobileQuery)
  mobileQuery.addEventListener('change', syncMobile)
  window.visualViewport?.addEventListener('resize', syncViewport)
  window.visualViewport?.addEventListener('scroll', syncViewport)

  void loadSessions().then(() => {
    if (!sessionId.value || navigation !== 0 || !listEl.value) return
    if (sessions.value.some(s => s.id === sessionId.value)) connect(sessionId.value)
    else switchSession(null, true)
  })
  document.addEventListener('click', closeMenu)      // ★ 新增
  window.addEventListener('keydown', onGlobalKeydown)
})

onUnmounted(() => {
  foldScroll.value = undefined
  clearStreamUpdate()
  ro?.disconnect()                                   // 停止观察内容高度
  ro = null
  document.removeEventListener('scroll', closeMenu, true)
  listEl.value?.removeEventListener('scroll', onListScroll)
  mobileQuery.removeEventListener('change', syncMobile)
  window.visualViewport?.removeEventListener('resize', syncViewport)
  window.visualViewport?.removeEventListener('scroll', syncViewport)
  document.removeEventListener('click', closeMenu)   // ★ 不移除会泄漏，还会响应已卸载的组件
  window.removeEventListener('keydown', onGlobalKeydown)
  window.clearTimeout(sessionListScrollTimer)        // 滚动条自动隐藏的计时器
  window.clearTimeout(longPressTimer)                // 长按检测的计时器
  // SSE 连接由 useChatStream 内部的 onUnmounted 自动清理
})

watch(() => route.path, () => {
  if (isMobile.value) drawerOpen.value = false
  onHistoryChange()
})
</script>


<style scoped>

.account-bar {
  display: flex;
  align-items: center;
  gap: 8px;
}

.account-bar .account-card {
  flex: 1 1 auto;
  min-width: 0;
}

.compose-btn {
  display: grid;
  place-items: center;
  flex: 0 0 44px;
  height: 44px;
  margin-right: 10px;
  background-clip: content-box;
  padding: 4px;
  border: 0;
  border-radius: 50%;
  color: var(--bg);
  background-color: var(--text-1);
  cursor: pointer;
  transition: transform .15s, opacity .15s;
}

@media (hover: hover) {
  .compose-btn:hover { opacity: .85; }
}
.compose-btn:active { transform: scale(.94); }
.compose-btn:focus-visible { outline: 2px solid var(--accent-brand); outline-offset: 2px; }
@media (min-width: 769px) {
  .sidebar.collapsed .compose-btn { display: none; }
  .sidebar.collapsed .account-card { flex: none; }
}

.account-bar {
  position: relative;
  padding: 8px 12px calc(4px + env(safe-area-inset-bottom));
}
.account-popover {
  position: absolute;
  left: 3px;
  bottom: calc(100% - 3px);
  z-index: 20;
  width: min(190px, calc(100% - 24px));
  padding: 6px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--bg-raised);
  box-shadow: 0 8px 28px var(--shadow-color-2), 0 2px 8px var(--shadow-color-1);
  transform-origin: left bottom;
}
.account-menu-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: none;
  border-radius: 10px;
  background: transparent;
  color: var(--text-1);
  font: inherit;
  font-size: 13.5px;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.15s ease;
}
.account-menu-item.personalize { color: var(--text-1); }
.account-menu-item svg {
  flex: none;
  width: 17px;
  height: 17px;
}
@media (hover: hover) {
  .account-menu-item:hover {
    background: var(--bg-hover);
  }
}
.account-menu-item:active {
  background: var(--bg-active);
}
.account-menu-item:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.account-pop-enter-active,
.account-pop-leave-active {
  transition: opacity 0.12s ease, transform 0.12s ease;
}
.account-pop-enter-from,
.account-pop-leave-to {
  opacity: 0;
  transform: translateY(4px) scale(0.98);
}
.account-card {
  min-height: 44px;
  display: flex;
  align-items: center;
  gap: 8px;
  /* 与 .sidebar-inner 同一思路：宽度锁死，外层侧边栏收缩只做裁剪，
     内容不参与重排，折叠/展开就不会抖动；宽度与上方 session-item 对齐 */
  flex: none;
  width: calc(var(--sb-w) - 32px);
  min-width: 0;
  padding: 5px 8px 5px 10px;
  border: 0;
  border-radius: 13px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  appearance: none;
  cursor: pointer;
  transition: transform 0.22s cubic-bezier(0.4, 0, 0.2, 1),
              background-color 0.15s ease;
}
/* 仅悬浮时显示背景；菜单展开后不保留底色 */
@media (hover: hover) {
  .account-card:hover {
    background: var(--bg-hover-strong);
  }
}
.account-card:active {
  background: var(--bg-active);
}
.account-card:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.account-avatar {
  display: grid;
  place-items: center;
  flex: 0 0 32px;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--avatar-bg);
  color: var(--avatar-text);
  font-size: 14px;
  font-weight: 400;
  line-height: 1;
  overflow: hidden;
}
.account-meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
  flex: 1;
  min-width: 0;
  transition: opacity 0.12s ease;
}
.account-name {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.35;
  color: var(--text-1);
}
.account-more {
  flex: none;
  width: 18px;
  height: 18px;
  color: var(--text-2);
  transition: opacity 0.12s ease;
}
@media(min-width:769px) {
  /* 折叠态：文字和三点按钮淡出（仍占位，不改变行高）；头像平移到 48px 窄条正中 */
  .sidebar.collapsed .account-card {
    width: 44px;
    padding: 0;
    justify-content: center;
    transform: translateX(-10px);
  }
  .sidebar.collapsed .account-meta,
  .sidebar.collapsed .account-more {
    display: none;
  }
  .sidebar.collapsed .account-popover {
    position: fixed;
    left: 54px;
    bottom: calc(6px + env(safe-area-inset-bottom));
    width: 190px;
  }
}
.app-shell {
  display: flex;
  flex-direction: row;
  /* 100vh 在移动端是"地址栏隐藏时的最大高度"，地址栏一出现就会把底部顶出屏幕。
     100dvh 跟随可视视口变化；不支持的浏览器回退到 100vh。 */
  height: 100vh;
  height: 100dvh;
  margin: 0 auto;
  padding: 0 4px;
  overflow: hidden;
}

.app-header {
  display: flex;
  height: 52px; /* 固定高度 */
  align-items: center;
  justify-content: space-between;
  padding: 0px 16px;
  background: var(--bg);
  flex-shrink: 0; /* 不被压缩 */
  width: 100%;
  max-width: 800px;
  margin: 0 auto; /* 与消息列同宽居中 */
}

.header-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text-2);
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.status-dot.on {
  background: var(--success);
}

.status-dot.off {
  background: var(--text-2);
}

.session-id {
  font-family: Consolas, monospace;
}

.app-body {
  flex: 1; /* 撑满剩余高度 */
  display: flex;

  flex-direction: column;
  min-height: 0; /* 允许内部纵向压缩 */
  /* ★ 必须写：flex 子项默认 min-width:auto，会被消息里的代码块/表格
     撑出一个很大的"最小宽度"，于是拒绝收缩，把右侧 HTML 预览面板
     顶出 .app-shell 边界，被 overflow:hidden 裁掉（表现为标题栏按钮消失） */
  min-width: 0;
  width: 100%;
  overflow: hidden; /* 内容在内部自己滚，不要越界去盖住预览面板 */
}

/* 折叠按钮 */
.collapse-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

@media (hover: hover) {
  .collapse-btn:hover {
    background: var(--bg-hover-strong);
    color: var(--text-1);
  }
}

.collapse-btn:active {
  background: var(--bg-hover-strong);
  color: var(--text-1);
}

/* 侧边栏：完整态 */
.sidebar {
  --sb-w: 261px;
  position: relative; /* 折叠按钮绝对定位的参照 */
  width: var(--sb-w);
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  padding: 14px 0;
  background: var(--bg-sunken);
  border-right: 0.8px solid var(--border-subtle);
  min-height: 0;
  overflow: hidden; /* 折叠时裁掉内层，而不是让内容重排 */
  transition: width 0.22s cubic-bezier(0.4, 0, 0.2, 1);
  padding-bottom: 0;
}

/* 折叠态：变成 48px 窄条，只留按钮 */
.sidebar.collapsed {
  width: 48px;
}

/* 内层锁死 261px：外层怎么缩，子元素的计算宽度都不变
   → 标题的 text-overflow 省略号位置全程固定，不会逐帧跳动 */
.sidebar-inner {
  position: relative;
  --session-fade: 56px;
  width: var(--sb-w);
  /* ★ 整个侧边栏的左右填充：标题、按钮、会话列表共用这一层缩进，
     滚动条会落在右侧填充区的内边缘 */
  padding: 0 12px;
  /* ★ 必须撑满 .sidebar 的高度：否则高度=内容高度，
     session-list 的 flex:1 无处可分配，会话一多就撑高 inner 被 overflow:hidden 裁掉 */
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  transition: opacity 0.12s ease;
}

/* 折叠时淡出而非 display:none 硬切；pointer-events 保证折叠态点不到 */
.sidebar.collapsed .sidebar-inner {
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.08s ease;
}

/* 折叠按钮常驻：放在内层之外，任何状态都点得到（开关不能被开关隐藏） */
.sidebar .collapse-btn {
  position: absolute;
  top: 14px;
  right: 12px;
  z-index: 2;
}

.sidebar.collapsed .collapse-btn {
  right: 50%;
  transform: translateX(50%);
}

.sider-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  /* 左边不再单独留 12px（.sidebar-inner 已有填充），右边 40px 是给折叠按钮让位 */
  padding: 0 40px 10px 0;
  font-size: 15px;
  font-weight: 700;
  color: var(--text-1);
  white-space: nowrap;
}

/* 滚动容器：分组之后，滚动职责从 ul 搬到这个外层 */
.session-scroll {
  /* 顶部不留白，紧接标题区。
     右侧 -12px：抵消 .sidebar-inner 的 padding-right，让容器铺到侧边栏边缘，
     滚动条才会落在最外侧的填充区里。
     左侧不动 —— 外层 padding-left 已经提供了缩进 */
  margin: 0 -12px 0 0;
  overflow-x: hidden;
  overflow-y: auto;
  flex: 1; /* 占满剩余空间，内容多时才滚 */
  min-height: 0; /* 允许被压扁 → overflow-y 才生效 */
  /* 滚动条只控制显隐，颜色引用全局变量 --scroll-thumb */
  scrollbar-color: transparent transparent;
}

.session-scroll.scrolling {
  scrollbar-color: var(--scroll-thumb) transparent;
}

/* 用侧栏底色渐隐，保留字形。日期标签在渐变层之上。 */
.session-scroll::before,
.sidebar-inner::after {
  content: "";
  display: block;
  height: var(--session-fade);
  pointer-events: none;
  background: var(--bg-sunken);
  --fade-mask: linear-gradient(var(--fade-direction), #000, rgba(0, 0, 0, .82) 30%, transparent);
  -webkit-mask-image: var(--fade-mask);
  mask-image: var(--fade-mask);
  z-index: 1;
}

.session-scroll::before {
  --fade-direction: to bottom;
  position: sticky;
  top: 22px;
  margin: 0 8px calc(-1 * var(--session-fade)) 0;
  opacity: var(--session-top-opacity, 0);
}

.sidebar-inner::after {
  --fade-direction: to top;
  position: absolute;
  inset-inline: 12px 8px;
  bottom: 0;
}

/* 滚到底时给最后一条留出清晰的阅读空间。 */
.session-group:last-child {
  padding-bottom: calc(var(--session-fade) - 9px);
}

/* 分组间隔：对齐参考稿的 Margin 16px + Padding 4px。
   之前只给了 6px，组与组之间太挤，"昨天""7天内"贴得紧 */
.session-group + .session-group {
  margin-top: 8px;
  padding-top: 4px;
}

/* 分组标题：sticky 吸顶。当前组的标题钉在顶部，
   下一组标题滚上来会把它顶走（纯 CSS，不需要 JS 监听滚动位置） */
.session-group-label {
  position: sticky;
  top: 0;
  z-index: 2;
  /* 对齐参考稿：12px 字 / 18px 行高 / 上下 2px padding = 22px 高 */
  padding: 2px 10px;
  font-size: 12px;
  line-height: 18px;
  font-weight: 500;
  color: var(--text-group);
  /* 背景必须不透明，否则下面的会话条目会从标题底下透出来 */
  background: var(--bg-sunken);
  user-select: none;
}

/* 分组内的条目列表：只负责排布，不再承担滚动 */
.session-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

/* ★ 替换 .session-item：从"整行省略号"改成 flex 两端布局 */
.session-item {
  display: flex;
  align-items: center;
  gap: 6px;
  /* 复刻参考稿的 40px：padding 9 上下 + 行高 22 = 40。
     不是"18 行高 + 11 padding"——那样文字块占比小，看着反而空 */
  padding: 9px 6px 9px 10px;
  border-radius: 8px;
  font-size: 14px;
  /* 行高 22px：和 9px 上下 padding 配起来正好 40px 高（对齐参考稿） */
  line-height: 22px;
  /* 文字色不单独指定，继承全局 body 的 #0f1115 */
  cursor: pointer;
  margin: 0 8px 3px 0;
  /* 手机长按用来自定义菜单，要压掉系统默认的"选中文字 / 弹上下文菜单" */
  user-select: none;
  -webkit-user-select: none;
  -webkit-touch-callout: none;
  transition: background-color 0.15s ease, color 0.15s ease;
}

/* 只有真正支持悬停的设备（鼠标）才用 hover 变色。
   手机上 :hover 会在点击后"粘住"，造成点完整行一直是灰底 */
@media (hover: hover) {
  .session-item:hover {
    /* 原 #f3f4f6 太浅，鼠标移上去几乎看不出高亮 */
    background: var(--bg-hover-strong);
    border-radius: 13px;
  }
}

/* 触摸/鼠标按下时的即时反馈，替代浏览器默认的 tap highlight */
.session-item:active {
  background: var(--bg-active);
  border-radius: 13px;
}

.session-item.active {
  background: var(--accent-wash-active);
  /* 选中项：Claude 风格暖灰底 + 深色文字 */
  color: var(--text-1);
  font-weight: 500;
  border-radius: 13px;
}

/* ★ 新增：标题截断（flex 子项里省略号的关键是 min-width: 0） */
.session-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ★ 新增：三点按钮——平时隐身，hover 该行才出现 */
.more-btn {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  /* 按钮 28×28 保证点得到，但行高只有 22，直接放会把整条撑到 46px。
     上下各 -3px 的负 margin 让它只占 22px 的交叉轴空间，
     会话项仍是 40px，按钮本身该多大还是多大 */
  width: 28px;
  height: 28px;
  margin: -3px 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s, background 0.15s;
}

/* 三点图标给定尺寸，不靠 100% 撑满 —— 之前没设，缩到 16px 按钮里
   被 flex 压成 0，三个点直接消失了 */
.more-icon {
  width: 16px;
  height: 16px;
  display: block;
  flex-shrink: 0;
}

/* 只有支持悬停的设备才"平时隐身、悬停出现"。
   触摸设备没有 hover，若照搬会导致三点按钮永远不可见 → 手机上无法重命名/删除 */
@media (hover: hover) {
  .session-item:hover .more-btn {
    opacity: 1;
  }
}

/* 触摸设备：未选中时完全隐藏，只在当前会话上显示（下方 .active 规则会盖成 1）。
   ★ 代价：手机上要先点一下把会话选中，才能看到并操作三点按钮 */
@media (hover: none) {
  .more-btn {
    opacity: 0;
  }
}

.session-item.active .more-btn {
  opacity: 1;
}

.more-btn:active {
  background: var(--bg-active);
  color: var(--accent-ink);
}

@media (hover: hover) {
  .more-btn:hover {
    background: var(--bg-active);
    color: var(--accent-ink);
  }
}

/* ★ 新增：悬浮菜单 */
.context-menu {
  position: fixed;
  min-width: 132px;
  padding: 4px;
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: 10px;
  box-shadow: 0 8px 24px var(--shadow-color-2);
  z-index: 1000;
}

.menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 6px;
  font-size: 13px;
  color: var(--text-1);
  cursor: pointer;
}

.menu-item svg {
  flex: none;
  width: 16px;
  height: 16px;
}

.menu-item.danger {
  color: var(--danger);
}

.menu-item.disabled {
  color: var(--text-disabled);
  cursor: not-allowed;
}

@media (hover: hover) {
  .menu-item:hover {
    background: var(--bg-hover);
  }

  .menu-item.danger:hover {
    background: var(--danger-wash-weak);
  }

  .menu-item.disabled:hover {
    background: transparent;
  }
}


.chat-app {
  /* 摊平：元素本身不生成盒子，header / message-list / input-bar 直接参与
     .app-body 的 flex 布局——滚动条因此挂在 app-body 右边缘（窗口最右），
     而不是贴在 800px 内容列的右边 */
  display: contents;
}

.message-list {
  flex: 1;
  scrollbar-gutter: stable both-edges;
  overflow-y: auto;
  overflow-x: hidden;
  min-height: 0; /* ★ */
  /* 居中交给内层容器：滚动容器保持全宽，滚动条才会贴窗口右侧 */
}

.message-list.folding {
  overflow-anchor: none;
}

/* 内容列：800px 居中（margin auto，不依赖 calc，折叠动画/缩放时都稳） */
.history-status {
  margin: 0 0 12px;
  color: var(--text-2);
  font-size: 13px;
  text-align: center;
}
.history-status button {
  margin-left: 8px;
  border: 0;
  background: none;
  color: var(--accent-brand);
  cursor: pointer;
}
.message-inner {
  --assistant-content-inset: 8px;
  width: 100%;
  max-width: 800px;
  margin: 0 auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.notice {
  margin: 0 var(--assistant-content-inset) 8px;
  color: var(--text-2);
  font-size: 13px;
}

.retry-answer {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--bg-raised);
  color: var(--text-1);
  border: 1px solid var(--border);
  padding: 5px 12px;
  border-radius: 99px;
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}

@media (hover: hover) {
  .retry-answer:hover:enabled { background: var(--composer-menu-hover); }
}
.retry-answer:focus-visible { outline: 2px solid var(--accent); }
.retry-answer:disabled {
  opacity: .55;
  cursor: default;
}

.empty-hint {
  margin: 0;
  color: var(--text-1);
  font-size: clamp(22px, 4vw, 24px);
  font-weight: 500;
  line-height: 1.3;
  text-align: center;
}

/* 输入区外框：边框、圆角、聚焦高亮都集中在这里，内部元素一律无边框 */
.input-bar {
  position: relative;
  display: flex;
  flex-direction: column;
  /* 与居中列对齐：宽 800-32、水平居中；手机上由媒体查询改成 margin 控制 */
  width: calc(100% - 32px - 2 * var(--scroll-gutter));
  max-width: 768px;
  margin: 0 auto 20px;
  background: var(--bg-raised);
  border: 1px solid var(--border-strong);
  border-radius: 16px;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.jump-bottom {
  position: absolute;
  bottom: calc(100% + 16px);
  right: 12px;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  padding: 0;
  border-radius: 50%;
  border: 1px solid var(--border-strong);
  background: var(--bg);
  color: var(--text-1);
  box-shadow: 0 4px 16px var(--shadow-color-2);
  cursor: pointer;
}

@media (hover: hover) {
  .jump-bottom:hover {
    background: var(--bg-hover-strong);
  }
}

.jump-bottom:focus-visible {
  outline: 2px solid var(--text-2);
  outline-offset: 3px;
}

.jump-bottom.is-running::before {
  content: '';
  position: absolute;
  inset: -1px;
  border-radius: inherit;
  pointer-events: none;
  background: conic-gradient(var(--accent-border) 25%, var(--accent-brand) 85%, var(--accent-border));
  mask: radial-gradient(closest-side, transparent calc(100% - 2px), black calc(100% - 1.5px));
}

@media (prefers-reduced-motion: no-preference) {
  .jump-bottom.is-running::before {
    animation: jump-ring 1.6s linear infinite;
  }
}

@keyframes jump-ring {
  to { transform: rotate(1turn); }
}

.chat-input {
  width: 100%;
  min-height: 72px;
  max-height: 200px;
  padding: 14px 16px 8px;
  border: none;
  border-radius: 16px 16px 0 0;
  font-size: var(--app-font-size);
  font-family: inherit;
  line-height: 1.6;
  color: var(--text-1);
  outline: none;
  background: transparent;
  box-sizing: border-box;
  resize: none; /* 卡片布局下不给手动拖拽，高度由 rows + max-height 控制 */
  overflow-y: auto;
}

.chat-input::placeholder {
  color: var(--text-2);
}

.chat-input:disabled {
  background: var(--bg-sunken);
  cursor: not-allowed;
}

.input-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px 8px 10px;
}

.send-btn {
  flex-shrink: 0;
  width: 38px;
  height: 38px;
  padding: 0;
  border-radius: 50%;
  border: none;
  background: var(--send-bg);
  color: var(--bg);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.15s, transform 0.1s;
}

@media (hover: hover) {
  .send-btn:hover:not(:disabled) {
    background: color-mix(in srgb, var(--send-bg) 85%, var(--bg));
  }
}

.send-btn:active:not(:disabled) {
  background: color-mix(in srgb, var(--send-bg) 80%, var(--bg));
  transform: scale(0.97);
}

.send-btn:disabled {
  cursor: not-allowed;
}

.stop-symbol {
  width: 12px;
  height: 12px;
  border-radius: 2px;
  background: currentColor;
}


/* ============================================================
   移动端适配（<=768px）
   桌面端：侧边栏常驻，可折叠成 48px 窄条
   移动端：侧边栏变成覆盖式抽屉，默认隐藏、遮罩、滑入滑出
   ============================================================ */

/* 侧边栏入口：仅移动端出现 */
.drawer-toggle {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  flex-shrink: 0;
  margin: 0 2px 0 -6px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: var(--bg-raised);
  color: var(--text-1);
  cursor: pointer;
  transition: background 0.15s;
}

@media (hover: hover) {
  .drawer-toggle:hover {
    background: var(--bg-hover);
  }
}

.drawer-toggle:active {
  background: var(--bg-active);
}

/* 抽屉遮罩 */
.drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 900;
  background: var(--mask);
  animation: mask-in 0.18s ease;
}

@keyframes mask-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

@media (max-width: 768px), (max-height: 500px) and (pointer: coarse) {
  /* 侧边栏改成覆盖式抽屉：脱离文档流，不再挤压聊天区 */
  .sidebar {
    position: fixed;
    top: 0;
    left: 0;
    bottom: 0;
    z-index: 950; /* 高于遮罩 900 */
    width: 82vw; /* 不用固定 261px，窄屏手机也能读全标题 */
    max-width: 300px;
    transform: translateX(-100%);
    transition: transform 0.24s cubic-bezier(0.4, 0, 0.2, 1);
    box-shadow: 2px 0 16px var(--shadow-color-2);
    border-right: none;
    padding-top: 12px;
  }

  /* 抽屉打开 */
  .sidebar.drawer-open {
    transform: translateX(0);
  }

  /* 抽屉态下内层始终可见（不受 collapsed 影响），宽度自适应侧边栏 */
  .sidebar .sidebar-inner {
    width: 100%;
    opacity: 1;
    pointer-events: auto;
    transition: none;
  }

  /* 抽屉宽度不是固定 261px，账号卡片随抽屉自适应铺满 */
  .account-card {
    width: 100%;
    transform: none;
  }

  /* 移动端没有 hover：账号区不显示悬停/按压底色 */
  .account-card:hover,
  .account-card:active {
    background: transparent;
  }

  .sider-title {
    padding-right: 0;
  }

  /* 聊天区撑满全宽（侧边栏已脱离文档流） */
  .app-body {
    width: 100%;
  }

  /* 手机端：滚动容器仍撑到最右（继承桌面的 -12px），overlay 滚动条才会落在
     最外侧的填充区里；但条目自己收回 12px，否则选中态的蓝底会顶出
     侧边栏边界、盖到遮罩上 */
  .session-item {
    margin-right: 12px;
  }

  .app-shell {
    position: fixed;
    inset-inline: 0;
    top: var(--chat-top, 0px);
    height: var(--chat-height, 100dvh);
  }

  /* 页头悬浮在顶部，消息区全屏铺开，滚动时从毛玻璃按钮下方穿过 */
  .app-body {
    position: relative;
    height: 100%;
    min-height: 0;
    overflow: hidden;
  }

  .app-header {
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    z-index: 10;
    height: auto;
    max-width: none;
    padding: calc(10px + env(safe-area-inset-top, 0px)) 14px 8px;
    background: transparent;
    pointer-events: none;
  }

  /* 顶部柔雾渐变遮罩，参考侧栏底部账号栏的虚影过渡 */
  .app-header::before {
    content: '';
    position: absolute;
    inset: 0 0 -22px 0;
    z-index: -1;
    pointer-events: none;
    background: var(--bg);
    --fade-mask: linear-gradient(to bottom, #000, rgba(0, 0, 0, .82) 42%, transparent);
    -webkit-mask-image: var(--fade-mask);
    mask-image: var(--fade-mask);
  }

  .glass-pill {
    pointer-events: auto;
    display: inline-flex;
    align-items: center;
    height: 44px;
    border-radius: 999px;
    background: color-mix(in srgb, var(--bg-raised) 68%, transparent);
    backdrop-filter: blur(18px) saturate(160%);
    -webkit-backdrop-filter: blur(18px) saturate(160%);
    border: 1px solid color-mix(in srgb, var(--text-1) 12%, transparent);
    box-shadow: 0 4px 16px var(--shadow-color-2);
    color: var(--text-1);
  }

  .drawer-toggle.glass-pill {
    width: 44px;
    height: 44px;
    padding: 0;
    justify-content: center;
    flex-shrink: 0;
  }

  .mobile-top-actions {
    gap: 2px;
    padding: 0 4px;
    flex-shrink: 0;
  }

  .mobile-top-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 38px;
    height: 38px;
    padding: 0;
    border: 0;
    border-radius: 50%;
    background: transparent;
    color: var(--text-1);
    cursor: pointer;
    transition: background-color 0.15s ease, transform 0.1s ease;
  }

  .mobile-top-btn svg,
  .mobile-top-btn :deep(svg) {
    width: 22px;
    height: 22px;
  }

  .mobile-top-btn:active {
    background: color-mix(in srgb, var(--text-1) 12%, transparent);
    transform: scale(0.95);
  }

  .drawer-toggle.glass-pill:hover,
  .drawer-toggle.glass-pill:focus {
    background: color-mix(in srgb, var(--bg-raised) 68%, transparent);
  }

  .drawer-toggle.glass-pill:active {
    background: color-mix(in srgb, var(--bg-raised) 82%, var(--text-1) 8%);
    transform: scale(0.96);
  }

  .mobile-top-btn:hover {
    background: transparent;
  }

  .message-inner {
    padding: calc(64px + env(safe-area-inset-top, 0px)) 12px 12px;
  }

  .message-list {
    /* 关键：只有这一层滚动，且必须能被子项压缩 */
    overflow-y: auto;
    -webkit-overflow-scrolling: touch; /* iOS 惯性滚动 */
    /* 纵向保持默认行为，让顶部下拉手势传给浏览器。 */
    overscroll-behavior-x: contain;
  }

  /* 输入框固定在底部，并避开 iPhone 底部横条 */
  .input-bar {
    width: auto; /* 手机上用左右 margin 控制宽度（覆盖宽屏的 calc） */
    margin: 0 calc(12px + var(--scroll-gutter));
    margin-bottom: calc(12px + env(safe-area-inset-bottom, 0px));
    flex-shrink: 0;
  }

  /* 输入框内部的 textarea 手机上不需要太高，把空间留给消息 */
  .chat-input {
    min-height: 56px;
    max-height: 30vh;
    padding: 12px 14px 6px;
    font-size: 16px; /* 16px 以下 iOS 会自动放大页面，务必别调小 */
  }

  /* 移动端菜单项加大触摸区域（44px 左右是手指友好的下限） */
  .menu-item {
    padding: 11px 14px;
    font-size: 14px;
  }
}

/* 超窄屏（<=380px）再收一点 */
@media (max-width: 380px) {
  .sider-title {
    font-size: 14px;
  }
}

.chat-app-empty {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
  align-items: center;
  justify-content: safe center;
  gap: 24px;
  overflow-y: auto;
  padding: 16px 0 calc(16px + env(safe-area-inset-bottom, 0px));
}

.chat-app-empty .message-list {
  flex: none;
  overflow: visible;
}

.chat-app-empty .message-inner {
  padding: 0 16px;
}

.chat-app-empty .input-bar {
  flex: none;
  width: calc(100% - 32px);
  margin: 0;
}

@media (max-width: 768px) {
  .chat-app-empty {
    display: contents;
  }

  .chat-app-empty .message-list {
    display: flex;
    flex: 1;
    align-items: center;
    overflow-y: auto;
  }

  .chat-app-empty .message-inner {
    padding: 12px;
  }

  .chat-app-empty .input-bar {
    width: auto;
    margin: 0 12px calc(12px + env(safe-area-inset-bottom, 0px));
  }
}

</style>
