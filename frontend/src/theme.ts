import {ref, watchEffect} from 'vue'

export type Theme = 'system' | 'dark' | 'light'
const system = window.matchMedia('(prefers-color-scheme: dark)')
const dark = ref(system.matches)
const parse = (value: string | null): Theme => value === 'dark' || value === 'light' ? value : 'system'
export const theme = ref<Theme>('system')
try { theme.value = parse(localStorage.getItem('theme')) } catch {}

export function setTheme(value: Theme) {
  theme.value = value
  try { localStorage.setItem('theme', value) } catch {}
}

system.addEventListener('change', event => { dark.value = event.matches })
window.addEventListener('storage', event => {
  if (event.key === 'theme' || event.key === null) theme.value = parse(event.newValue)
})

watchEffect(() => {
  const mode = theme.value === 'system' ? (dark.value ? 'dark' : 'light') : theme.value
  const root = document.documentElement
  root.dataset.theme = mode
  root.style.colorScheme = mode
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', mode === 'dark' ? '#191919' : '#ffffff')
})
