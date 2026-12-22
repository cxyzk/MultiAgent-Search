import {createRouter, createWebHistory} from 'vue-router'
import ChatView from './views/ChatView.vue'
import {settingsSections} from './settings'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: `/settings/:section(${settingsSections.join('|')})?`,
      name: 'settings', component: ChatView, meta: {settings: true},
    },
    {
      path: '/settings/personalization/memory',
      name: 'memory-summary', component: ChatView, meta: {settings: true},
    },
    {path: '/:pathMatch(.*)*', name: 'chat', component: ChatView},
  ],
})

// 兼容原先收藏的 /settings/personalization?section=... 链接。
router.beforeEach(to => {
  const section = to.query.section
  if (to.path !== '/settings/personalization' || typeof section !== 'string') return
  const aliases: Record<string, string> = {memory: 'personalization', keys: 'shortcuts'}
  const target = aliases[section] ?? section
  if (settingsSections.some(id => id === target)) {
    return {name: 'settings', params: {section: target}, replace: true}
  }
})

export default router
