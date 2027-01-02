<template>
  <div class="row" :class="'row-' + msg.kind">
    <div class="bubble-wrap">
      <ExecutionTrace v-if="msg.kind !== 'user' && (msg.streaming || msg.reasoning || msg.hasTrace || trace?.events.size)"
                      :msg="msg" :trace="trace" :mobile="mobile" @load="emit('loadTrace', $event)"
                      @resize-thinking="emit('resizeThinking')" v-slot="{text}">
        <div class="reasoning-body markdown-body" v-memo="[text, msg.streaming]"
             v-html="renderMarkdown(text, true)" @click="onContentClick"></div>
      </ExecutionTrace>
      <div
          v-if="msg.kind === 'assistant' && msg.text && answerShown"
          class="bubble bubble-assistant markdown-body"
          :class="{streaming: msg.streaming}"
          @click="onContentClick"
      >
        <template v-for="seg in answerSegments" :key="seg.key">
          <MermaidBlock
              v-if="seg.kind === 'mermaid'"
              :code="seg.code"
              :streaming="msg.streaming"
          />
          <div v-else v-html="seg.html"></div>
        </template>
      </div>
      <div v-else-if="msg.kind === 'error'" class="answer-error">
        <div class="failure-message" role="alert">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
               stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
            <circle cx="12" cy="12" r="9.25"/>
            <path d="M12 7.5v5.25M12 16.5v.1"/>
          </svg>
          {{ failure }}
        </div>
        <slot name="retry"/>
      </div>
      <div v-else-if="msg.kind === 'user'" class="bubble bubble-user">{{ msg.text }}</div>
      <div v-if="msg.stopped" class="usage-line">{{ t('common.stopped') }}</div>

      <!-- 用量统计：仅 assistant 最终回答带，一行灰色小字 -->
      <div v-if="msg.kind === 'assistant' && msg.usage" class="usage-line">
        {{ t('bubble.usage.calls', { n: msg.usage.calls }) }} · {{ formatTokens(msg.usage.total_tokens) }} tokens
        · LLM {{ (msg.usage.llm_latency_ms / 1000).toFixed(1) }}s
        <span v-if="msg.usage.prompt_tokens > 0"
              :title="t('bubble.usage.cacheMissTitle', { n: msg.usage.prompt_tokens - msg.usage.cache_hit_tokens })">
          · {{ t('bubble.usage.cacheHit', {
            pct: (100 * msg.usage.cache_hit_tokens / msg.usage.prompt_tokens).toFixed(1),
            hit: formatTokens(msg.usage.cache_hit_tokens),
            total: formatTokens(msg.usage.prompt_tokens),
          }) }}
        </span>
      </div>

      <!-- 知识库引用：仅当后端推过 citations 才出现，默认折叠 -->
      <div v-if="msg.kind === 'assistant' && msg.citations?.length" class="citations">
        <button class="cite-toggle" type="button" @click="open = !open">
          <span class="cite-arrow" :class="{ open }">▸</span>
          {{ open ? t('bubble.citations.collapse', { n: msg.citations.length }) : t('bubble.citations.expand', { n: msg.citations.length }) }}
        </button>
        <ul v-if="open" class="cite-list">
          <li v-for="c in msg.citations" :key="c.chunk_id">
            <span class="cite-title">《{{ c.title }}》</span>
            <span class="cite-score">score {{ c.score }}</span>
            <span class="cite-id">#{{ c.chunk_id }}</span>
          </li>
        </ul>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import {computed, onUnmounted, ref, useId, watch} from 'vue'
import {Marked, type Tokens, type TokensList} from 'marked'
import hljs from 'highlight.js'
import DOMPurify from 'dompurify'
import type {ChatMessage} from '../types/types'

import type {TraceState} from '../composables/useTaskTrace'
import ExecutionTrace from './ExecutionTrace.vue'
import MermaidBlock from './MermaidBlock.vue'
import {t} from '../i18n'

const props = defineProps<{ msg: ChatMessage; trace?: TraceState; mobile: boolean }>()
const emit = defineEmits<{ preview: [code: string]; loadTrace: [taskId: string]; resizeThinking: [] }>()

// 引用列表的展开状态，每条消息独立
const open = ref(false)
const answerShown = ref(Boolean(props.msg.text))
let answerTimer: number | undefined

function reduceMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

watch(() => [props.msg.streaming, props.msg.text] as const, ([streaming, text], previous) => {
  window.clearTimeout(answerTimer)
  if (!text) {
    answerShown.value = false
    return
  }
  // 正文若在任务结束时才出现，等轨迹收起后再淡入，避免高度跳变。
  const appearedAtFinish = Boolean(previous?.[0]) && !streaming && !previous?.[1]
  if (appearedAtFinish && !reduceMotion()) {
    answerShown.value = false
    answerTimer = window.setTimeout(() => {
      answerShown.value = true
    }, 280)
    return
  }
  answerShown.value = true
})

