<template>
  <main class="gate">
    <!-- 恢复登录态期间不渲染任何提示，避免刷新时闪一下"正在恢复"文案 -->
    <form v-if="!checking" class="card" @submit.prevent="submit" :aria-busy="pending">
      <header class="head">
        <div class="brand">
          <span class="brand-mark">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <circle cx="12" cy="5" r="2.2"/>
              <circle cx="5" cy="17" r="2.2"/>
              <circle cx="19" cy="17" r="2.2"/>
              <path d="M10.7 6.9 6.4 15M13.3 6.9l4.3 8.1M7.3 17h9.4"/>
            </svg>
          </span>
          <span>MultiAgent-Search</span>
        </div>
        <h1>{{ t('login.title') }}</h1>
        <p>{{ t('login.subtitle') }}</p>
      </header>

      <div class="field">
        <label class="field-label" for="login-email">{{ t('login.email') }}</label>
        <div class="control">
          <input
            id="login-email"
            v-model.trim="email"
            type="email"
            name="email"
            autocomplete="username"
            required
            maxlength="254"
            placeholder="name@example.com"
          >
        </div>
      </div>

      <div class="field">
        <label class="field-label" for="login-password">{{ t('login.password') }}</label>
        <div class="control password">
          <input
            id="login-password"
            v-model="password"
            :type="showPassword ? 'text' : 'password'"
            name="password"
            autocomplete="current-password"
            required
            maxlength="256"
            :placeholder="t('login.passwordPlaceholder')"
          >
          <button
            class="reveal"
            type="button"
            :aria-label="showPassword ? t('login.hidePassword') : t('login.showPassword')"
            :aria-pressed="showPassword"
            @click="showPassword = !showPassword"
          >
            <svg v-if="!showPassword" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"/>
              <circle cx="12" cy="12" r="2.6"/>
            </svg>
            <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="m3 3 18 18"/>
              <path d="M10.6 6.1A9.9 9.9 0 0 1 12 6c6 0 9.5 6 9.5 6a17 17 0 0 1-3 3.6M6.2 7.5A17.6 17.6 0 0 0 2.5 12s3.5 6 9.5 6a9.6 9.6 0 0 0 4.1-.9"/>
              <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>
            </svg>
          </button>
        </div>
      </div>

      <p v-if="success" class="success" role="status">{{ success }}</p>

      <p v-if="error" class="alert" role="alert">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">
          <circle cx="12" cy="12" r="9"/>
          <path d="M12 7.5v5.5"/>
          <circle cx="12" cy="16.5" r="0.8" fill="currentColor" stroke="none"/>
        </svg>
        <span>{{ error }}</span>
      </p>

      <button class="submit" type="submit" :disabled="pending">
        <span v-if="pending" class="spinner" aria-hidden="true"></span>
        {{ pending ? t('login.submitting') : t('login.submit') }}
      </button>

      <p class="note">
        <button class="switch-link" type="button" :disabled="pending" @click="emit('register', email)">{{ ta('goRegister') }}</button>
      </p>
      <p class="note">{{ t('login.note') }}</p>
    </form>
  </main>
</template>

<script setup lang="ts">
import {ref} from 'vue'
import {t} from '../i18n'
import {ta} from '../i18n/accounts'

const props = defineProps<{checking: boolean; pending: boolean; error: string; initialEmail?: string; success?: string}>()
const emit = defineEmits<{login: [email: string, password: string]; register: [email: string]}>()
const email = ref(props.initialEmail ?? '')
const password = ref('')
const showPassword = ref(false)

function submit() {
  if (!props.pending) emit('login', email.value, password.value)
}
</script>

<style scoped src="./auth.css"></style>
