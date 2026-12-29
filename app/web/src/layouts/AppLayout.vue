<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { NButton, NDrawer, NDrawerContent, NDropdown } from 'naive-ui'
import type { DropdownOption } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'

import BrandMark from '@/components/BrandMark.vue'
import QuickSearchModal from '@/components/QuickSearchModal.vue'
import { usePrefsStore } from '@/stores/prefs'
import { useSessionStore } from '@/stores/session'

import { NAV_ICONS } from './icons'
import { NAV_ITEMS } from './nav'

/** 主布局：顶栏（品牌/快捷搜索/主题切换/用户菜单）+ 侧边导航（移动端抽屉）+ 内容区。 */
const route = useRoute()
const router = useRouter()
const session = useSessionStore()
const prefs = usePrefsStore()

const drawerOpen = ref(false)
const quickSearchOpen = ref(false)

function onGlobalKeydown(event: KeyboardEvent): void {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    quickSearchOpen.value = !quickSearchOpen.value
  }
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
})

/** 构建期注入的版本号（vite define __APP_VERSION__，来自 package.json）。 */
const appVersion = typeof __APP_VERSION__ === 'string' ? __APP_VERSION__ : ''

const navItems = computed(() =>
  NAV_ITEMS.map((item) => ({
    ...item,
    active: item.match ? item.match(route.path) : route.path === item.to
  }))
)

const userOptions = computed<DropdownOption[]>(() => [
  { key: 'username', label: session.username || '已登录', disabled: true },
  { key: 'divider', type: 'divider' },
  { key: 'password', label: '修改密码' },
  { key: 'logout', label: '退出登录' }
])

async function onUserSelect(key: string): Promise<void> {
  if (key === 'password') {
    await router.push({ name: 'login', query: { change: '1' } })
    return
  }
  if (key === 'logout') {
    await session.logout()
    await router.push({ name: 'login' })
  }
}

function closeDrawer(): void {
  drawerOpen.value = false
}
</script>

<template>
  <div class="app-layout">
    <header class="topbar">
      <button
        type="button"
        class="menu-btn only-mobile"
        aria-label="打开导航"
        @click="drawerOpen = true"
      >
        <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentcolor" stroke-width="1.6">
          <path d="M3 5h14M3 10h14M3 15h14" stroke-linecap="round" />
        </svg>
      </button>
      <RouterLink to="/" class="brand">
        <BrandMark :size="30" />
        <span class="brand-text">
          <span class="brand-title">知识图谱</span>
          <span class="brand-sub">私有知识库</span>
        </span>
      </RouterLink>
      <div class="topbar-actions">
        <button
          type="button"
          class="quick-search-btn"
          title="快捷搜索与跳转（Ctrl/Cmd + K）"
          aria-label="快捷搜索与跳转"
          @click="quickSearchOpen = true"
        >
          <svg viewBox="0 0 18 18" width="14" height="14" fill="none" stroke="currentcolor" stroke-width="1.5">
            <path :d="NAV_ICONS.search" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <span class="only-desktop">快捷搜索</span>
          <kbd class="kbd only-desktop">Ctrl K</kbd>
        </button>
        <NButton
          quaternary
          circle
          :title="prefs.isDark ? '切换到浅色' : '切换到暗色'"
          :aria-label="prefs.isDark ? '切换到浅色' : '切换到暗色'"
          @click="prefs.toggleTheme()"
        >
          <svg v-if="prefs.isDark" viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentcolor" stroke-width="1.4">
            <circle cx="10" cy="10" r="3.4" />
            <path d="M10 1.5v2M10 16.5v2M1.5 10h2M16.5 10h2M3.9 3.9l1.4 1.4M14.7 14.7l1.4 1.4M16.1 3.9l-1.4 1.4M5.3 14.7l-1.4 1.4" stroke-linecap="round" />
          </svg>
          <svg v-else viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentcolor" stroke-width="1.4">
            <path d="M16.5 12.2A7 7 0 0 1 7.8 3.5a7 7 0 1 0 8.7 8.7z" stroke-linejoin="round" />
          </svg>
        </NButton>
        <NDropdown v-if="!session.desktopMode" trigger="click" :options="userOptions" @select="onUserSelect">
          <button type="button" class="user-btn" :title="session.username || '用户'">
            <span class="user-avatar">{{ (session.username || 'K').slice(0, 1).toUpperCase() }}</span>
            <span class="user-name only-desktop">{{ session.username || '已登录' }}</span>
          </button>
        </NDropdown>
      </div>
    </header>

    <div class="layout-body">
      <aside class="sidebar only-desktop">
        <nav class="nav" aria-label="主导航">
          <RouterLink
            v-for="item in navItems"
            :key="item.key"
            :to="item.to"
            class="nav-item"
            :class="{ 'is-active': item.active }"
          >
            <span class="nav-icon" :class="{ 'nav-icon--type': item.icon === 'entity' }">
              <i
                v-if="item.icon === 'entity' && item.entityType"
                class="type-dot"
                :data-type="item.entityType"
                aria-hidden="true"
              />
              <svg v-else viewBox="0 0 18 18" width="16" height="16" fill="none" stroke="currentcolor" stroke-width="1.3">
                <path :d="NAV_ICONS[item.icon]" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </span>
            <span class="nav-label">{{ item.label }}</span>
          </RouterLink>
        </nav>
        <div class="sidebar-foot">
          <span class="foot-note">schema v4.0{{ appVersion ? ' · v' + appVersion : '' }}</span>
        </div>
      </aside>

      <main class="content">
        <slot />
      </main>
    </div>

    <NDrawer v-model:show="drawerOpen" placement="left" :width="264">
      <NDrawerContent title="导航" closable>
        <nav class="nav nav--drawer" aria-label="主导航">
          <RouterLink
            v-for="item in navItems"
            :key="item.key"
            :to="item.to"
            class="nav-item"
            :class="{ 'is-active': item.active }"
            @click="closeDrawer"
          >
            <span class="nav-icon" :class="{ 'nav-icon--type': item.icon === 'entity' }">
              <i
                v-if="item.icon === 'entity' && item.entityType"
                class="type-dot"
                :data-type="item.entityType"
                aria-hidden="true"
              />
              <svg v-else viewBox="0 0 18 18" width="16" height="16" fill="none" stroke="currentcolor" stroke-width="1.3">
                <path :d="NAV_ICONS[item.icon]" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </span>
            <span class="nav-label">{{ item.label }}</span>
          </RouterLink>
        </nav>
      </NDrawerContent>
    </NDrawer>

    <QuickSearchModal v-model:show="quickSearchOpen" />
  </div>