onUnmounted(() => window.clearTimeout(answerTimer))

// aria-controls 用的实例前缀：每条消息的代码块 id 不能撞车
const uid = useId()

const failure = computed(() => {
  const text = props.msg.text.trim()
  if (!props.msg.taskId) return t('bubble.err.unsent')
  if (props.msg.taskStatus === 'interrupted') return t('bubble.err.interrupted')
  if (text === '任务执行超时' || text === '模型响应超时：长时间未收到数据') {
    return t('bubble.err.timeout')
  }
  if (text === '模型调用预算已用完') return t('bubble.err.budget')
  // 历史任务的 error 可能包含服务商返回的原始异常。
  return t('bubble.err.generic')
})

/** 1234 → "1.2k"；不足千直接显示 */
function formatTokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)
}

// ===== 代码块工具栏：语言标签 + 复制 =====

/** 只有纯 HTML 能直接跑；vue 单文件组件跑不了，给了按钮等于骗人 */
const RUNNABLE_LANGS = new Set(['html', 'htm', 'xhtml'])

/** 折叠态保留的预览行数（同步注入 CSS 变量，改这里 CSS 自动跟着变） */
const COLLAPSED_PREVIEW_LINES = 4

/** 超过该行数才提供折叠，并默认折叠；短代码块不渲染折叠控件 */
const AUTO_COLLAPSE_LINES = 20

/** 记录用户手动切换过的代码块折叠状态（key = "a-0" / "r-0"），避免流式重渲染冲掉 */
const codeFoldOverrides = new Map<string, boolean>()
let activeRenderScope = 'a'
let activeCodeIndex = 0

/** 生成"工具栏 + 代码体 + 底部折叠条"的 HTML（由自定义 renderer 调用） */
function buildCodeBlock(language: string, highlightedHtml: string, codeKey: string, lineCount: number): string {
  // 语言名来自模型输出，拼进 HTML 前只保留安全字符
  const label = (language || 'text').replace(/[^\w#+.-]/g, '') || 'text'
  // 短块折叠了也裁不掉任何内容 → 不给控件，避免"点了只转箭头"的死按钮
  const canFold = lineCount > AUTO_COLLAPSE_LINES
  const isCollapsed = canFold && (codeFoldOverrides.get(codeKey) ?? true)
  const bodyId = `code-${uid}-${codeKey}`

  // 模型常大写（```HTML），比较时统一小写
  const runButton = RUNNABLE_LANGS.has(label.toLowerCase())
      ? `<button type="button" class="code-btn code-run">`
        + `<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor"`
        + ` stroke-width="2" stroke-linejoin="round"><path d="M7 4l14 8-14 8V4z"/></svg>`
        + `${t('common.run')}</button>`
      : ''

  const labelHtml = `<span class="code-lang">${label}</span>`

  // 次入口：工具栏里的语言名；主入口是代码块底部的整宽操作条
  const toolbarHead = canFold
      ? `<button type="button" class="code-toggle" aria-expanded="${!isCollapsed}" aria-controls="${bodyId}"`
        + ` title="${isCollapsed ? t('bubble.code.expand') : t('bubble.code.collapse')}"`
        + ` aria-label="${isCollapsed ? t('bubble.code.expandAria', {n: lineCount}) : t('bubble.code.collapseAria')}">`
        + `<svg class="code-toggle-icon" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor"`
        + ` stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">`
        + `<path d="M6 9l6 6 6-6"/></svg>${labelHtml}</button>`
      : `<span class="code-lang-wrap">${labelHtml}</span>`

  const foldBar = canFold
      ? `<button type="button" class="code-fold-bar" aria-expanded="${!isCollapsed}" aria-controls="${bodyId}">`
        + `<span class="code-fold-text">${isCollapsed
            ? t('bubble.code.expandAll', {n: lineCount})
            : t('bubble.code.collapseAll')}</span>`
        + `<svg class="code-fold-icon" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor"`
        + ` stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">`
        + `<path d="M6 9l6 6 6-6"/></svg>`
        + `</button>`
      : ''

  return (
      `<div class="code-block${isCollapsed ? ' collapsed' : ''}" data-code-key="${codeKey}"`
      + ` data-lines="${lineCount}" style="--code-preview-lines:${COLLAPSED_PREVIEW_LINES}">` +
      `<div class="code-toolbar">` +
      toolbarHead +
      `<span class="code-actions">` +
      `<button type="button" class="code-btn code-copy">${t('common.copy')}</button>` +
      runButton +
      `</span>` +
      `</div>` +
      `<div class="code-body" id="${bodyId}">` +
      `<pre><code class="hljs language-${label}">${highlightedHtml}</code></pre>` +
      `</div>` +
      foldBar +
      `</div>`
  )
}

/** 复制到剪贴板：安全上下文用 Clipboard API，HTTP（手机局域网）降级 execCommand */
async function copyToClipboard(text: string): Promise<boolean> {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // 落到下面的降级路径
    }
  }
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  const ok = document.execCommand('copy')
  document.body.removeChild(textarea)
  return ok
}

