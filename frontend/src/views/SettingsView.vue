<script setup lang="ts">
import {computed, defineAsyncComponent, nextTick, onMounted, onBeforeUnmount, ref, watch} from 'vue'
import {useRoute, useRouter} from 'vue-router'
import request from '../api'
import {ctrlEnter} from '../config/settings'
import type {SettingsSection} from '../config/settings'
import type {Account} from '../api'
import {theme, setTheme, fontFamily, setFontFamily, fontOptions, fontSize, setFontSize, fontSizeOptions} from '../config/theme'
import type {FontFamily, FontSize} from '../config/theme'
import {locale, setLocale, localeOptions, t} from '../i18n'
import type {Locale} from '../i18n'
import MemoryPanel from '../components/MemoryPanel.vue'
import MobileMenuIcon from '../components/MobileMenuIcon.vue'

const props = defineProps<{account: Account; mobile: boolean; drawerOpen: boolean}>()
const emit = defineEmits<{'open-menu': []}>()

const KbPanel = defineAsyncComponent(() => import('../components/KbPanel.vue'))
const UsersPanel = defineAsyncComponent(() => import('../components/UsersPanel.vue'))
const pages = computed(() => [
  {id: 'general', label: t('settings.page.general'), group: 'preferences', keywords: t('settings.page.general.keywords'),
    description: t('settings.page.general.desc'),
    icon: 'M9.5 4.2 10 2h4l.5 2.2 2.2 1.3 2.2-.7 2 3.4-1.7 1.6v4.4l1.7 1.6-2 3.4-2.2-.7-2.2 1.3L14 22h-4l-.5-2.2-2.2-1.3-2.2.7-2-3.4 1.7-1.6V9.8L3.1 8.2l2-3.4 2.2.7Z'},
  {id: 'appearance', label: t('settings.page.appearance'), group: 'preferences', keywords: t('settings.page.appearance.keywords'),
    description: t('settings.page.appearance.desc'),
    icon: 'M12 3a9 9 0 1 0 0 18c2 0 2.8-1.6 1.6-3.2-1.1-1.5-.1-3.6 1.7-3.6H18a3 3 0 0 0 3-3C21 6.6 17 3 12 3Z M7 12h.2M9 8.5h.2M13 7h.2M17 10h.2'},
  {id: 'shortcuts', label: t('settings.page.shortcuts'), group: 'preferences', keywords: t('settings.page.shortcuts.keywords'),
    description: t('settings.page.shortcuts.desc'),
    icon: 'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM6 9h.2M10 9h.2M14 9h.2M18 9h.2M6 12h.2M10 12h.2M14 12h.2M18 12h.2M8 15.5h8'},
  {id: 'personalization', label: t('settings.page.personalization'), group: 'personal', keywords: t('settings.page.personalization.keywords'),
    description: t('settings.page.personalization.desc'),
    icon: 'M12 5a3 3 0 0 0-5.9.8A4 4 0 0 0 4 12a4 4 0 0 0 2 6 3 3 0 0 0 6 .8V5Zm0 0a3 3 0 0 1 5.9.8A4 4 0 0 1 20 12a4 4 0 0 1-2 6 3 3 0 0 1-6 .8M4 12h2m12 0h2M9 9q3 0 3 3m0 4q0-3 3-3'},
  {id: 'account', label: t('settings.page.account'), group: 'personal', keywords: t('settings.page.account.keywords'),
    description: t('settings.page.account.desc'),
    icon: 'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1'},
  {id: 'knowledge', label: t('settings.page.knowledge'), group: 'admin', keywords: t('settings.page.knowledge.keywords'),
    description: t('settings.page.knowledge.desc'),
    icon: 'M12 6C9 4 5 4 2 5v14c3-1 7-1 10 1 3-2 7-2 10-1V5c-3-1-7-1-10 1Zm0 0v14'},
  {id: 'users', label: t('settings.page.users'), group: 'admin', keywords: t('settings.page.users.keywords'),
    description: t('settings.page.users.desc'),
    icon: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75'},
] as const)
const route = useRoute()
const router = useRouter()
const query = ref('')
const showInfo = ref(false)
const mounted = ref(false)
const openDropdown = ref<'font' | 'fontSize' | 'language' | null>(null)
const currentFontLabel = computed(() => {
  if (fontFamily.value === 'system') return t('settings.font.system')
  return fontOptions.find(o => o.id === fontFamily.value)?.label ?? t('settings.font.system')
})
const currentLocaleLabel = computed(() =>
  localeOptions.find(o => o.id === locale.value)?.label ?? localeOptions[0].label
)

function fontOptionLabel(id: FontFamily, fallback: string) {
  return id === 'system' ? t('settings.font.system') : fallback
}

function toggleDropdown(name: 'font' | 'fontSize' | 'language') {
  openDropdown.value = openDropdown.value === name ? null : name
}

function chooseFont(id: FontFamily) {
  setFontFamily(id)
  openDropdown.value = null
}

function chooseFontSize(size: FontSize) {
  setFontSize(size)
  openDropdown.value = null
}

function chooseLocale(id: Locale) {
  setLocale(id)
  openDropdown.value = null
}

function onPointerDownOutside(event: PointerEvent) {
  if (!openDropdown.value) return
  const target = event.target as HTMLElement | null
  if (!target?.closest('.dropdown')) openDropdown.value = null
}

function onDialogCancel() {
  if (openDropdown.value) {
    openDropdown.value = null
    return
  }
  back()
}

function onDialogEsc(event: KeyboardEvent) {
  if (openDropdown.value) {
    event.stopPropagation()
    openDropdown.value = null
    return
  }
  if (props.mobile) back()
}
const summaryOpen = computed(() => route.name === 'memory-summary')
const isAdmin = computed(() => props.account.role === 'admin')
const visiblePages = computed(() => pages.value.filter(p => p.group !== 'admin' || isAdmin.value))
watch(() => (route.params.section === 'knowledge' || route.params.section === 'users') && !isAdmin.value, denied => {
  if (denied) void router.replace({name: 'settings', params: {section: props.mobile ? '' : 'general'}})
}, {immediate: true})
const selected = computed(() => {
  const section = summaryOpen.value ? 'personalization' : route.params.section
  return visiblePages.value.find(p => p.id === section)
})
const active = computed(() => selected.value ?? pages.value[0])
const overview = computed(() => props.mobile && !selected.value)
const groups = computed(() => {
  const headings = props.mobile ? (['personal', 'preferences'] as const) : (['preferences', 'personal'] as const)
  const allHeadings = isAdmin.value ? [...headings, 'admin' as const] : [...headings]
  const labelMap = {
    preferences: t('settings.group.preferences'),
    personal: t('settings.group.personal'),
    admin: t('settings.group.admin'),
  }
  const term = query.value.trim().toLowerCase()
  return allHeadings.map(groupKey => {
    const items = visiblePages.value.filter(p => p.group === groupKey && (p.label + ' ' + p.keywords).toLowerCase().includes(term))
    if (props.mobile && groupKey === 'personal') items.reverse()
    return {label: labelMap[groupKey], items}
  }).filter(group => group.items.length)
})

const dialog = ref<HTMLDialogElement>()

// 手机上的设置是抽屉下方的页面。只有桌面弹窗需要进入浏览器顶层。
function showPanel() {
  const panel = dialog.value
  if (!panel) return
  if (panel.open) panel.close()
  if (props.mobile) panel.show()
  else panel.showModal()
}

watch(() => props.mobile, () => {
  query.value = ''
  showInfo.value = false
  showPanel()
}, {flush: 'post'})

const modes = computed(() => [
  {id: 'system', label: t('settings.theme.system'), icon: 'M4 4h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM9 17v4h6v-4'},
  {id: 'light', label: t('settings.theme.light'), icon: 'M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5'},
  {id: 'dark', label: t('settings.theme.dark'), icon: 'M12 2a10 10 0 1 0 10 10A7 7 0 0 1 12 2Z'},
] as const)
const modifier = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl'
const shortcuts = computed(() => [
  {label: t('settings.shortcut.send'), keys: ctrlEnter.value ? [modifier, 'Enter'] : ['Enter']},
  {label: t('settings.shortcut.newline'), keys: ctrlEnter.value ? ['Enter'] : ['Shift', 'Enter']},
  {label: t('settings.shortcut.openSettings'), keys: [modifier, ',']},
  {label: t('settings.shortcut.closeSettings'), keys: ['Esc']},
])

const body = ref<HTMLElement>()
const enabled = ref<boolean>()
const updating = ref(false)
const error = ref('')

async function select(id?: SettingsSection) {
  if (!id) return
  const state = {fromChat: !!history.state?.fromChat, fromList: overview.value || !!history.state?.fromList}
  const target = {name: 'settings', params: {section: id}, state}
  const failure = await (overview.value ? router.push(target) : router.replace(target))
  if (failure && active.value.id !== id) return
  query.value = ''
  showInfo.value = false
  await nextTick()
  body.value?.scrollTo(0, 0)
  body.value?.focus({preventScroll: true})
}

function close() {
  if (window.history.state?.fromChat) router.go(window.history.state.fromList ? -2 : -1)
  else void router.replace('/')
}

function back() {
  if (!props.mobile || overview.value) close()
  else if (history.state?.fromList) router.back()
  else void router.replace({path: '/settings', state: {fromChat: !!history.state?.fromChat}})
}

function closeSummary() {
  if (history.state?.fromPersonalization) router.back()
  else void router.replace('/settings/personalization')
}

async function updateMemory() {
  if (updating.value) return
  updating.value = true
  error.value = ''
  try {
    if (enabled.value === undefined) {
      enabled.value = (await request.get('/memories/settings')).data.enabled
    } else {
      enabled.value = (await request.put('/memories/settings', {enabled: !enabled.value})).data.enabled
    }
  } catch {
    error.value = enabled.value === undefined ? t('settings.memoryReadError') : t('settings.memoryUpdateError')
  } finally {
    updating.value = false
  }
}

watch(() => active.value.id, id => {
  if (id === 'personalization' && enabled.value === undefined) void updateMemory()
}, {immediate: true})

onMounted(() => {
  showPanel()
  mounted.value = true
  document.addEventListener('pointerdown', onPointerDownOutside)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onPointerDownOutside)
  dialog.value?.close()
})
</script>

