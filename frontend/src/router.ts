import {createRouter, createWebHistory} from 'vue-router'
import ChatView from './views/ChatView.vue'
import RegisterView from './views/RegisterView.vue'
import SettingsView from './views/SettingsView.vue'
import {settingsSections} from './config/settings'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {path: '/register', name: 'register', component: RegisterView},
    {
      // 聊天页面作为父级保留，打开和关闭设置时保留草稿、滚动位置和消息连接。
      path: '/:pathMatch(.*)*',
      name: 'chat',
      component: ChatView,
      children: [
        {
          path: `/settings/:section(${settingsSections.join('|')})?`,
          name: 'settings', component: SettingsView, meta: {settings: true},
        },
        {
          path: '/settings/personalization/memory',
          name: 'memory-summary', component: SettingsView, meta: {settings: true},
        },
      ],
    },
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