/** 按钮临时反馈（"已复制"），1.5 秒后复原 */
function flashButton(button: HTMLButtonElement, text: string): void {
  const original = button.textContent ?? ''
  button.textContent = text
  button.classList.add('done')
  window.setTimeout(() => {
    button.textContent = original
    button.classList.remove('done')
  }, 1500)
}

/** 表格工具栏按钮的临时反馈：按钮里有图标，不能像 flashButton 那样改整个 textContent */
function flashTableButton(button: HTMLButtonElement, text: string): void {
  const label = button.querySelector<HTMLElement>('.md-table-btn-text')
  if (!label) return
  const original = label.textContent ?? ''
  label.textContent = text
  button.classList.add('done')
  window.setTimeout(() => {
    label.textContent = original
    button.classList.remove('done')
  }, 1500)
}

/** 表格 → CSV：带 BOM（Excel 打开中文不乱码），所有单元格加引号并转义内部引号 */
function exportTableCsv(block: HTMLElement): void {
  const table = block.querySelector('table')
  if (!table) return
  const quote = (value: string) => `"${value.replace(/"/g, '""')}"`
  const rows = Array.from(table.querySelectorAll('tr')).map(tr =>
      Array.from(tr.querySelectorAll('th, td'))
          .map(cell => quote((cell.textContent ?? '').replace(/\s+/g, ' ').trim()))
          .join(','))
  const csv = '\uFEFF' + rows.join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], {type: 'text/csv;charset=utf-8'}))
  const link = document.createElement('a')
  const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')
  link.href = url
  link.download = `table-${stamp}.csv`
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** 同步一个代码块内所有折叠控件（工具栏开关 + 底部操作条）的文案与 ARIA */
function applyFoldState(block: HTMLElement, collapsed: boolean, lineCount: number): void {
  block.classList.toggle('collapsed', collapsed)

  const toggle = block.querySelector<HTMLButtonElement>('button.code-toggle')
  if (toggle) {
    toggle.setAttribute('aria-expanded', String(!collapsed))
    toggle.title = collapsed ? t('bubble.code.expand') : t('bubble.code.collapse')
    toggle.setAttribute('aria-label', collapsed
        ? t('bubble.code.expandAria', {n: lineCount})
        : t('bubble.code.collapseAria'))
  }

  const bar = block.querySelector<HTMLButtonElement>('button.code-fold-bar')
  if (bar) {
    bar.setAttribute('aria-expanded', String(!collapsed))
    const text = bar.querySelector<HTMLElement>('.code-fold-text')
    if (text) {
      text.textContent = collapsed
          ? t('bubble.code.expandAll', {n: lineCount})
          : t('bubble.code.collapseAll')
    }
  }
}

/** v-html 渲染的按钮不在 Vue 响应式里 → 事件委托统一处理 */
async function onContentClick(event: MouseEvent): Promise<void> {
  const target = event.target as HTMLElement
  const foldControl = target.closest<HTMLButtonElement>('button.code-toggle, button.code-fold-bar')
  if (foldControl) {
    const block = foldControl.closest<HTMLElement>('.code-block')
    if (!block) return
    const nextCollapsed = !block.classList.contains('collapsed')
    applyFoldState(block, nextCollapsed, Number(block.dataset.lines) || 0)
    const key = block.dataset.codeKey
    if (key) codeFoldOverrides.set(key, nextCollapsed)
    return
  }

  const tableBtn = target.closest<HTMLButtonElement>('button.md-table-btn')
  if (tableBtn) {
    const block = tableBtn.closest<HTMLElement>('.md-table-block')
    if (!block) return
    if (tableBtn.classList.contains('md-table-copy')) {
      const ok = await copyToClipboard(block.dataset.md ?? '')
      flashTableButton(tableBtn, ok ? t('common.copied') : t('common.copyFailed'))
    } else if (tableBtn.classList.contains('md-table-export')) {
      exportTableCsv(block)
    }
    return
  }

  const button = target.closest<HTMLButtonElement>('button.code-btn')
  if (!button) return

  const block = button.closest('.code-block')
  const codeElement = block?.querySelector('pre code')
  if (!codeElement) return

  const code = codeElement.textContent ?? ''

  // ★ 先判运行：源码直接向上抛，预览面板和沙箱都在 HtmlPreview 里
  if (button.classList.contains('code-run')) {
    emit('preview', code)
    return
  }

  if (button.classList.contains('code-copy')) {
    const ok = await copyToClipboard(code)
    flashButton(button, ok ? t('common.copied') : t('common.copyFailed'))
  }
}

