<template>
  <RouterView v-if="user && route.name !== 'register'" :key="user.id" :account="user" @logout="logout"/>
  <RegisterView v-else-if="!user && route.name === 'register'" :checking="checking" :initial-email="loginEmail" @back="backToLogin" @registered="registered"/>
  <LoginView v-else-if="!user" :checking="checking" :pending="pending" :error="error" :initial-email="loginEmail" :success="success"
             @login="login" @register="openRegister"/>
</template>

<script setup lang="ts">
import {ref, watch} from 'vue'
import {useRoute} from 'vue-router'
import {isAxiosError} from 'axios'
import router from './router'
import LoginView from './views/LoginView.vue'
import RegisterView from './views/RegisterView.vue'
import request from './api'
import type {Account} from './api'
import {t} from './i18n'
import {ta} from './i18n/accounts'

const route = useRoute()
const user = ref<Account | null>(null)
const error = ref('')
const checking = ref(true)
const pending = ref(false)
const loginEmail = ref('')
const success = ref('')
let generation = 0

function clear() {
  generation++
  user.value = null
  success.value = ''
  void router.replace('/')
}

function returnLocation(): string {
  const next = route.query.next
  if (typeof next !== 'string' || !next.startsWith('/') || next.startsWith('//') || next.includes('\\')) return '/'
  const resolved = router.resolve(next)
  return resolved.name === 'register' ? '/' : resolved.fullPath
}

function openRegister(email: string) {
  loginEmail.value = email
  error.value = ''
  success.value = ''
  const next = route.fullPath
  void router.push({name: 'register', query: next !== '/' ? {next} : {}})
}

function backToLogin() {
  void router.replace(returnLocation())
}

function registered(email: string) {
  loginEmail.value = email
  error.value = ''
  success.value = ta('success')
  void router.replace(returnLocation())
}

watch([user, () => route.name], ([account, name]) => {
  if (account && name === 'register') void router.replace('/')
}, {immediate: true})

async function restore() {
  const version = generation
  try {
    const {data} = await request.get<Account>('/auth/me')
    if (version === generation) user.value = data
  } catch (e) {
    if (!isAxiosError(e) || e.response?.status !== 401) {
      error.value = t('app.connectError')
    }
  } finally {
    checking.value = false
  }
}

async function login(email: string, password: string) {
  if (pending.value) return
  pending.value = true
  error.value = ''
  success.value = ''
  generation++
  try {
    const {data} = await request.post<Account>('/auth/login', {email, password})
    user.value = data
    localStorage.setItem('account-change', String(Date.now()))
  } catch (e) {
    const detail = isAxiosError(e) && e.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : t('app.loginFailed')
  } finally {
    pending.value = false
  }
}

async function logout() {
  try {
    await request.post('/auth/logout')
    clear()
    localStorage.setItem('account-change', String(Date.now()))
  } catch {
    window.alert(t('app.logoutFailed'))
  }
}

request.interceptors.response.use(r => r, e => {
  if (e.response?.status === 401 && user.value) {
    clear()
    error.value = t('app.sessionExpired')
  }
  return Promise.reject(e)
})
window.addEventListener('storage', e => {
  if (e.key === 'account-change') {
    clear()
    void restore()
  }
})
void restore()
</script>
