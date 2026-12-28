<template>
  <section>
    <h3>{{ ta('addTitle') }}</h3>
    <form class="users-box form" @submit.prevent="submit" :aria-busy="saving">
      <p>{{ ta('addHint') }}</p>
      <div class="fields">
        <label>
          <span>{{ t('login.email') }}</span>
          <input v-model.trim="email" type="email" name="new-user-email" autocomplete="off" required maxlength="254"
                 placeholder="name@example.com" :disabled="saving">
        </label>
        <label>
          <span>{{ ta('name') }}</span>
          <input v-model.trim="name" type="text" name="new-user-name" autocomplete="off" maxlength="64"
                 :placeholder="ta('namePlaceholder')" :disabled="saving">
        </label>
        <label>
          <span>{{ ta('initialPassword') }}</span>
          <input v-model="password" type="password" name="new-user-password" autocomplete="new-password" required
                 minlength="9" maxlength="256" :placeholder="ta('passwordPlaceholder')" :disabled="saving">
        </label>
        <label>
          <span>{{ ta('confirm') }}</span>
          <input v-model="confirm" type="password" name="confirm-user-password" autocomplete="new-password" required
                 minlength="9" maxlength="256" :placeholder="ta('confirmPlaceholder')" :disabled="saving">
        </label>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="success" class="success" role="status">{{ success }}</p>
      <div>
        <button class="primary" type="submit" :disabled="saving">{{ saving ? ta('submitting') : ta('add') }}</button>
      </div>
    </form>
  </section>

  <section>
    <div class="list-head">
      <h3>{{ ta('list') }} <small v-if="loaded">{{ ta('total', {n: total}) }}</small></h3>
      <RefreshButton :action="() => load(page)" :disabled="loading || saving"/>
    </div>
    <p v-if="listError" class="list-error error" role="alert">{{ listError }}</p>
    <div v-if="loaded || !listError" class="users-box" :aria-busy="loading">
      <p v-if="loading && !loaded" class="state" role="status">{{ ta('loading') }}</p>
      <p v-else-if="!users.length" class="state">{{ ta('empty') }}</p>
      <ul v-else>
        <li v-for="user in users" :key="user.id">
          <div class="identity">
            <strong>{{ user.display_name }}</strong>
            <span>{{ user.email }}</span>
          </div>
          <div class="badges">
            <span v-if="!user.is_active">{{ ta('inactive') }}</span>
            <span>{{ user.role === 'admin' ? t('settings.account.admin') : t('settings.account.user') }}</span>
          </div>
        </li>
      </ul>
    </div>
    <div v-if="total > pageSize" class="pagination">
      <button class="secondary" type="button" :disabled="loading || page === 0" @click="load(page - 1)">{{ ta('previous') }}</button>
      <span>{{ page + 1 }} / {{ Math.ceil(total / pageSize) }}</span>
      <button class="secondary" type="button" :disabled="loading || (page + 1) * pageSize >= total" @click="load(page + 1)">{{ ta('next') }}</button>
    </div>
  </section>
</template>

<script setup lang="ts">
import {onMounted, ref} from 'vue'
import request from '../api'
import RefreshButton from './RefreshButton.vue'
import {accountError} from '../api'
import type {ManagedUser} from '../api'
import {t} from '../i18n'
import {ta} from '../i18n/accounts'

const email = ref('')
const name = ref('')
const password = ref('')
const confirm = ref('')
const saving = ref(false)
const error = ref('')
const success = ref('')

const users = ref<ManagedUser[]>([])
const total = ref(0)
const page = ref(0)
const pageSize = 20
const loading = ref(false)
const loaded = ref(false)
const listError = ref('')
let sequence = 0

async function load(target: number): Promise<boolean> {
  const current = ++sequence
  loading.value = true
  try {
    const {data} = await request.get<{items: ManagedUser[]; total: number}>('/admin/users', {
      params: {offset: target * pageSize, limit: pageSize},
    })
    if (current !== sequence) return false
    users.value = data.items
    total.value = data.total
    page.value = target
    loaded.value = true
    listError.value = ''
    return true
  } catch {
    if (current === sequence) listError.value = ta('loadFailed')
    return false
  } finally {
    if (current === sequence) loading.value = false
  }
}

async function submit() {
  if (saving.value) return
  error.value = ''
  success.value = ''
  if (password.value.length < 9 || password.value.length > 256) {
    error.value = ta('passwordLength')
    return
  }
  if (password.value !== confirm.value) {
    error.value = ta('mismatch')
    return
  }
  saving.value = true
  try {
    const {data} = await request.post<ManagedUser>('/admin/users', {
      email: email.value,
      display_name: name.value,
      password: password.value,
    })
    success.value = ta('added', {email: data.email})
    email.value = ''
    name.value = ''
    password.value = ''
    confirm.value = ''
    await load(0)
  } catch (e) {
    error.value = accountError(e)
  } finally {
    saving.value = false
  }
}

onMounted(() => { void load(0) })
</script>

<style scoped>
h3 { margin: 0 0 11px; font-size: 14px; font-weight: 550; }
h3 small { margin-left: 6px; font-weight: 400; }
p { margin: 0; font-size: 13px; color: var(--text-2); }
.users-box { border: 1px solid var(--border); border-radius: 16px; background: var(--bg-raised); }
.form { display: grid; gap: 16px; padding: 17px; }
.fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
label { display: grid; gap: 6px; min-width: 0; font-size: 13px; font-weight: 500; }
input {
  width: 100%; min-width: 0; height: 42px; padding: 0 12px;
  border: 1px solid var(--border-strong); border-radius: 10px;
  background: var(--bg-raised); color: var(--text-1); font: inherit; font-size: 14px; font-weight: 400;
  transition: border-color 0.2s ease;
}
input::placeholder { color: var(--text-group); }
input:focus, input:focus-visible {
  outline: none; box-shadow: none;
  border-color: color-mix(in srgb, var(--border-strong) 45%, var(--text-2));
}
button { font: inherit; font-size: 13px; cursor: pointer; border: 0; }
button:disabled { opacity: .6; cursor: not-allowed; }
button:focus-visible { outline: 2px solid var(--text-2); outline-offset: 2px; }
.primary { padding: 9px 18px; border-radius: 24px; background: var(--send-bg); color: var(--bg); font-weight: 550; }
.primary:hover:not(:disabled) { background: color-mix(in srgb, var(--send-bg) 85%, var(--bg)); }
.secondary { padding: 6px 12px; border-radius: 20px; background: var(--bg-hover); color: var(--text-1); }
.secondary:hover:not(:disabled) { background: var(--bg-hover-strong); }
.error { color: var(--danger-text); }
.success { color: var(--success-text); overflow-wrap: anywhere; }
.list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 11px; }
.list-head h3 { margin: 0; }
.list-error { margin-bottom: 11px; }
ul { list-style: none; margin: 0; padding: 0; }
li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 13px 17px; }
li + li { border-top: 1px solid var(--border-subtle); }
.identity { min-width: 0; overflow-wrap: anywhere; }
.identity strong { display: block; font-size: 14px; font-weight: 500; }
.identity span, .badges { font-size: 13px; color: var(--text-2); }
.badges { display: flex; flex: none; gap: 8px; }
.state { padding: 17px; }
.pagination { display: flex; align-items: center; justify-content: flex-end; gap: 12px; margin-top: 12px; font-size: 13px; color: var(--text-2); }
@media (max-width: 768px) {
  .fields { grid-template-columns: minmax(0, 1fr); }
  input { font-size: 16px; }
}
</style>