function escapeAttr(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

// 表格工具栏图标（v-html 里内联，避免额外组件）
const TABLE_ICON = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"`
    + ` stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">`
    + `<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 4v16"/></svg>`
const TABLE_COPY_ICON = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"`
    + ` stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">`
    + `<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></svg>`
const TABLE_EXPORT_ICON = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"`
    + ` stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">`
    + `<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 19h16"/></svg>`

// Markdown 渲染管线：自定义 code / table / link 渲染 -> 语法高亮 -> DOMPurify 消毒
const streaming = computed(() => props.msg.streaming)
const md = new Marked({
  renderer: {
    // marked v13+ 的签名是对象参数：{ text, lang, escaped }
    code({text, lang}) {
      const label = lang?.trim().split(/\s+/, 1)[0]?.toLowerCase() ?? ''
      const isHtml = RUNNABLE_LANGS.has(label)
          || (!label && /^\s*<(?:!doctype\s+html|html)(?=[\s>]|$)/i.test(text))
      const language = isHtml ? 'html' : label
      let highlighted: string
      // HTML 文档常包含内联 CSS 和 JS，超过通用长度限制仍保留高亮。
      if (isHtml || (text.length <= 12_000 && language && hljs.getLanguage(language))) {
        highlighted = hljs.highlight(text, {language}).value
      } else if (!language && !streaming.value && text.length <= 2_000) {
        // 未标语言时只在结束后自动检测，避免每个增量都尝试所有语言。
        highlighted = hljs.highlightAuto(text).value
      } else {
        highlighted = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      }
      const codeKey = `${activeRenderScope}-${activeCodeIndex++}`
      const lineCount = text.replace(/\n$/, '').split('\n').length
      return buildCodeBlock(language, highlighted, codeKey, lineCount)
    },
    table(token) {
      // 卡片外壳 + 顶部工具栏；表格本体放进 .md-table-scroll 负责横向滚动
      // data-md 保存原始 Markdown，供“复制 Markdown”使用
      const cell = (c: Tokens.TableCell, tag: 'th' | 'td') =>
          `<${tag}${c.align ? ` style="text-align:${c.align}"` : ''}>${this.parser.parseInline(c.tokens)}</${tag}>`
      const head = token.header.map(c => cell(c, 'th')).join('')
      const body = token.rows
          .map(row => `<tr>${row.map(c => cell(c, 'td')).join('')}</tr>`)
          .join('')
      return `<div class="md-table-block" data-md="${escapeAttr(token.raw)}">`
          + `<div class="md-table-bar">`
          + `<span class="md-table-title">${TABLE_ICON}${t('bubble.table.title')}</span>`
          + `<span class="md-table-actions">`
          + `<button type="button" class="md-table-btn md-table-copy">`
          + `${TABLE_COPY_ICON}<span class="md-table-btn-text">${t('bubble.table.copyMarkdown')}</span></button>`
          + `<button type="button" class="md-table-btn md-table-export">`
          + `${TABLE_EXPORT_ICON}<span class="md-table-btn-text">${t('bubble.table.exportCsv')}</span></button>`
          + `</span>`
          + `</div>`
          + `<div class="md-table-scroll"><table><thead><tr>${head}</tr></thead>`
          + (body ? `<tbody>${body}</tbody>` : '')
          + `</table></div>`
          + `</div>`
    },
    link({href, title, tokens}) {
      const label = this.parser.parseInline(tokens)
      const safeHref = escapeAttr(href)
      const safeTitle = title ? ` title="${escapeAttr(title)}"` : ''
      let hostname = ''
      let isExternal = false
      try {
        const url = new URL(href)
        if (url.protocol === 'http:' || url.protocol === 'https:') {
          isExternal = true
          hostname = url.hostname.replace(/^www\./i, '')
        }
      } catch {
        // 非 http(s) 链接保持默认行为
      }
      if (!isExternal) {
        return `<a href="${safeHref}"${safeTitle}>${label}</a>`
      }
      const badge = hostname ? `<span class="link-source">${escapeAttr(hostname)}</span>` : ''
      return `<a href="${safeHref}"${safeTitle} target="_blank" rel="noopener noreferrer">${label}</a>${badge}`
    },
  },
})

// 裸 SVG / HTML 文档里的空行会让 Markdown 把画布和缩进源码拆开。
// 在块级解析前识别文档，流式输出尚未闭合时也按源码展示。
md.use({
  extensions: [{
    name: 'sourceDocument',
    level: 'block',
    start(src) {
      return src.search(/\n(?= {0,3}<(?:svg\b|html\b|!doctype\b|\?xml\b))/i)
    },
    tokenizer(src) {
      const root = /^ {0,3}(?:<\?xml\b[^>]*>\s*)?(?:<!doctype\b[^>]*>\s*)?<(svg|html)(?=[\s/>]|$)/i.exec(src)
      if (!root) return
      const lang = root[1]!.toLowerCase()
      const close = (lang === 'svg' ? /<\/svg\s*>/i : /<\/html\s*>/i).exec(src)
      const raw = close ? src.slice(0, close.index + close[0].length) : src
      return {type: 'code', raw, text: raw, lang}
    },
  }],
})

function renderMarkdown(text: string, breaks = false) {
  activeRenderScope = breaks ? 'r' : 'a'
  activeCodeIndex = 0
  return DOMPurify.sanitize(md.parse(text, {async: false, breaks}), {
    ADD_ATTR: ['target', 'rel'],
  })
}

type AnswerSegment =
  | { kind: 'markdown'; html: string; key: string }
  | { kind: 'mermaid'; code: string; key: string }

function parseAnswerSegments(text: string): AnswerSegment[] {
  activeRenderScope = 'a'
  activeCodeIndex = 0
  const tokens = md.lexer(text)
  const segments: AnswerSegment[] = []
  let buffer: TokensList[number][] = []
  let mdIdx = 0
  let mermaidIdx = 0

  const flush = () => {
    if (!buffer.length) return
    const list = Object.assign(buffer, {links: tokens.links}) as TokensList
    const html = DOMPurify.sanitize(md.parser(list), {
      ADD_ATTR: ['target', 'rel'],
    })
    segments.push({kind: 'markdown', html, key: `md-${mdIdx++}`})
    buffer = []
  }

  for (const token of tokens) {
    const lang = token.type === 'code'
        ? token.lang?.trim().split(/\s+/, 1)[0]?.toLowerCase() ?? ''
        : ''
    if (token.type === 'code' && lang === 'mermaid') {
      flush()
      segments.push({kind: 'mermaid', code: token.text, key: `m-${mermaidIdx++}`})
    } else {
      buffer.push(token)
    }
  }
  flush()
  return segments
}

// 每次追加正文都会替换整条消息，单独跟踪文本，避免反复解析已完成的思考过程。
const answerText = computed(() => props.msg.text)
const answerSegments = computed(() => parseAnswerSegments(answerText.value))
</script>


<style scoped>
/* 行：决定左对齐还是右对齐 */
.row {
  display: flex;
}

/* 气泡 + 引用块的纵向容器：不加这层，flex 行会把引用块横向摆到气泡右边 */
.bubble-wrap {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  /* assistant 占满整行（代码块/表格才不被压缩）；宽度上限只给 user 气泡用
     —— 这是 problem.md 第 12 条记过的坑，别在这里再限制一次 */
  flex: 1;
  min-width: 0;
}

.row-user .bubble-wrap {
  align-items: flex-end;
  flex: 0 1 auto;    /* user 不撑满，按内容收缩 */
  max-width: 90%;    /* 长问题尽量少换行，到 90% 才折 */
}

.row-error .bubble-wrap {
  max-width: 100%;
}

.row-user {
  justify-content: flex-end;
}

.row-assistant,
.row-error {
  justify-content: flex-start;
}

.row-assistant,
.row-error {
  /* 思考过程、正文和代码框相对输入框两侧等距内缩。 */
  padding-inline: var(--assistant-content-inset, 8px);
}

.reasoning-body {
  margin: 0;
  font-size: calc(var(--app-font-size) - 2px);
  line-height: 1.75;
  color: var(--text-2);
  overflow-wrap: anywhere;
}

/* 气泡公共 */
.bubble {
  padding: 10px 14px;
  border-radius: 14px;
  /* 基准字号：user 和 assistant 共用，各自的子元素继承这里 */
  font-size: var(--app-font-size);
  line-height: 1.7;
  white-space: pre-wrap; /* 保留后端回答里的换行 */
  word-break: break-word;
}

/* 单行保留胶囊形，多行限制圆角，避免首尾文字贴近弧边。 */
.bubble-user {
  max-width: 100%;
  min-width: 0;
  padding: 13px 20px;
  background: var(--accent-wash);
  color: var(--text-1);
  border-radius: 45px;
}

/* 最终回答：纯文本流，无背景无阴影，与页面完全融合 */
.bubble-assistant {
  width: 100%;       /* 父层已是 flex:1，这里补上让短内容也占满 */
  box-sizing: border-box;
  background: transparent;
  box-shadow: none;
  border: none;
  border-radius: 0;
  /* 字号和颜色都由 .bubble / body 统一提供，这里不再重复声明 */
  padding-inline: 0;
}

@media (prefers-reduced-motion: no-preference) {
  .bubble-assistant {
    animation: answer-in 0.2s ease-out;
  }

  .bubble-assistant.streaming :deep(> :last-child) {
    animation: chunk-in 0.18s ease-out;
  }

  @keyframes answer-in {
    from { opacity: 0; transform: translateY(4px); }
    to { opacity: 1; transform: translateY(0); }
  }

  @keyframes chunk-in {
    from { opacity: 0.35; }
    to { opacity: 1; }
  }
}

.answer-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  margin-block: 6px;
  color: var(--text-2);
  max-width: 100%;
  font-size: 14px;
  line-height: 22px;
}