</template>

<style scoped>
.app-layout {
  display: flex;
  flex-direction: column;
  min-height: 100dvh;
  background: var(--bg);
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 40;
  display: flex;
  align-items: center;
  gap: 12px;
  height: var(--topbar-h);
  padding: 0 16px;
  border-bottom: 1px solid var(--border);
  background: var(--surface);
  box-shadow: var(--shadow-paper);
}

.menu-btn {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
}

.brand {
  display: flex;
  align-items: center;
  gap: 9px;
  color: var(--text);
  text-decoration: none;
}

.brand:hover {
  text-decoration: none;
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
}

.brand-title {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.06em;
}

.brand-sub {
  color: var(--text-3);
  font-size: 10px;
  letter-spacing: 0.08em;
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.quick-search-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--r-pill);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 12px;
  cursor: pointer;
  transition: border-color var(--dur) var(--ease-out), color var(--dur) var(--ease-out);
}

.quick-search-btn:hover {
  border-color: var(--border-strong);
  color: var(--text);
}

.kbd {
  padding: 1px 5px;
  border: 1px solid var(--border);
  border-radius: var(--r-xs);
  background: var(--surface);
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.3;
}

.user-btn {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 34px;
  padding: 0 8px 0 4px;
  border: 1px solid transparent;
  border-radius: var(--r-pill);
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
}

.user-btn:hover {
  border-color: var(--border);
  background: var(--surface-2);
}

.user-avatar {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--accent-deep);
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 700;
}

.user-name {
  font-size: 12.5px;
}

.layout-body {
  display: flex;
  flex: 1;
  min-height: 0;
}

.sidebar {
  position: sticky;
  top: var(--topbar-h);
  display: flex;
  flex: 0 0 var(--rail-w);
  flex-direction: column;
  width: var(--rail-w);
  height: calc(100dvh - var(--topbar-h));
  padding: 14px 12px;
  border-right: 1px solid var(--border);
  background: var(--surface-2);
  overflow-y: auto;
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 9px;
  height: 34px;
  padding: 0 10px;
  border: 1px solid transparent;
  border-radius: var(--r-sm);
  color: var(--text-2);
  font-size: 13px;
  text-decoration: none;
  transition: background var(--dur) var(--ease-out), color var(--dur) var(--ease-out);
}

.nav-item:hover {
  background: var(--graph-hover-bg-soft);
  color: var(--text);
  text-decoration: none;
}

.nav-item.is-active {
  border-color: var(--border);
  background: var(--surface);
  color: var(--text);
  box-shadow: var(--shadow-hard-sm);
}

.nav-icon {
  display: grid;
  flex: 0 0 18px;
  place-items: center;
  color: var(--text-3);
}

.nav-item.is-active .nav-icon {
  color: var(--accent-deep);
}

.type-dot {
  display: block;
  width: 9px;
  height: 9px;
  border: 1px solid color-mix(in srgb, var(--text) 25%, transparent);
  border-radius: 50%;
}

.type-dot[data-type='Core'] {
  background: var(--type-core);
}

.type-dot[data-type='Server'] {
  background: var(--type-server);
}

.type-dot[data-type='Service'] {
  background: var(--type-service);
}

.type-dot[data-type='Project'] {
  background: var(--type-project);
}

.type-dot[data-type='Issue'] {
  background: var(--type-issue);
}

.nav-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sidebar-foot {
  margin-top: auto;
  padding: 14px 10px 4px;
  border-top: 1px dashed var(--border);
}

.foot-note {
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10px;
}

.content {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.nav--drawer .nav-item {
  height: 40px;
}

@media (max-width: 767.98px) {
  .only-desktop {
    display: none !important;
  }
}

@media (min-width: 768px) {
  .only-mobile {
    display: none !important;
  }
}
</style>
