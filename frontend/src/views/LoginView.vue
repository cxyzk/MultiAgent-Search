<template>
  <main class="gate">
    <section v-if="checking">正在恢复登录状态…</section>
    <form v-else @submit.prevent="submit">
      <strong>MultiAgent-Search</strong>
      <h1>登录账号</h1>
      <label>邮箱<input v-model.trim="email" type="email" autocomplete="username" required maxlength="254"></label>
      <label>密码<input v-model="password" type="password" autocomplete="current-password" required maxlength="256"></label>
      <p v-if="error" role="alert">{{ error }}</p>
      <button :disabled="pending">{{ pending ? '正在登录…' : '登录' }}</button>
      <small>账号由管理员创建，登录状态保留 7 天。</small>
    </form>
  </main>
</template>

<script setup lang="ts">
import {ref} from 'vue'

const props = defineProps<{checking: boolean; pending: boolean; error: string}>()
const emit = defineEmits<{login: [email: string, password: string]}>()
const email = ref('')
const password = ref('')

function submit() {
  if (!props.pending) emit('login', email.value, password.value)
}
</script>

<style scoped>
.gate {
  min-height: 100dvh;
  display: grid;
  place-items: center;
  background: var(--bg-sunken);
  padding: 18px;
}
form {
  width: min(100%, 396px);
  padding: 32px;
  border: 1px solid var(--border);
  border-radius: 22px;
  box-shadow: 0 10px 40px var(--shadow-color-1);
  background: var(--bg-raised);
}
strong { color: var(--accent-brand); font-size: 14px }
h1 { margin: 12px 0 24px; font-size: 26px }
label, small { display: block; font-size: 14px; margin-top: 16px }
input, button {
  display: block;
  width: 100%;
  border-radius: 12px;
  border: 1px solid var(--border-strong);
  padding: 12px;
  font-size: 16px;
  margin-top: 6px;
  background: var(--bg);
  color: var(--text-1);
}
input:focus { outline: 3px solid var(--accent-ring); border-color: var(--accent) }
button { margin-top: 24px; color: var(--on-accent); background: var(--accent-brand); border: none; cursor: pointer }
small { color: var(--text-2); text-align: center; font-size: 12px }
p { color: var(--danger-text); font-size: 14px }
@media(max-width: 768px) {
  .gate { align-items: end; padding: 0; background: var(--accent-wash-faint) }
  form { width: 100%; border-radius: 24px 24px 0 0; padding-bottom: calc(36px + env(safe-area-inset-bottom)) }
}
</style>
