<template>
  <ChatView v-if="user" :key="user.id" :account="user" @logout="logout"/>
  <LoginView v-else :checking="checking" :pending="pending" :error="error" @login="login"/>
</template>

<script setup lang="ts">
import {ref} from 'vue'
import {isAxiosError} from 'axios'
import ChatView from './views/ChatView.vue'
import LoginView from './views/LoginView.vue'
import request from './api'
import type {Account} from './api/auth'

const user = ref<Account | null>(null)
const error = ref('')
const checking = ref(true)
const pending = ref(false)
let generation = 0

function clear() {
  generation++
  user.value = null
  history.replaceState(null, '', '/')
}

async function restore() {
  const version = generation
  try {
    const {data} = await request.get<Account>('/auth/me')
    if (version === generation) user.value = data
  } catch (e) {
    if (!isAxiosError(e) || e.response?.status !== 401) {
      error.value = '无法连接服务，请检查网络后重试'
    }
  } finally {
    checking.value = false
  }
}

async function login(email: string, password: string) {
  if (pending.value) return
  pending.value = true
  error.value = ''
  generation++
  try {
    const {data} = await request.post<Account>('/auth/login', {email, password})
    user.value = data
    localStorage.setItem('account-change', String(Date.now()))
  } catch (e) {
    const detail = isAxiosError(e) && e.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '登录失败，请稍后重试'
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
    window.alert('退出失败，请检查网络后重试')
  }
}

request.interceptors.response.use(r => r, e => {
  if (e.response?.status === 401 && user.value) {
    clear()
    error.value = '登录已过期，请重新登录'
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