.failure-message {
  display: flex;
  align-items: flex-start;
  gap: 7px;
}

.failure-message svg {
  flex: none;
  margin-top: 2.5px;
}

.markdown-body {
  white-space: normal;
}

.markdown-body :deep(p) {
  margin: 0 0 8px;
}

.markdown-body :deep(p:last-child) {
  margin-bottom: 0;
}

.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  margin: 4px 0;
  padding-left: 20px;
}

.markdown-body :deep(a) {
  color: var(--text-1);
  text-decoration: none;
  padding-bottom: 2px;
  background-image: repeating-linear-gradient(
    to right,
    currentColor 0,
    currentColor 2px,
    transparent 2px,
    transparent 4px
  );
  background-size: 100% 1.5px;
  background-repeat: no-repeat;
  background-position: 0 100%;
  box-decoration-break: clone;
  -webkit-box-decoration-break: clone;
}

.markdown-body :deep(a:hover) {
  opacity: 0.72;
}

.markdown-body :deep(.link-source) {
  display: inline-block;
  margin-left: 6px;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--bg-hover);
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
  vertical-align: middle;
  white-space: nowrap;
}

/* 代码块容器：纯白底 + 细灰边 + 圆角 */
/* ===== 代码块：工具栏（语言 + 复制/下载）+ 代码体 =====
   注意：这些元素是 v-html 注入的，没有 scoped 的 data-v 属性，
   必须用 :deep() 穿透，否则样式不生效 */