<template>
  <dialog class="settings" ref="dialog" :aria-label="t('settings.title')" :class="{mobile}" :inert="mobile && drawerOpen"
          @cancel.prevent="onDialogCancel" @keydown.esc="onDialogEsc">
    <header v-if="mobile" class="mobile-head" tabindex="-1" autofocus>
      <!-- 两个独立按钮，返回列表时不沿用箭头的按压和焦点状态。 -->
      <button v-if="overview" :aria-label="t('settings.openMenu')" :aria-expanded="drawerOpen" @click="emit('open-menu')">
        <MobileMenuIcon/>
      </button>
      <button v-else :aria-label="t('settings.back')" @click="back">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M20 12H4m7-7-7 7 7 7"/>
        </svg>
      </button>
      <h2>{{ overview ? t('settings.title') : active.label }}</h2>
      <button v-if="overview" :aria-label="t('settings.infoAria')" :aria-expanded="showInfo" @click="showInfo = !showInfo">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="10"/><path d="M12 11v6M12 7v.5"/>
        </svg>
      </button>
    </header>
    <button v-else class="close" :aria-label="t('settings.close')" @click="back">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 5 14 14M19 5 5 19"/></svg>
    </button>
    <div v-if="!mobile" class="search-bar">
      <label>
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.8"/><path d="m16 16 5 5"/></svg>
        <input v-model="query" type="search" :placeholder="t('settings.search')" :aria-label="t('settings.search')"
               @keydown.enter.prevent="!$event.isComposing && select(groups[0]?.items[0]?.id)">
      </label>
    </div>
    <nav v-if="!mobile || overview" :aria-label="t('settings.navAria')">
      <div v-if="overview && showInfo" class="info" role="status">
        {{ t('settings.infoText') }}
      </div>
      <div v-if="overview" class="intro">
        <h3>{{ t('settings.introTitle') }}</h3>
        <p>{{ t('settings.introDesc') }}</p>
        <button @click="select('personalization')">{{ t('settings.goToSettings') }}</button>
      </div>
      <section v-for="group in groups" :key="group.label">
        <h3 v-if="!mobile">{{ group.label }}</h3>
        <button v-for="page in group.items" :key="page.id" :aria-current="!mobile && active.id === page.id ? 'page' : undefined"
                @click="select(page.id)">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path :d="page.icon"/>
            <circle v-if="page.id === 'general'" cx="12" cy="12" r="3.3"/>
          </svg>
          {{ page.label }}
        </button>
      </section>
      <p v-if="!groups.length" role="status">{{ t('settings.noMatches') }}</p>
    </nav>

    <div v-if="!overview" ref="body" class="body" tabindex="-1" :autofocus="!mobile">
      <div class="content">
        <header>
          <h2 v-if="!mobile">{{ active.label }}</h2>
          <p>{{ active.description }}</p>
        </header>
        <template v-if="active.id === 'general'">
          <section>
            <h3>{{ t('settings.inputSection') }}</h3>
            <div class="box">
              <div class="row input-row">
                <div>
                  <strong>{{ t('settings.sendMessage') }}</strong>
                  <p>{{ ctrlEnter ? t('settings.newlineWithEnter') : t('settings.newlineWithShiftEnter') }}</p>
                </div>
                <div class="segment" role="radiogroup" :aria-label="t('settings.sendMessage')">
                  <label v-for="combo in [false, true]" :key="String(combo)">
                    <input v-model="ctrlEnter" type="radio" name="send" :value="combo">
                    {{ combo ? modifier + '+Enter' : 'Enter' }}
                  </label>
                </div>
              </div>
            </div>
          </section>
        </template>

        <section v-if="active.id === 'personalization'" class="personalization">
          <h3>{{ t('settings.longTermMemory') }}</h3>
          <p>{{ t('settings.longTermMemoryDesc') }}</p>
          <div class="memory-options">
            <div class="row">
              <div>
                <strong>{{ t('settings.enableMemory') }}</strong>
                <p>{{ t('settings.enableMemoryDesc') }}</p>
              </div>
              <span v-if="enabled === undefined && !error" class="switch-placeholder" aria-busy="true"
                    :aria-label="t('settings.memoryLoading')"/>
              <small v-else-if="enabled === undefined" class="memory-unavailable">{{ t('settings.memoryUnavailable') }}</small>
              <button v-else role="switch" :aria-label="t('settings.enableMemory')" :aria-checked="enabled"
                      :disabled="updating" @click="updateMemory()"/>
            </div>
            <div class="row">
              <div>
                <strong>{{ t('settings.memorySummary') }}</strong>
                <p>{{ t('settings.memorySummaryDesc') }}</p>
              </div>
              <button class="manage" aria-haspopup="dialog"
                      @click="router.push({name: 'memory-summary', state: {fromPersonalization: true}})">{{ t('settings.manage') }}</button>
            </div>
          </div>
          <p v-if="error" role="alert">{{ error }}<button class="link" @click="updateMemory()">{{ t('common.retry') }}</button></p>
          <p>{{ t('settings.memoryDisabledNote') }}</p>
        </section>

        <div v-if="active.id === 'appearance'" class="box">
          <div class="row theme-row">
            <strong>{{ t('settings.theme') }}</strong>
            <div class="theme-switch" role="radiogroup" :aria-label="t('settings.theme')">
              <label v-for="mode in modes" :key="mode.id" :title="mode.label">
                <input type="radio" name="theme" :aria-label="mode.label"
                       :checked="theme === mode.id" @change="setTheme(mode.id)">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="mode.icon"/></svg>
              </label>
            </div>
          </div>
          <div class="row">
            <strong>{{ t('settings.font') }}</strong>
            <div class="dropdown">
              <button type="button" class="dropdown-trigger" aria-haspopup="listbox"
                      :aria-expanded="openDropdown === 'font'" @click="toggleDropdown('font')">
                <span>{{ currentFontLabel }}</span>
                <svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5"/></svg>
              </button>
              <div v-if="openDropdown === 'font'" class="dropdown-menu" role="listbox" :aria-label="t('settings.font')">
                <button v-for="opt in fontOptions" :key="opt.id" type="button" role="option"
                        class="dropdown-option" :class="{selected: fontFamily === opt.id}"
                        :aria-selected="fontFamily === opt.id" @click="chooseFont(opt.id)">
                  <span>{{ fontOptionLabel(opt.id, opt.label) }}</span>
                  <svg v-if="fontFamily === opt.id" class="check" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>
                </button>
              </div>
            </div>
          </div>
          <div class="row">
            <strong>{{ t('settings.fontSize') }}</strong>
            <div class="dropdown">
              <button type="button" class="dropdown-trigger" aria-haspopup="listbox"
                      :aria-expanded="openDropdown === 'fontSize'" @click="toggleDropdown('fontSize')">
                <span>{{ fontSize }}px</span>
                <svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5"/></svg>
              </button>
              <div v-if="openDropdown === 'fontSize'" class="dropdown-menu" role="listbox" :aria-label="t('settings.fontSize')">
                <button v-for="size in fontSizeOptions" :key="size" type="button" role="option"
                        class="dropdown-option" :class="{selected: fontSize === size}"
                        :aria-selected="fontSize === size" @click="chooseFontSize(size)">
                  <span>{{ size }}px</span>
                  <svg v-if="fontSize === size" class="check" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>
                </button>
              </div>
            </div>
          </div>
          <div class="row">
            <strong>{{ t('settings.language') }}</strong>
            <div class="dropdown">
              <button type="button" class="dropdown-trigger" aria-haspopup="listbox"
                      :aria-expanded="openDropdown === 'language'" @click="toggleDropdown('language')">
                <span>{{ currentLocaleLabel }}</span>
                <svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5"/></svg>
              </button>
              <div v-if="openDropdown === 'language'" class="dropdown-menu" role="listbox" :aria-label="t('settings.language')">
                <button v-for="opt in localeOptions" :key="opt.id" type="button" role="option"
                        class="dropdown-option" :class="{selected: locale === opt.id}"
                        :aria-selected="locale === opt.id" @click="chooseLocale(opt.id)">
                  <span>{{ opt.label }}</span>
                  <svg v-if="locale === opt.id" class="check" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>
                </button>
              </div>
            </div>
          </div>
        </div>

        <div v-if="active.id === 'shortcuts'" class="box">
          <div v-for="shortcut in shortcuts" :key="shortcut.label" class="row">
            <strong>{{ shortcut.label }}</strong>
            <div class="keys"><kbd v-for="key in shortcut.keys" :key="key">{{ key }}</kbd></div>
          </div>
        </div>

        <KbPanel v-if="active.id === 'knowledge' && isAdmin"/>
        <UsersPanel v-if="active.id === 'users' && isAdmin"/>
        <div v-if="active.id === 'account'" class="box">
          <div class="row"><strong>{{ t('settings.account.name') }}</strong><span>{{ account.display_name }}</span></div>
          <div class="row"><strong>{{ t('settings.account.email') }}</strong><span>{{ account.email }}</span></div>
          <div class="row"><strong>{{ t('settings.account.role') }}</strong><span>{{ account.role === 'admin' ? t('settings.account.admin') : t('settings.account.user') }}</span></div>
        </div>
      </div>
    </div>
  </dialog>
  <MemoryPanel v-if="mounted && summaryOpen" @close="closeSummary"/>
