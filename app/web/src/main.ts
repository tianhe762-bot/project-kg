import { createApp } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'

import App from './App.vue'
import { setUnauthorizedHandler } from './api/client'
import router from './router'
import { pinia } from './stores'
import { usePrefsStore } from './stores/prefs'
import { useSessionStore } from './stores/session'

import { setupMarkdownEditor } from './utils/mdEditor'

import './theme/tokens.css'
import './theme/base.css'
import 'md-editor-v3/lib/style.css'

// md-editor-v3：使用本地 highlight.js（离线局域网不拉 CDN）
setupMarkdownEditor()

const app = createApp(App)

app.use(pinia)
app.use(router)
app.use(VueQueryPlugin)

// 1) 主题：默认跟随系统；显式选择持久化到 localStorage
usePrefsStore(pinia).init()

// 2) 任意受保护 API 401 → 清会话并跳登录（保留来源地址）
setUnauthorizedHandler(() => {
  const session = useSessionStore(pinia)
  session.clear()
  const current = router.currentRoute.value
  if (current.name === 'login') return
  const redirect = current.fullPath && current.fullPath !== '/' ? current.fullPath : undefined
  void router.replace({ name: 'login', query: redirect ? { redirect } : {} })
})

app.mount('#app')
