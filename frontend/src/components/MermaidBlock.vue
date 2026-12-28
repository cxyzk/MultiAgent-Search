<template>
  <div class="mermaid-block">
    <div class="mermaid-toolbar">
      <div class="mermaid-switch" role="tablist" :aria-label="t('mermaid.viewAria')">
        <button
            type="button"
            role="tab"
            :aria-selected="view === 'diagram'"
            :class="{ active: view === 'diagram' }"
            :disabled="streaming && !svg"
            @click="switchTo('diagram')"
        >
          Diagram
        </button>
        <button
            type="button"
            role="tab"
            :aria-selected="view === 'code'"
            :class="{ active: view === 'code' }"
            @click="switchTo('code')"
        >
          Code
        </button>
      </div>

      <button
          type="button"
          class="mermaid-copy"
          :class="{ done: copied === 'ok' }"
          @click="copyCode"
      >
        {{ copied === 'ok' ? t('common.copied') : copied === 'fail' ? t('common.copyFailed') : t('common.copy') }}
      </button>
    </div>

    <div v-if="view === 'diagram'" class="mermaid-diagram">
      <div v-if="svg" class="mermaid-svg" v-html="svg"></div>
      <div v-else-if="rendering" class="mermaid-status">{{ t('mermaid.rendering') }}</div>
      <div v-else-if="error" class="mermaid-status mermaid-error">{{ t('mermaid.renderFailed', { error }) }}</div>
    </div>

    <div v-else class="mermaid-code">
      <div v-if="error && !streaming" class="mermaid-error-tip">
        {{ t('mermaid.syntaxFallback', { error }) }}
      </div>
      <pre><code>{{ code }}</code></pre>
    </div>
  </div>
</template>

<script setup lang="ts">
import {ref, watch, onBeforeUnmount} from 'vue'
import {resolvedTheme} from '../config/theme'
import {t} from '../i18n'

const props = defineProps<{ code: string; streaming?: boolean }>()

const view = ref<'diagram' | 'code'>(props.streaming ? 'code' : 'diagram')
const svg = ref('')
const error = ref('')
const rendering = ref(false)
const copied = ref<'idle' | 'ok' | 'fail'>('idle')

let mermaidSeq = 0
let renderToken = 0
let copyTimer: number | undefined
let disposed = false

let mermaidLoader: Promise<typeof import('mermaid')['default']> | null = null
function loadMermaid() {
  if (!mermaidLoader) {
    mermaidLoader = import('mermaid').then(mod => mod.default)
  }
  return mermaidLoader
}

async function renderDiagram(): Promise<void> {
  const source = props.code.trim()
  if (!source) {
    svg.value = ''
    error.value = ''
    return
  }

  const token = ++renderToken
  rendering.value = true
  error.value = ''

  try {
    const mermaid = await loadMermaid()
    if (disposed || token !== renderToken) return

    mermaid.initialize({
      startOnLoad: false,
      securityLevel: 'strict',
      theme: resolvedTheme.value === 'dark' ? 'dark' : 'default',
    })

    const id = `mermaid-${Date.now()}-${++mermaidSeq}`
    const result = await mermaid.render(id, source)
    if (disposed || token !== renderToken) return

    svg.value = result.svg
  } catch (err) {
    if (disposed || token !== renderToken) return
    svg.value = ''
    error.value = err instanceof Error ? err.message : t('mermaid.unknownError')
    view.value = 'code'
  } finally {
    if (!disposed && token === renderToken) {
      rendering.value = false
    }
  }
}

function switchTo(target: 'diagram' | 'code'): void {
  if (target === 'diagram' && props.streaming && !svg.value) return
  view.value = target
  if (target === 'diagram' && !svg.value && !rendering.value) {
    void renderDiagram()
  }
}

async function copyCode(): Promise<void> {
  let ok = false
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(props.code)
      ok = true
    } catch {
      ok = false
    }
  }
  if (!ok) {
    const textarea = document.createElement('textarea')
    textarea.value = props.code
    textarea.style.position = 'fixed'
    textarea.style.opacity = '0'
    document.body.appendChild(textarea)
    textarea.select()
    ok = document.execCommand('copy')
    document.body.removeChild(textarea)
  }

  copied.value = ok ? 'ok' : 'fail'
  window.clearTimeout(copyTimer)
  copyTimer = window.setTimeout(() => {
    copied.value = 'idle'
  }, 1500)
}

watch(
    () => [props.code, props.streaming, resolvedTheme.value] as const,
    ([, isStreaming], prev) => {
      if (isStreaming) {
        // 流式输出尚未闭合，先保留源码视图，避免反复触发语法错误闪烁
        view.value = 'code'
        return
      }
      // 从流式切换到完成，自动切回 Diagram 视图
      if (prev?.[1] === true) {
        view.value = 'diagram'
      }
      void renderDiagram()
    },
    {immediate: true},
)

onBeforeUnmount(() => {
  disposed = true
  window.clearTimeout(copyTimer)
})
</script>

<style scoped>
.mermaid-block {
  margin: 8px 0;
  border-radius: 10px;
  border: 1px solid var(--border);
  overflow: hidden;
  background: var(--bg-inset);
}

.mermaid-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 12px;
  background: color-mix(in srgb, var(--theme-switch-track) 55%, var(--bg-inset));
  border-bottom: 1px solid var(--border-subtle);
}

.mermaid-switch {
  display: inline-flex;
  padding: 2px;
  border-radius: 8px;
  background: var(--theme-switch-track);
  box-shadow: inset 0 0 0 1px var(--border);
}

.mermaid-switch button {
  border: none;
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.2;
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.mermaid-switch button:hover:not(:disabled):not(.active) {
  color: var(--text-1);
}

.mermaid-switch button.active {
  background: var(--theme-switch-selected);
  color: var(--text-1);
  box-shadow: 0 1px 2px var(--shadow-color-1);
}

.mermaid-switch button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.mermaid-copy {
  border: none;
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  padding: 3px 8px;
  border-radius: 5px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

@media (hover: hover) {
  .mermaid-copy:hover {
    background: var(--bg-hover-inset);
    color: var(--text-1);
  }
}

.mermaid-copy.done {
  color: var(--success-text);
}

.mermaid-diagram {
  padding: 16px;
  overflow-x: auto;
}

.mermaid-svg {
  display: flex;
  justify-content: center;
  min-width: 0;
}

.mermaid-svg :deep(svg) {
  max-width: 100%;
  height: auto;
}

.mermaid-status {
  text-align: center;
  font-size: 13px;
  color: var(--text-2);
  padding: 12px 0;
}

.mermaid-error {
  color: var(--danger-text);
}

.mermaid-error-tip {
  padding: 8px 16px 0;
  font-size: 12px;
  color: var(--danger-text);
}

.mermaid-block .mermaid-code pre {
  margin: 0;
  padding: 12px 16px;
  background: transparent;
  border-radius: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
  tab-size: 4;
}

.mermaid-block .mermaid-code code {
  display: block;
  background: transparent;
  padding: 0;
  border-radius: 0;
  font-family: Consolas, monospace;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-1);
}
</style>