.markdown-body :deep(.code-block) {
  margin: 8px 0;
  border-radius: 10px;
  border: 1px solid var(--border);
  overflow: hidden;            /* 圆角裁切工具栏与代码体 */
  background: var(--bg-inset);
}

.markdown-body :deep(.code-toolbar) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  background: color-mix(in srgb, var(--theme-switch-track) 55%, var(--bg-inset));
  border-bottom: 1px solid var(--border-subtle);
  font-size: 12px;
  color: var(--text-2);
}

.markdown-body :deep(.code-toggle) {
  border: none;
  background: transparent;
  color: var(--text-2);
  font-size: 12px;
  min-width: 0;
  padding: 3px 6px;
  margin-left: -6px;
  border-radius: 5px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  transition: background 0.15s, color 0.15s;
}

@media (hover: hover) {
  .markdown-body :deep(.code-toggle:hover) {
    background: var(--bg-hover-inset);
    color: var(--text-1);
  }
}

.markdown-body :deep(.code-toggle-icon) {
  flex-shrink: 0;
  transition: transform 0.15s ease;
}

.markdown-body :deep(.code-block.collapsed .code-toggle-icon) {
  transform: rotate(-90deg);
}

/* 代码体包一层，作为折叠裁切/定位的上下文 */
.markdown-body :deep(.code-body) {
  position: relative;
}

/* 折叠态只保留前 N 行完整预览（N 由 buildCodeBlock 注入）。
   ★ 只加 padding-top：overflow 在 padding box 边缘裁切，把上下 padding 都算进
   max-height 的话，下一行会从 padding-bottom 里露出半截 */
.markdown-body :deep(.code-block.collapsed .code-body pre code) {
  max-height: calc(var(--code-preview-lines, 4) * 1.6em + 12px);
  overflow: hidden;
}

/* 短代码块：语言名只是标签，不是按钮 */
.markdown-body :deep(.code-lang-wrap) {
  display: inline-flex;
  align-items: center;
  min-width: 0;
  padding: 3px 0;
  color: var(--text-2);
  font-size: 12px;
}

/* 底部整宽操作条：折叠态「展开全部 · 共 N 行」，展开态「收起代码」 */
.markdown-body :deep(.code-fold-bar) {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  width: 100%;
  height: 34px;
  padding: 0 12px;
  border: none;
  border-top: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--theme-switch-track) 55%, var(--bg-inset));
  color: var(--text-2);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

@media (hover: hover) {
  .markdown-body :deep(.code-fold-bar:hover) {
    background: var(--bg-hover-inset);
    color: var(--text-1);
  }
}

.markdown-body :deep(.code-fold-icon) {
  flex-shrink: 0;
  transition: transform 0.15s ease;
}

/* 展开态：底栏变成「收起代码」，箭头朝上 */
.markdown-body :deep(.code-block:not(.collapsed) .code-fold-icon) {
  transform: rotate(180deg);
}

