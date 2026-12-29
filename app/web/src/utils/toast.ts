import { createDiscreteApi } from 'naive-ui'
import type { MessageApi } from 'naive-ui'

import { buildThemeOverrides } from '@/theme/naive'

/**
 * 全局轻提示：API 错误、复制成功等共用。
 * 使用 Naive UI discrete API，可在组件外调用；主题切换时重建以复用 tokens。
 */
let messageApi: MessageApi | null = null

function instance(): MessageApi {
  if (!messageApi) {
    messageApi = createDiscreteApi(['message'], {
      configProviderProps: { themeOverrides: buildThemeOverrides() }
    }).message
  }
  return messageApi
}

export const toast = {
  success(content: string): void {
    instance().success(content, { duration: 2600 })
  },
  error(content: string): void {
    instance().error(content, { duration: 4200 })
  },
  warning(content: string): void {
    instance().warning(content, { duration: 3400 })
  },
  info(content: string): void {
    instance().info(content, { duration: 2600 })
  }
}

/** 主题切换后让后续 toast 使用新色板。 */
export function resetToastTheme(): void {
  messageApi = null
}
