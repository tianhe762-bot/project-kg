import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'

import { useSessionStore } from '@/stores/session'
import { pinia } from '@/stores/index'

/**
 * 路由（docs/11 §4.2）：
 *  - HTML5 History，base '/'；URL 直接使用节点 id（也支持旧 key/别名，页面负责 replace 到规范 id）
 *  - 所有业务页需登录；/login 为唯一匿名页
 *  - 页面组件全部懒加载，按功能域分包
 */
const routes: RouteRecordRaw[] = [
  {
    path: '/',
    name: 'dashboard',
    component: () => import('@/pages/DashboardPage.vue'),
    meta: { auth: true, title: '仪表盘', keepAlive: true }
  },
  // 2026-12-10：Solution 并入 Issue（导航层统一为「故障处理」），旧入口一律重定向到 Issue。
  {
    path: '/e/Solution',
    name: 'solution-legacy',
    redirect: (to) => ({ name: 'entity-list', params: { type: 'Issue' }, query: to.query })
  },
  {
    path: '/e/Solution/:ref(.*)',
    name: 'solution-detail-legacy',
    redirect: (to) => ({ name: 'entity-list', params: { type: 'Issue' }, query: to.query })
  },
  {
    path: '/e/:type',
    name: 'entity-list',
    component: () => import('@/pages/EntityListPage.vue'),
    meta: { auth: true, title: '实体列表', keepAlive: true }
  },
  {
    path: '/e/:type/:ref(.*)',
    name: 'entity-detail',
    component: () => import('@/pages/EntityDetailPage.vue'),
    meta: { auth: true, title: '档案' }
  },
  {
    path: '/graph',
    name: 'graph',
    component: () => import('@/pages/GraphPage.vue'),
    meta: { auth: true, title: '全局图谱', keepAlive: true }
  },
  {
    path: '/docs',
    name: 'docs',
    component: () => import('@/pages/DocsPage.vue'),
    meta: { auth: true, title: '文档中心', keepAlive: true }
  },
  {
    path: '/docs/:ref(.*)',
    name: 'doc-detail',
    component: () => import('@/pages/DocDetailPage.vue'),
    meta: { auth: true, title: '文档阅读' }
  },
  {
    path: '/search',
    name: 'search',
    component: () => import('@/pages/SearchPage.vue'),
    meta: { auth: true, title: '全库搜索', keepAlive: true }
  },
  {
    path: '/trash',
    name: 'trash',
    component: () => import('@/pages/TrashPage.vue'),
    meta: { auth: true, title: '回收站', keepAlive: true }
  },
  {
    path: '/admin',
    name: 'admin',
    component: () => import('@/pages/AdminPage.vue'),
    meta: { auth: true, title: '管理' }
  },
  {
    path: '/login',
    name: 'login',
    component: () => import('@/pages/LoginPage.vue'),
    meta: { guest: true, title: '登录' }
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    redirect: '/'
  }
]

export const router = createRouter({
  history: createWebHistory('/'),
  routes,
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash, behavior: 'smooth' }
    // KeepAlive 缓存页由各自 useScrollMemory 接管滚动恢复，不强行拉回顶部
    if (to.meta.keepAlive === true) return undefined
    if (to.path !== from.path) return { top: 0 }
    return undefined
  }
})

/** 全局守卫：调 /api/auth/me；未登录跳 /login?redirect=当前地址。 */
router.beforeEach(async (to) => {
  const session = useSessionStore(pinia)
  if (session.booting) await session.bootstrap()

  if (to.meta.guest === true) {
    // 桌面免密模式不展示登录/改密页，直接回首页
    if (session.desktopMode) return '/'
    // 已登录访问 /login?change=1：放行到改密表单（AppLayout 用户菜单入口），不弹回首页
    if (to.name === 'login' && to.query.change === '1') return true
    if (session.authenticated) {
      const redirect = typeof to.query.redirect === 'string' ? to.query.redirect : '/'
      return redirect.startsWith('/') ? redirect : '/'
    }
    return true
  }

  if (to.meta.auth === true && !session.authenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  return true
})

router.afterEach((to) => {
  const title = typeof to.meta.title === 'string' ? to.meta.title : ''
  document.title = title ? title + ' · 知识图谱' : '知识图谱'
})

export default router
