import type { MarkdownIt, RendererRule } from 'markdown-it'
import { config } from 'md-editor-v3'

import { hljs } from './markdown'

/**
 * md-editor-v3 全局配置：
 * - 使用本地 highlight.js 实例，避免离线局域网去 unpkg 拉 CDN
 * - 代码主题 CSS 用空 data URI，语法配色由页面样式统一接管
 * - Markdown 里的视频（mp4/webm）渲染为内嵌 <video>
 */
const LOCAL_HIGHLIGHT_CSS =
  'data:text/css;charset=utf-8,' + encodeURIComponent('/* syntax colors: theme/markdown.css */')

let initialized = false

export function setupMarkdownEditor(): void {
  if (initialized) return
  initialized = true

  config({
    editorExtensions: {
      highlight: {
        instance: hljs,
        css: {
          atom: { light: LOCAL_HIGHLIGHT_CSS, dark: LOCAL_HIGHLIGHT_CSS }
        }
      }
    },
    markdownItConfig: (md: MarkdownIt) => {
      const defaultImageRule = md.renderer.rules.image
      const imageRule: RendererRule = (tokens, index, options, env, self) => {
        const token = tokens[index]
        const rawSrc = token.attrGet('src')
        const src = typeof rawSrc === 'string' ? rawSrc : ''
        if (/\.(mp4|webm)(\?.*)?$/i.test(src)) {
          return (
            '<video class="md-video" controls preload="metadata" src="' +
            md.normalizeLink(src) +
            '"></video>'
          )
        }
        if (defaultImageRule) return defaultImageRule(tokens, index, options, env, self)
        return self.renderToken(tokens, index, options)
      }
      md.renderer.rules.image = imageRule
    }
  })
}
