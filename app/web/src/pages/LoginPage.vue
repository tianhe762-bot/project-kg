<script setup lang="ts">
import { computed, ref } from 'vue'
import { NAlert, NButton, NInput } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'

import BrandMark from '@/components/BrandMark.vue'
import { useSessionStore } from '@/stores/session'
import { toast } from '@/utils/toast'

/** 登录 / 改密（docs/11 §4.2）：/login 登录；/login?change=1 改密（已登录时由路由守卫放行）。 */
const route = useRoute()
const router = useRouter()
const session = useSessionStore()

const changeMode = computed(() => route.query.change === '1')
const showChangeForm = computed(() => changeMode.value && session.authenticated)

const username = ref('')
const password = ref('')
const loading = ref(false)
const loginError = ref('')

const oldPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const saving = ref(false)
const changeError = ref('')
const changeDone = ref(false)

function redirectAfterLogin(): void {
  const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
  void router.replace(redirect.startsWith('/') ? redirect : '/')
}

async function submitLogin(): Promise<void> {
  if (!username.value.trim() || !password.value) {
    loginError.value = '请输入账号与密码。'
    return
  }
  loading.value = true
  loginError.value = ''
  const result = await session.login(username.value, password.value)
  loading.value = false
  if (!result.ok) {
    loginError.value = result.message || '登录失败'
    return
  }
  password.value = ''
  if (changeMode.value) return
  redirectAfterLogin()
}

async function submitChange(): Promise<void> {
  changeError.value = ''
  changeDone.value = false
  if (!oldPassword.value || !newPassword.value) {
    changeError.value = '请填写当前密码与新密码。'
    return
  }
  if (newPassword.value.length < 6) {
    changeError.value = '新密码至少 6 位。'
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    changeError.value = '两次输入的新密码不一致。'
    return
  }
  saving.value = true
  const result = await session.changePassword(oldPassword.value, newPassword.value)
  saving.value = false
  if (!result.ok) {
    changeError.value = result.message || '修改密码失败'
    return
  }
  changeDone.value = true
  oldPassword.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
  toast.success('密码已修改，请使用新密码重新登录')
  await session.logout()
  await router.replace({ name: 'login', query: {} })
}

function backToWorkbench(): void {
  void router.replace('/')
}
</script>

<template>
  <div class="login-page">
    <section class="brand-pane">
      <div class="brand-inner">
        <BrandMark :size="56" />
        <h1 class="brand-title">知识图谱</h1>
        <p class="brand-sub">五级天体单根树 · 局域网私有部署</p>
        <ul class="brand-points">
          <li>档案为主，图谱为辅</li>
          <li>服务器 / 服务 / 项目 / 故障处理</li>
          <li>局域网私有部署 · 写操作全量审计</li>
        </ul>
      </div>
    </section>

    <section class="form-pane">
      <div class="form-card card">
        <template v-if="showChangeForm">
          <h2 class="form-title">修改密码</h2>
          <p class="form-sub">当前登录：{{ session.username || '已登录' }}</p>

          <NAlert v-if="changeError" type="error" :bordered="false" class="form-alert">{{ changeError }}</NAlert>

          <form class="form" @submit.prevent="submitChange">
            <label class="field-label" for="old-password">当前密码</label>
            <NInput
              id="old-password"
              v-model:value="oldPassword"
              type="password"
              show-password-on="click"
              placeholder="当前密码"
              autocomplete="current-password"
            />

            <label class="field-label" for="new-password">新密码</label>
            <NInput
              id="new-password"
              v-model:value="newPassword"
              type="password"
              show-password-on="click"
              placeholder="至少 6 位"
              autocomplete="new-password"
            />

            <label class="field-label" for="confirm-password">确认新密码</label>
            <NInput
              id="confirm-password"
              v-model:value="confirmPassword"
              type="password"
              show-password-on="click"
              placeholder="再次输入新密码"
              autocomplete="new-password"
            />

            <NButton type="primary" attr-type="submit" :loading="saving" block>确认修改</NButton>
          </form>

          <div class="form-links">
            <button type="button" class="link-btn" @click="backToWorkbench">返回工作台</button>
          </div>
        </template>

        <template v-else>
          <h2 class="form-title">{{ changeMode ? '登录后修改密码' : '登录' }}</h2>
          <p class="form-sub">
            {{ changeMode ? '请先登录，再设置新密码。' : '使用管理员账号进入工作台。' }}
          </p>

          <NAlert v-if="loginError" type="error" :bordered="false" class="form-alert">{{ loginError }}</NAlert>

          <form class="form" @submit.prevent="submitLogin">
            <label class="field-label" for="username">账号</label>
            <NInput
              id="username"
              v-model:value="username"
              placeholder="账号"
              autocomplete="username"
            />

            <label class="field-label" for="password">密码</label>
            <NInput
              id="password"
              v-model:value="password"
              type="password"
              show-password-on="click"
              placeholder="密码"
              autocomplete="current-password"
            />

            <NButton type="primary" attr-type="submit" :loading="loading" block>登录</NButton>
          </form>
        </template>
      </div>

      <p class="form-foot">局域网私有部署 · 会话 Cookie 鉴权 · 不对外网暴露</p>
    </section>
  </div>
</template>

<style scoped>
.login-page {
  display: grid;
  grid-template-columns: minmax(280px, 0.9fr) minmax(360px, 1.1fr);
  min-height: 100dvh;
  background: var(--bg);
}

.brand-pane {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px;
  border-right: 1px solid var(--border);
  background: var(--surface-2);
  overflow: hidden;
}

.brand-inner {
  max-width: 360px;
}

.brand-title {
  margin-top: 14px;
  font-family: var(--font-serif);
  font-size: 27px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.brand-sub {
  margin-top: 6px;
  color: var(--text-3);
  font-size: 12px;
  letter-spacing: 0.04em;
}

.brand-points {
  margin: 24px 0 0;
  padding: 0;
  list-style: none;
}

.brand-points li {
  position: relative;
  padding: 6px 0 6px 16px;
  color: var(--text-2);
  font-size: 12.5px;
}

.brand-points li::before {
  position: absolute;
  top: 14px;
  left: 0;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  content: '';
}

.form-pane {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 32px 24px;
}

.form-card {
  width: min(380px, 100%);
  padding: 28px 26px 24px;
  box-shadow: var(--shadow-lift);
}

.form-title {
  font-family: var(--font-serif);
  font-size: 21px;
  font-weight: 700;
  letter-spacing: 0.06em;
}

.form-sub {
  margin-top: 4px;
  color: var(--text-3);
  font-size: 11.5px;
}

.form-alert {
  margin-top: 12px;
}

.form {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 18px;
}

.field-label {
  color: var(--text-2);
  font-size: 11.5px;
}

.form :deep(.n-button) {
  margin-top: 8px;
}

.form-links {
  display: flex;
  justify-content: center;
  margin-top: 14px;
}

.link-btn {
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-size: 11.5px;
  cursor: pointer;
}

.link-btn:hover {
  color: var(--accent-deep);
}

.form-foot {
  color: var(--text-3);
  font-size: 10.5px;
  text-align: center;
}

@media (max-width: 820px) {
  .login-page {
    grid-template-columns: minmax(0, 1fr);
  }

  .brand-pane {
    padding: 28px 24px 8px;
    border-right: 0;
    border-bottom: 1px solid var(--border);
  }

  .brand-points {
    display: none;
  }

  .brand-title {
    font-size: 22px;
  }
}
</style>
