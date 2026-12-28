import {computed, ref, watchEffect} from 'vue'

export type Theme = 'system' | 'dark' | 'light'
export const fontOptions = [
  {id: 'system', label: '系统 UI', stack: 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'},
  {id: 'inter', label: 'Inter', stack: '"Inter", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'},
  {id: 'google-sans', label: 'Google Sans', stack: '"Google Sans", "Google Sans Flex", "Product Sans", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'},
] as const
export type FontFamily = typeof fontOptions[number]['id']

export const fontSizeOptions = [12, 13, 14, 15, 16, 18, 20] as const
export type FontSize = typeof fontSizeOptions[number]

const system = window.matchMedia('(prefers-color-scheme: dark)')
const dark = ref(system.matches)
const parseTheme = (value: string | null): Theme => value === 'dark' || value === 'light' ? value : 'system'
const parseFontFamily = (value: string | null): FontFamily =>
  fontOptions.some(o => o.id === value) ? value as FontFamily : 'system'
const parseFontSize = (value: string | null): FontSize => {
  const n = Number(value)
  return fontSizeOptions.includes(n as FontSize) ? n as FontSize : 16
}

export const theme = ref<Theme>('system')
export const fontFamily = ref<FontFamily>('system')
export const fontSize = ref<FontSize>(16)
try {
  theme.value = parseTheme(localStorage.getItem('theme'))
  fontFamily.value = parseFontFamily(localStorage.getItem('fontFamily'))
  fontSize.value = parseFontSize(localStorage.getItem('fontSize'))
} catch {}

export function setTheme(value: Theme) {
  theme.value = value
  try { localStorage.setItem('theme', value) } catch {}
}

export function setFontFamily(value: FontFamily) {
  fontFamily.value = parseFontFamily(value)
  try { localStorage.setItem('fontFamily', fontFamily.value) } catch {}
}

export function setFontSize(value: FontSize) {
  fontSize.value = parseFontSize(String(value))
  try { localStorage.setItem('fontSize', String(fontSize.value)) } catch {}
}

system.addEventListener('change', event => { dark.value = event.matches })
window.addEventListener('storage', event => {
  if (event.key === 'theme' || event.key === null) theme.value = parseTheme(event.newValue)
  if (event.key === 'fontFamily' || event.key === null) fontFamily.value = parseFontFamily(event.newValue)
  if (event.key === 'fontSize' || event.key === null) fontSize.value = parseFontSize(event.newValue)
})

export const resolvedTheme = computed<'dark' | 'light'>(() =>
  theme.value === 'system' ? (dark.value ? 'dark' : 'light') : theme.value
)

watchEffect(() => {
  const mode = resolvedTheme.value
  const root = document.documentElement
  root.dataset.theme = mode
  root.style.colorScheme = mode
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', mode === 'dark' ? '#191919' : '#ffffff')
})

watchEffect(() => {
  const option = fontOptions.find(o => o.id === fontFamily.value) ?? fontOptions[0]
  const root = document.documentElement
  root.style.setProperty('--app-font-family', option.stack)
  root.style.setProperty('--app-font-size', `${fontSize.value}px`)
})
