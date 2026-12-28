<template>
  <main class="gate">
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
        <h1>{{ ta('title') }}</h1>
        <p>{{ ta('subtitle') }}</p>
      </header>

      <div class="field">
        <label class="field-label" for="register-email">{{ t('login.email') }}</label>
        <div class="control">
          <input id="register-email" v-model.trim="email" type="email" name="email" autocomplete="username"
                 required maxlength="254" placeholder="name@example.com">
        </div>
      </div>

      <div class="field">
        <label class="field-label" for="register-name">{{ ta('name') }}</label>
        <div class="control">
          <input id="register-name" v-model.trim="name" type="text" name="name" autocomplete="nickname"
                 maxlength="64" :placeholder="ta('namePlaceholder')">
        </div>
      </div>

      <div class="field">
        <label class="field-label" for="register-password">{{ t('login.password') }}</label>
        <div class="control password">
          <input id="register-password" v-model="password" :type="showPassword ? 'text' : 'password'"
                 name="new-password" autocomplete="new-password" required minlength="9" maxlength="256"
                 :placeholder="ta('passwordPlaceholder')">
          <button class="reveal" type="button"
                  :aria-label="showPassword ? t('login.hidePassword') : t('login.showPassword')"
                  :aria-pressed="showPassword" @click="showPassword = !showPassword">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"/>
              <circle cx="12" cy="12" r="2.6"/>
              <path v-if="showPassword" d="m3 3 18 18"/>
            </svg>
          </button>
        </div>
      </div>

      <div class="field">
        <label class="field-label" for="register-confirm">{{ ta('confirm') }}</label>
        <div class="control">
          <input id="register-confirm" v-model="confirm" :type="showPassword ? 'text' : 'password'"
                 name="confirm-password" autocomplete="new-password" required minlength="9" maxlength="256"
                 :placeholder="ta('confirmPlaceholder')">
        </div>
      </div>

      <div class="field">
        <label class="field-label" for="register-captcha">{{ ta('captcha') }}</label>
        <div class="control captcha-row">
          <input id="register-captcha" v-model.trim="code" type="text" name="captcha" autocomplete="off"
                 autocapitalize="characters" :spellcheck="false" required maxlength="5"
                 aria-describedby="captcha-hint" :placeholder="ta('captchaPlaceholder')">
          <button class="captcha" type="button" :aria-label="ta('refreshCaptcha')" :title="ta('refreshCaptcha')"
                  :disabled="loadingCaptcha || pending" @click="loadCaptcha">
            <img v-if="image" :src="image" :alt="ta('captcha')">
            <span v-else>{{ loadingCaptcha ? ta('loadingCaptcha') : t('common.retry') }}</span>
          </button>
        </div>
        <p id="captcha-hint" class="hint">{{ ta('captchaHint') }}</p>
      </div>

      <p v-if="error || captchaError" class="alert" role="alert"><span>{{ error || captchaError }}</span></p>

      <button class="submit" type="submit" :disabled="pending || loadingCaptcha || !captchaId">
        <span v-if="pending" class="spinner" aria-hidden="true"></span>
        {{ pending ? ta('submitting') : ta('submit') }}
      </button>

      <p class="note">
        <button class="switch-link" type="button" :disabled="pending" @click="emit('back')">{{ ta('goLogin') }}</button>
      </p>
    </form>
  </main>
</template>

<script setup lang="ts">
import {onBeforeUnmount, ref, watch} from 'vue'
import request from '../api'
import {accountError} from '../api'
import {t} from '../i18n'
import {ta} from '../i18n/accounts'
import {resolvedTheme} from '../config/theme'

const props = defineProps<{checking: boolean; initialEmail?: string}>()
const emit = defineEmits<{back: []; registered: [email: string]}>()
const email = ref(props.initialEmail ?? '')
const name = ref('')
const password = ref('')
const confirm = ref('')
const showPassword = ref(false)
const code = ref('')
const captchaId = ref('')
const image = ref('')
const loadingCaptcha = ref(false)
const pending = ref(false)
const error = ref('')
const captchaError = ref('')
let disposed = false

async function loadCaptcha() {
  if (loadingCaptcha.value || disposed) return
  loadingCaptcha.value = true
  captchaError.value = ''
  const requestedTheme = resolvedTheme.value
  const previous = captchaId.value
  captchaId.value = ''
  image.value = ''
  code.value = ''
  try {
    const {data} = await request.post<{captcha_id: string; image: string}>('/auth/captcha', {
      previous_id: previous || null,
      theme: requestedTheme,
    })
    if (!disposed) {
      captchaId.value = data.captcha_id
      image.value = data.image
    }
  } catch (e) {
    if (!disposed) {
      const message = accountError(e)
      captchaError.value = message === ta('limited') ? message : ta('loadCaptchaFailed')
    }
  } finally {
    loadingCaptcha.value = false
    if (!disposed && requestedTheme !== resolvedTheme.value) void loadCaptcha()
  }
}

async function submit() {
  if (pending.value || loadingCaptcha.value || !captchaId.value) return
  error.value = ''
  if (password.value.length < 9 || password.value.length > 256) {
    error.value = ta('passwordLength')
    return
  }
  if (password.value !== confirm.value) {
    error.value = ta('mismatch')
    return
  }
  pending.value = true
  try {
    const {data} = await request.post<{email: string}>('/auth/register', {
      email: email.value,
      display_name: name.value,
      password: password.value,
      captcha_id: captchaId.value,
      captcha_code: code.value,
    })
    if (!disposed) emit('registered', data.email)
  } catch (e) {
    if (!disposed) {
      error.value = accountError(e)
      await loadCaptcha()
    }
  } finally {
    pending.value = false
  }
}

watch(() => props.checking, checking => {
  if (!checking) void loadCaptcha()
}, {immediate: true})

watch(resolvedTheme, () => {
  if (!props.checking && !loadingCaptcha.value) void loadCaptcha()
})

onBeforeUnmount(() => { disposed = true })
</script>

<style scoped src="./auth.css"></style>
<style scoped>
.captcha-row {
  display: flex;
  gap: 10px;
}
.captcha-row input {
  flex: 1;
  min-width: 0;
}
.captcha {
  flex: none;
  display: grid;
  place-items: center;
  width: 140px;
  height: 45px;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--border-strong);
  border-radius: 12px;
  background: var(--bg-inset);
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.captcha img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.captcha:disabled {
  cursor: wait;
}
.hint {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-2);
}
@media (max-width: 380px) {
  .captcha { width: 116px; }
}
</style>
