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
        <h1>登录账号</h1>
        <p>使用管理员创建的账号继续</p>
      </header>

      <div class="field">
        <label class="field-label" for="login-email">邮箱</label>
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
        <label class="field-label" for="login-password">密码</label>
        <div class="control password">
          <input
            id="login-password"
            v-model="password"
            :type="showPassword ? 'text' : 'password'"
            name="password"
            autocomplete="current-password"
            required
            maxlength="256"
            placeholder="输入密码"
          >
          <button
            class="reveal"
            type="button"
            :aria-label="showPassword ? '隐藏密码' : '显示密码'"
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
        {{ pending ? '正在登录…' : '登录' }}
      </button>

      <p class="note">账号由管理员创建 · 登录状态保留 7 天</p>
    </form>
  </main>
</template>

<script setup lang="ts">
import {ref} from 'vue'

const props = defineProps<{checking: boolean; pending: boolean; error: string}>()
const emit = defineEmits<{login: [email: string, password: string]}>()
const email = ref('')
const password = ref('')
const showPassword = ref(false)

function submit() {
  if (!props.pending) emit('login', email.value, password.value)
}
</script>

<style scoped>
.gate {
  min-height: 100dvh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background:
    radial-gradient(520px 300px at 50% 0%, var(--accent-wash-faint), transparent 72%),
    var(--bg-sunken);
}

.card {
  width: min(100%, 400px);
  padding: 32px 30px 24px;
  border: 1px solid var(--border);
  border-radius: 20px;
  background: var(--bg-raised);
  box-shadow: 0 12px 36px var(--shadow-color-1);
}

.head {
  margin-bottom: 24px;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 20px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-1);
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 9px;
  background: var(--accent-wash);
  color: var(--accent-brand);
}

.brand-mark svg {
  width: 16px;
  height: 16px;
}

h1 {
  margin: 0 0 6px;
  font-size: 24px;
  font-weight: 650;
  line-height: 1.3;
  letter-spacing: -0.02em;
}

.head p {
  margin: 0;
  font-size: 13.5px;
  color: var(--text-2);
}

.field {
  margin-bottom: 16px;
}

.field-label {
  display: block;
  margin-bottom: 6px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-1);
}

.control {
  position: relative;
}

.control input {
  width: 100%;
  height: 45px;
  padding: 0 13px;
  border: 1px solid var(--border-strong);
  border-radius: 11px;
  background: var(--bg-raised);
  color: var(--text-1);
  font: inherit;
  font-size: 15px;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.control input::placeholder {
  color: var(--text-disabled);
}

.control input:focus {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-ring);
}

.control input::-ms-reveal,
.control input::-ms-clear {
  display: none;
}

.password input {
  padding-right: 44px;
}

.reveal {
  position: absolute;
  top: 50%;
  right: 5px;
  transform: translateY(-50%);
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
}

.reveal svg {
  width: 17px;
  height: 17px;
}

@media (hover: hover) {
  .reveal:hover {
    color: var(--text-1);
    background: var(--bg-hover);
  }
}

.reveal:active {
  background: var(--bg-active);
}

.reveal:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}

.alert {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0 0 14px;
  padding: 9px 11px;
  border: 1px solid var(--danger-wash);
  border-radius: 10px;
  background: var(--danger-wash-weak);
  color: var(--danger-text);
  font-size: 13px;
  line-height: 1.5;
  word-break: break-word;
}

.alert svg {
  flex: none;
  width: 15px;
  height: 15px;
  margin-top: 1px;
}

.submit {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 45px;
  margin-top: 4px;
  border: none;
  border-radius: 11px;
  background: var(--accent-brand);
  color: var(--on-accent);
  font: inherit;
  font-size: 15px;
  font-weight: 550;
  cursor: pointer;
  transition: background 0.15s ease, transform 0.12s ease;
}

@media (hover: hover) {
  .submit:hover:not(:disabled) {
    background: var(--accent);
  }
}

.submit:active:not(:disabled) {
  transform: scale(0.985);
}

.submit:focus-visible {
  outline: 3px solid var(--accent-ring);
  outline-offset: 2px;
}

.submit:disabled {
  opacity: 0.7;
  cursor: not-allowed;
}

.spinner {
  flex: none;
  width: 16px;
  height: 16px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

@media (prefers-reduced-motion: reduce) {
  .spinner { animation-duration: 1.6s; }
}

.note {
  margin: 18px 0 0;
  text-align: center;
  font-size: 12px;
  color: var(--text-2);
}

@media (max-width: 768px) {
  .gate {
    padding: calc(16px + env(safe-area-inset-top)) 16px calc(16px + env(safe-area-inset-bottom));
  }

  .card {
    width: 100%;
    padding: 26px 22px 22px;
  }

  .head {
    margin-bottom: 20px;
  }

  .brand {
    margin-bottom: 16px;
  }

  h1 {
    font-size: 22px;
  }

  .control input {
    font-size: 16px;
  }
}
</style>