.markdown-body :deep(.code-toggle:focus-visible),
.markdown-body :deep(.code-fold-bar:focus-visible),
.markdown-body :deep(.code-btn:focus-visible),
.markdown-body :deep(.md-table-btn:focus-visible) {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.markdown-body :deep(.code-lang) {
  font-family: Consolas, monospace;
  text-transform: lowercase;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.markdown-body :deep(.code-actions) {
  flex-shrink: 0;
  display: flex;
  gap: 2px;
}

.markdown-body :deep(.code-btn) {
  border: none;
  background: transparent;
  color: var(--text-2);
  font-size: 12px;
  padding: 3px 8px;
  border-radius: 5px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
  /* 按钮里有 svg，inline-flex + gap 才能和文字垂直居中 */
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

/* 运行按钮：和复制之间的分隔线。
   ★ 不能用 border-left —— border 属于按钮自己的盒模型，hover 时
   背景色铺满整个 border-box，那条线就被灰色块一起包进去了。
   改用伪元素，线画在按钮外面，不参与 hover 背景。

   ★ 间距要对称：按钮间总间隙 = .code-actions 的 gap(2px) + 这里的 margin-left(7px) = 9px。
   9 - 线宽 1 = 8，左右各 4px → 线左边缘 = 按钮左边缘 - 5px。
   总间隙如果是奇数（比如 7px）就永远分不匀，只能是 4/2。 */
.markdown-body :deep(.code-run) {
  position: relative;
  margin-left: 7px;
  /* 与其他按钮统一内边距：线在盒子外面，不需要额外左留白 */
  padding-left: 8px;
  /* 恢复全圆角：左边不再是直角 */
  border-radius: 5px;
}

.markdown-body :deep(.code-run)::before {
  content: '';
  position: absolute;
  left: -5px;
  top: 50%;
  width: 1px;
  height: 12px;
  margin-top: -6px;
  background: var(--border);
  /* 线是装饰，别挡住按钮的点击区域 */
  pointer-events: none;
}
@media (hover: hover) {
  .markdown-body :deep(.code-btn:hover) {
    background: var(--bg-hover-inset);
    color: var(--text-1);
  }
}
.markdown-body :deep(.code-btn.done) {
  color: var(--success-text);
}

/* 基础态（手机端）：保持横向滚动，行为不变 */
.markdown-body :deep(pre) {
  background: transparent;     /* 背景/圆角交给 .code-block（工具栏与代码体共用一块底） */
  border-radius: 0;
  margin: 0;
  padding: 0;
  /* 保留缩进，长串在框内软换行，不改变复制的源码。 */
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
  tab-size: 4;
}

/* 块内代码：透明底，颜色全部交给高亮主题 */
.markdown-body :deep(pre code) {
  display: block;
  overflow: visible; /* 覆盖 highlight.js 的横向滚动 */
  background: transparent;
  padding: 12px 16px;
  /* ★ 代码块字号只写在这里：字体实际由 <pre code> 控制，
     写在 <pre> 上会被它自己的 font-size 覆盖掉（之前踩过）
     手机端在 @media (max-width: 768px) 里单独覆盖成 12px */
  font-size: 13px;
  line-height: 1.6;
}

/* 行内代码：浅灰小块（保留你原来的） */
.markdown-body :deep(code) {
  background: var(--bg-hover);
  padding: 2px 5px;
  border-radius: 4px;
  font-size: 13px;
  font-family: Consolas, monospace;
}

/* ===== Markdown 表格：圆角卡片 + 工具栏（复制 Markdown / 导出 CSV） =====
   工具栏固定在卡片顶部，表格在 .md-table-scroll 里横向滚动 */
.markdown-body :deep(.md-table-block) {
  margin: 10px 0;
  max-width: 100%;
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
  background: var(--bg-raised);
}

.markdown-body :deep(.md-table-bar) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px 6px 12px;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--text-2);
  font-size: 12px;
  line-height: 1;
}

.markdown-body :deep(.md-table-title) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  white-space: nowrap;
}

.markdown-body :deep(.md-table-actions) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.markdown-body :deep(.md-table-btn) {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 9px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: transparent;
  color: var(--text-2);
  font-family: inherit;
  font-size: 12px;
  line-height: 1.3;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}

.markdown-body :deep(.md-table-btn svg) {
  flex-shrink: 0;
}

@media (hover: hover) {
  .markdown-body :deep(.md-table-btn:hover) {
    background: var(--bg-hover-inset);
    border-color: var(--border-strong);
    color: var(--text-1);
  }
}

.markdown-body :deep(.md-table-btn.done) {
  color: var(--success-text);
  border-color: color-mix(in srgb, var(--success-text) 35%, var(--border));
}

.markdown-body :deep(.md-table-scroll) {
  overflow-x: auto;
  scrollbar-width: thin;
  scrollbar-color: var(--scroll-thumb) transparent;
  -webkit-overflow-scrolling: touch;
}

.markdown-body :deep(table) {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
  line-height: 1.6;
  text-align: left;
}

.markdown-body :deep(th),
.markdown-body :deep(td) {
  padding: 9px 14px;
  /* 给每列一个下限：窄屏上短标签列不会被挤成两三个字一行 */
  min-width: 5em;
  text-align: left;
  vertical-align: top;
  overflow-wrap: anywhere;
}

