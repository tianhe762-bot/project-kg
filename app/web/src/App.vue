<script setup lang="ts">
import { computed, nextTick, shallowRef, watch } from 'vue'
import { NConfigProvider, NDialogProvider, NMessageProvider, darkTheme } from 'naive-ui'
import { useRoute } from 'vue-router'

import AppLayout from '@/layouts/AppLayout.vue'
import { usePrefsStore } from '@/stores/prefs'
import { useSessionStore } from '@/stores/session'
import { buildThemeOverrides } from '@/theme/naive'
import { resetToastTheme } from '@/utils/toast'

/** 根组件：Naive 主题（随 tokens 变量重建）+ 布局切换（登录页无侧边栏）。 */
const route = useRoute()
const prefs = usePrefsStore()
const session = useSessionStore()

/** 仅缓存核心探索/列表页；详情页、管理页、登录页不缓存以保证每次打开皆为最新数据。 */
const KEEP_ALIVE_PAGES = [
  'DashboardPage',
  'EntityListPage',
  'GraphPage',
  'SearchPage',
  'DocsPage',
  'TrashPage'
]

const isGuest = computed(() => route.meta.guest === true)
const naiveTheme = computed(() => (prefs.isDark ? darkTheme : null))
const overrides = shallowRef(buildThemeOverrides())

watch(
  () => prefs.resolvedTheme,
  async () => {
    // data-theme 先落到 <html>，再读取 CSS 变量生成 Naive overrides
    await nextTick()
    overrides.value = buildThemeOverrides()
    resetToastTheme()
  },
  { immediate: true }
)
</script>

<template>
  <NConfigProvider :theme="naiveTheme" :theme-overrides="overrides">
    <NMessageProvider>
      <NDialogProvider>
        <div v-if="session.booting" class="boot-splash" role="status" aria-live="polite">
          <p class="boot-title">知识图谱</p>
          <p class="boot-sub">正在确认登录状态…</p>
        </div>
        <RouterView v-else-if="isGuest" />
        <AppLayout v-else>
          <RouterView v-slot="{ Component }">
            <KeepAlive :include="KEEP_ALIVE_PAGES" :max="8">
              <component :is="Component" />
            </KeepAlive>
          </RouterView>
        </AppLayout>
      </NDialogProvider>
    </NMessageProvider>
  </NConfigProvider>
</template>

<style scoped>
.boot-splash {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 100dvh;
  background: var(--bg);
  color: var(--text);
}

.boot-title {
  font-family: var(--font-serif);
  font-size: 20px;
  letter-spacing: 0.08em;
}

.boot-sub {
  color: var(--text-3);
  font-size: 12.5px;
  letter-spacing: 0.04em;
}
</style>