</template>

<style scoped>
.settings {
  --rail: clamp(210px, 21vw, 270px);
  --gutter: 20px;
  --content-width: 760px;
  position: fixed; inset: 0; margin: auto; padding: 0;
  width: min(94vw, calc(var(--rail) + var(--content-width) + 2 * var(--gutter) + 2px));
  height: min(840px, 92dvh);
  max-width: none; max-height: none; border: 1px solid var(--border);
  border-radius: 26px; background: var(--bg-raised); color: var(--text-1);
  box-shadow: 0 20px 70px var(--shadow-color-3);
  overflow: hidden; font-size: 14px; line-height: 1.5;
}
.settings[open] {
  display: grid; grid-template-columns: var(--rail) minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr); grid-template-areas: "search body" "nav body";
}
.settings::backdrop { background: var(--mask); }
button, input { background: none; font: inherit; color: inherit; padding: 0; border: 0; }
button, label { cursor: pointer; }
button:focus-visible, label:has(:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; }
svg { width: 19px; height: 19px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
p, h2, h3 { margin: 0; padding: 0; border: 0; min-width: 0; }
p, small { color: var(--text-2); font-size: 13px; }
.close {
  position: absolute; right: 16px; top: 16px; z-index: 1; border-radius: 50%;
  width: 38px; height: 38px; display: grid; place-items: center; color: var(--text-2);
}
.close:hover, nav button:hover { color: var(--text-1); background: var(--bg-hover-strong); }
.search-bar, nav { background: var(--bg-sunken); border-right: 1px solid var(--border-subtle); }
.search-bar { grid-area: search; padding: 18px 12px 16px; }
.search-bar label {
  display: flex; align-items: center; gap: 8px; padding: 0 12px;
  background: var(--bg-hover-inset); border-radius: 24px; color: var(--text-2); cursor: text;
}
.search-bar svg { width: 17px; }
.search-bar input { color: var(--text-1); font-size: 13px; width: 100%; min-width: 0; height: 38px; outline: none; }
.search-bar input::placeholder { color: var(--text-2); }
nav, .body { min-width: 0; overflow: auto; overscroll-behavior: contain; scrollbar-width: thin; }
nav { grid-area: nav; padding: 0 12px 20px; }
nav h3 { color: var(--text-2); font-size: 12px; font-weight: 600; margin: 0 10px 8px; }
nav section + section { margin-top: 28px; }
nav button {
  display: flex; align-items: center; gap: 10px; width: 100%; padding: 9px 11px;
  border-radius: 10px; color: color-mix(in srgb, var(--text-1) 75%, var(--text-2));
}
nav section button + button { margin-top: 4px; }
nav button svg { color: var(--text-2); }
nav [aria-current] { color: var(--text-1); background: var(--bg-active); font-weight: 500; }
nav [aria-current] svg { color: inherit; }
nav > p { text-align: center; }
.body { grid-area: body; padding: 38px var(--gutter) 54px; outline: none; }
.content { max-width: var(--content-width); margin: auto; display: grid; grid-template-columns: minmax(0, 1fr); gap: 28px; }
.settings:not(.mobile) .content > header { padding-right: 40px; }
h2 { font-size: 19px; font-weight: 600; letter-spacing: -.03em; }
header p { margin-top: 4px; }
.content h3 { font-size: 14px; font-weight: 550; margin-bottom: 11px; }
strong { display: block; font-size: 14px; font-weight: 500; }
strong + p { margin-top: 3px; }
.box { border: 1px solid var(--border); border-radius: 16px; }
input[type=radio] { position: absolute; inset: 0; margin: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.row { display: flex; gap: 14px; align-items: center; justify-content: space-between; padding: 15px 17px; }
.row + .row { border-top: 1px solid var(--border-subtle); }
.row > span { min-width: 0; overflow-wrap: anywhere; color: var(--text-2); text-align: right; }
.row > strong, .row > small { flex: none; }
.dropdown { position: relative; flex: none; }
.dropdown-trigger {
  display: inline-flex; align-items: center; justify-content: space-between; gap: 8px;
  min-width: 126px; padding: 6px 12px 6px 14px; border-radius: 999px;
  font-size: 13px; font-weight: 500; color: var(--text-1);
  background: var(--theme-switch-track); border: 1px solid var(--theme-switch-outline);
  transition: background .15s, border-color .15s;
}
.dropdown-trigger:hover,
.dropdown-trigger[aria-expanded=true] {
  background: color-mix(in srgb, var(--theme-switch-track) 92%, var(--text-1));
}
.dropdown-trigger .chevron {
  width: 15px; height: 15px; color: var(--text-2); stroke-width: 1.9;
  transition: transform .16s ease;
}
.dropdown-trigger[aria-expanded=true] .chevron { transform: rotate(180deg); }
.dropdown-menu {
  position: absolute; left: 0; right: 0; top: calc(100% + 6px); z-index: 30;
  padding: 5px; border-radius: 14px;
  background: var(--bg-raised); border: 1px solid var(--theme-switch-outline);
  box-shadow: 0 10px 28px var(--shadow-color-2), 0 2px 8px var(--shadow-color-1);
  display: flex; flex-direction: column; gap: 1px;
}
.dropdown-option {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  width: 100%; padding: 6px 10px; border-radius: 9px;
  font-size: 13px; text-align: left; color: var(--text-2); white-space: nowrap;
  transition: background .12s, color .12s;
}
.dropdown-option:hover { background: var(--theme-switch-track); color: var(--text-1); }
.dropdown-option.selected { background: var(--theme-switch-track); color: var(--text-1); font-weight: 500; }
.dropdown-option .check { width: 14px; height: 14px; color: var(--text-1); stroke-width: 2; }
.segment {
  display: flex; flex: none; padding: 3px; border-radius: 30px; background: var(--bg-hover-inset);
  box-shadow: inset 0 0 0 1px var(--border);
}
.segment label { position: relative; border-radius: inherit; padding: 5px 11px; font-size: 13px; }
.segment label:has(:checked) { background: var(--bg-raised); box-shadow: 0 1px 4px var(--shadow-color-2); }
[role=switch] { border-radius: 30px; width: 46px; height: 27px; flex: none; padding: 3px; background: var(--border-strong); }
[role=switch]::before {
  content: ''; display: block; width: 21px; height: 21px; background: var(--theme-light);
  border-radius: 50%; box-shadow: 0 1px 3px var(--shadow-color-3); transition: transform .16s ease;
}
[role=switch][aria-checked=true] { background: var(--accent-brand); }
[role=switch][aria-checked=true]::before { transform: translateX(19px); }
[role=switch]:disabled { opacity: .65; cursor: wait; }
.switch-placeholder {
  width: 46px; height: 27px; flex: none; border-radius: 30px;
  background: var(--bg-hover); opacity: .7;
}
.memory-unavailable {
  min-width: 46px; height: 27px; flex: none;
  display: inline-flex; align-items: center; justify-content: flex-end;
}
.link { display: inline-flex; align-items: center; color: var(--accent-brand); margin-top: 7px; font-size: 13px; }
.link:hover { text-decoration: underline; }
[role=alert] { margin-top: 8px; color: var(--danger-text); }
.content .personalization h3 { font-size: 15px; margin-bottom: 4px; }
.memory-options { margin: 13px 0 16px; border-block: 1px solid var(--border); }
.memory-options .row { padding-inline: 0; gap: 24px; }
.memory-options .row + .row { border-color: var(--border); }
.manage {
  flex: none; padding: 7px 14px; border-radius: 20px; font-size: 13px;
  background: var(--bg-hover); font-weight: 500;
}
.manage:hover { background: var(--bg-hover-strong); }
.keys { display: flex; gap: 6px; }
kbd { font: inherit; font-size: 13px; padding: 3px 7px; border: 1px solid var(--border); border-bottom-width: 2px; background: var(--bg-sunken); border-radius: 6px; }
.theme-switch {
  --size: 35px;
  display: grid; grid-template-columns: var(--size) 1fr var(--size); width: 100px;
  background: var(--theme-switch-track); color: var(--theme-switch-icon); border-radius: 10px;
}
.theme-switch label {
  position: relative; display: flex; justify-content: center; min-width: 0; border-radius: inherit;
}
.theme-switch svg {
  width: var(--size); height: var(--size); padding: calc((var(--size) - 22.5px) / 2);
  border-radius: inherit; stroke-width: var(--theme-switch-stroke); pointer-events: none;
}
@media (hover: hover) {
  .theme-switch label:hover svg { background: color-mix(in srgb, currentColor 7%, transparent); }
}
.theme-switch label:has(:checked) { z-index: 1; }
.theme-switch label:has(:checked) svg {
  background: var(--theme-switch-selected);
  box-shadow: inset 0 0 0 1px var(--theme-switch-outline);
}
.theme-switch label:has(:focus-visible) { outline-color: var(--text-2); }

@media (min-width: 769px) and (max-height: 770px) {
  .body { padding-block: 24px; }
  .content { gap: 21px; }
  .row { padding-block: 12px; }
}

.settings.mobile {
  z-index: 850; /* 低于抽屉遮罩 (900) 和侧栏 (950) */
  --gutter: clamp(12px, 3.4vw, 24px);
  top: var(--chat-top, 0px); bottom: auto; border: 0; border-radius: 0;
  width: 100%; height: var(--chat-height, 100dvh); margin: 0;
  padding: env(safe-area-inset-top) env(safe-area-inset-right) 0 env(safe-area-inset-left);
  background: var(--settings-canvas);
}
.settings.mobile[open] { display: flex; flex-direction: column; }
.mobile-head {
  outline: none; flex: none; display: flex; align-items: center; gap: 14px;
  padding: 14px calc(var(--gutter) + 4px) 18px;
}
.mobile-head button {
  background: var(--bg-raised); width: 40px; height: 40px; border-radius: 50%;
  display: grid; place-items: center;
}
.mobile nav section button:active { background: var(--bg-hover-strong); }
.mobile-head svg { width: 24px; height: 24px; stroke-width: 1.8; }
.mobile-head h2 { flex: 1; font-size: 16px; font-weight: 600; }
.mobile nav, .mobile .body {
  flex: 1; min-height: 0; border: 0; background: none;
  padding: 2px var(--gutter) calc(24px + env(safe-area-inset-bottom));
}
.mobile nav { display: flex; flex-direction: column; gap: 24px; }
.mobile nav > * { flex: none; border-radius: 18px; overflow: hidden; }
.mobile .info { background: var(--bg-raised); padding: 15px; color: var(--text-2); font-size: 13px; }
.mobile .intro { background: var(--bg-raised); padding: 18px 16px; }
.mobile .intro h3 { font-size: 15px; color: inherit; margin: 0 0 5px; }
.mobile .intro button {
  display: inline-flex; width: auto; margin-top: 14px; padding: 8px 14px; font-size: 13px;
  border-radius: 24px; background: var(--text-1); color: var(--bg-raised);
}
.mobile .memory-options { background: var(--bg-raised); border: 0; border-radius: 16px; }
.mobile .manage { min-height: 40px; padding-inline: 16px; }
.mobile nav section + section { margin: 0; }
.mobile nav section button {
  border-radius: 0; background: var(--bg-raised); color: inherit; font-size: 14px;
  padding: 14px 16px; min-height: 52px; gap: 12px;
}
.mobile nav section button + button { margin-top: 2px; }
.mobile nav section svg { width: 20px; height: 20px; color: inherit; }
.mobile .content { gap: 22px; }
.mobile .content header p { font-size: 13px; margin: 0 3px; }
.mobile .box { background: var(--bg-raised); border-color: transparent; }
.mobile .row { padding: 15px; gap: 12px; }
.mobile .row + .row { border-top: 2px solid var(--settings-canvas); }
.mobile .segment label { padding-block: 7px; }
.mobile .theme-switch { --size: 40px; width: 120px; }
@media (max-width: 540px) {
  .content h3 { margin-bottom: 8px; }
  .input-row { flex-direction: column; align-items: stretch; }
  .segment label { text-align: center; flex: 1; }
  .row:has(.keys) { flex-wrap: wrap; }
}
</style>