.markdown-body :deep(thead th) {
  /* 不另铺底色：和顶部工具栏共用卡片底色，避免两块颜色拼接 */
  color: var(--text-1);
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  border-bottom: 1px solid var(--border);
}

.markdown-body :deep(tbody td) {
  border-top: 1px solid var(--border-subtle);
  color: var(--text-1);
}

/* 第一行紧贴表头，表头底边已经有一条分隔线，不重复画 */
.markdown-body :deep(tbody tr:first-child td) {
  border-top: none;
}

@media (hover: hover) {
  .markdown-body :deep(tbody tr:hover td) {
    background: color-mix(in srgb, var(--bg-hover-inset) 55%, transparent);
  }
}


/* ===== 知识库引用 ===== */
.citations {
  margin-top: 6px;
  width: 100%;
}

.cite-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-2);
  font-size: 12px;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.cite-toggle:hover {
  background: var(--bg-hover);
  color: var(--accent-brand);
}

.cite-arrow {
  display: inline-block;
  font-size: 10px;
  transition: transform 0.15s;
}

.cite-arrow.open {
  transform: rotate(90deg);
}

.cite-list {
  list-style: none;
  margin: 4px 0 0;
  padding: 0;
}

.cite-list li {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 5px 9px;
  margin-bottom: 4px;
  background: var(--bg-sunken);
  border-left: 2px solid var(--accent-border);
  border-radius: 0 7px 7px 0;
  font-size: 12px;
  line-height: 1.6;
}

.cite-title {
  /* 颜色不单独指定，继承 style.css 里 body 的全局色（#0f1115） */
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-score {
  flex-shrink: 0;
  color: var(--text-2);
  font-family: Consolas, monospace;
}

.cite-id {
  flex-shrink: 0;
  color: var(--text-disabled);
  font-family: Consolas, monospace;
}

/* ===== 移动端 ===== */
@media (max-width: 768px) {
  .trace ~ .bubble-assistant {
    padding-top: 0;
  }

  .trace ~ .bubble-assistant :deep(> :first-child) {
    margin-top: 0;
  }

  /* 用户气泡放宽：窄屏下 72% 会显得太局促 */
  .row-user .bubble-wrap {
    max-width: 86%;
  }

  /* 代码块字号必须写在 <pre code> 上——字体实际由它控制，
     写在 <pre> 上会被它自己的 font-size 覆盖掉（之前这里就是无效的） */
  .markdown-body :deep(pre code) {
    font-size: 12px;
    line-height: 1.55;
    padding: 10px 12px;
  }

  /* 工具栏按钮：手机上加大触摸区域 */
  .markdown-body :deep(.code-btn) {
    padding: 6px 10px;
    font-size: 13px;
  }

  /* 折叠控件热区加大；预览高度按移动端字号/内边距重算 */
  .markdown-body :deep(.code-toggle) {
    min-height: 36px;
    padding: 6px 8px;
    margin-left: -8px;
    font-size: 13px;
  }

  .markdown-body :deep(.code-lang-wrap) {
    font-size: 13px;
  }

  .markdown-body :deep(.code-fold-bar) {
    height: 40px;
    font-size: 13px;
  }

  /* 移动端字号 12px / line-height 1.55 / 上 padding 10px，预览高度跟着重算 */
  .markdown-body :deep(.code-block.collapsed .code-body pre code) {
    max-height: calc(var(--code-preview-lines, 4) * 1.55em + 10px);
  }

  /* 行内代码同步缩小，和块代码保持比例 */
  .markdown-body :deep(code) {
    font-size: 12px;
    padding: 1px 4px;
  }

  /* 表格字号收一点，内边距也收紧；横向滚动由 .md-table-scroll 负责 */
  .markdown-body :deep(th),
  .markdown-body :deep(td) {
    padding: 8px 10px;
    font-size: 13px;
  }

  .markdown-body :deep(thead th) {
    font-size: 12px;
  }

  /* 首列通常是行标签，窄屏上别被挤成两三个字一行 */
  .markdown-body :deep(th:first-child),
  .markdown-body :deep(td:first-child) {
    white-space: nowrap;
  }

  /* 表格工具栏按钮：手机上加大触摸区域 */
  .markdown-body :deep(.md-table-btn) {
    padding: 6px 9px;
  }

  /* 移动端：横向滚动条默认隐藏（滑动功能保留，PC 不受影响） */
  .markdown-body :deep(.md-table-scroll) {
    scrollbar-width: none;        /* Firefox */
  }

  .markdown-body :deep(.md-table-scroll)::-webkit-scrollbar {
    display: none;                /* WebKit / Android Chrome */
  }

}

/* 用量统计：assistant 回答下方的一行小字
   用 .bubble-wrap 前缀提高特异性，避免被气泡/正文的颜色规则盖掉 */
.bubble-wrap .usage-line {
  display: block;
  margin: 4px 4px 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--text-2);
}
</style>
