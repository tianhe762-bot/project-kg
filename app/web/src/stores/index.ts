import { createPinia } from 'pinia'

/** 全局唯一 pinia 实例（router 守卫也需要显式传入）。 */
export const pinia = createPinia()
