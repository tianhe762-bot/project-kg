import MarkdownIt from 'markdown-it'

import hljs from 'highlight.js/lib/core'
import bash from 'highlight.js/lib/languages/bash'
import css from 'highlight.js/lib/languages/css'
import dockerfile from 'highlight.js/lib/languages/dockerfile'
import http from 'highlight.js/lib/languages/http'
import ini from 'highlight.js/lib/languages/ini'
import javascript from 'highlight.js/lib/languages/javascript'
import json from 'highlight.js/lib/languages/json'
import markdownLanguage from 'highlight.js/lib/languages/markdown'
import nginx from 'highlight.js/lib/languages/nginx'
import python from 'highlight.js/lib/languages/python'
import sql from 'highlight.js/lib/languages/sql'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import yaml from 'highlight.js/lib/languages/yaml'

import type { SectionItem } from '@/api/types'

export { hljs }

/** Section Markdown 渲染：html 关闭（防 XSS），代码块高亮 + 复制按钮。 */

hljs.registerLanguage('bash', bash)
hljs.registerLanguage('css', css)
hljs.registerLanguage('dockerfile', dockerfile)
hljs.registerLanguage('http', http)
hljs.registerLanguage('ini', ini)
hljs.registerLanguage('javascript', javascript)
hljs.registerLanguage('json', json)
hljs.registerLanguage('markdown', markdownLanguage)
hljs.registerLanguage('nginx', nginx)
hljs.registerLanguage('python', python)
hljs.registerLanguage('sql', sql)
hljs.registerLanguage('typescript', typescript)
hljs.registerLanguage('xml', xml)
hljs.registerLanguage('yaml', yaml)

const LANG_ALIAS: Record<string, string> = {
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  console: 'bash',
  env: 'bash',
  js: 'javascript',
  jsx: 'javascript',
  mjs: 'javascript',
  cjs: 'javascript',
  ts: 'typescript',
  tsx: 'typescript',
  yml: 'yaml',
  py: 'python',
  html: 'xml',
  htm: 'xml',
  conf: 'nginx',
  config: 'nginx',
  md: 'markdown',
  text: '',
  txt: '',
  plaintext: '',
  plain: '',
  log: ''
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function resolveLanguage(raw: string): string {
  const key = raw.toLowerCase()
  if (Object.prototype.hasOwnProperty.call(LANG_ALIAS, key)) return LANG_ALIAS[key]
  return key
}

function isVideoUrl(url: string): boolean {
  return /\.(mp4|webm)(\?.*)?$/i.test(url)
}

function escapeAttr(value: string): string {
  return escapeHtml(value)
}

const COPY_ICON =
  '<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true">' +
  '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/>' +
  '<path d="M10.5 3.5V3A1.5 1.5 0 0 0 9 1.5H3A1.5 1.5 0 0 0 1.5 3v6A1.5 1.5 0 0 0 3 10.5h.5"/></svg>'

let codeBuffer: string[] = []

const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
  typographer: false
})

md.renderer.rules.fence = (tokens, index) => {
  const token = tokens[index]
  const info = (token.info || '').trim()
  const rawLang = (info.split(/\s+/)[0] || '').toLowerCase()
  const language = resolveLanguage(rawLang)
  const code = token.content.replace(/\n+$/, '')
  const displayLang = language || 'text'

  let highlighted: string
  if (language && hljs.getLanguage(language)) {
    try {
      highlighted = hljs.highlight(code, { language, ignoreIllegals: true }).value
    } catch {
      highlighted = escapeHtml(code)
    }
  } else {
    highlighted = escapeHtml(code)
  }

  const codeIndex = codeBuffer.length
  codeBuffer.push(code)

  return (
    '<div class="code-block">' +
    '<div class="code-head">' +
    '<span class="code-lang">' +
    escapeHtml(displayLang) +
    '</span>' +
    '<button type="button" class="code-copy" data-code-index="' +
    codeIndex +
    '" title="复制代码">' +
    COPY_ICON +
    '<span class="code-copy-label">复制</span>' +
    '</button>' +
    '</div>' +
    '<pre class="code-pre"><code class="hljs">' +
    highlighted +
    '</code></pre>' +
    '</div>'
  )
}

const defaultImageRule = md.renderer.rules.image
md.renderer.rules.image = (tokens, index, options, env, self) => {
  const token = tokens[index]
  const rawSrc = token.attrGet('src')
  const src = typeof rawSrc === 'string' ? rawSrc : ''
  if (isVideoUrl(src)) {
    const alt = (token.content || '').trim() || '视频'
    return (
      '<video class="md-video" controls preload="metadata" src="' +
      escapeAttr(md.normalizeLink(src)) +
      '">' +
      escapeHtml(alt) +
      '</video>'
    )
  }
  token.attrSet('loading', 'lazy')
  if (defaultImageRule) return defaultImageRule(tokens, index, options, env, self)
  return self.renderToken(tokens, index, options)
}

const defaultLinkOpen = md.renderer.rules.link_open
md.renderer.rules.link_open = (tokens, index, options, env, self) => {
  const token = tokens[index]
  token.attrSet('target', '_blank')
  token.attrSet('rel', 'noreferrer noopener')
  if (defaultLinkOpen) return defaultLinkOpen(tokens, index, options, env, self)
  return self.renderToken(tokens, index, options)
}

export interface RenderedSection {
  id: string
  path: string
  heading: string
  headingPath: string
  startLine: number | null
  updatedAt: string
  archivedAt: string
  rev: number
  html: string
  codes: string[]
}

function renderMarkdown(text: string): { html: string; codes: string[] } {
  codeBuffer = []
  const html = md.render(text || '')
  return { html, codes: codeBuffer }
}

/** 渲染全部 Section（含代码块复制所需的原文缓冲）。 */
export function renderSections(sections: SectionItem[] | undefined): RenderedSection[] {
  return (sections || []).map((section) => {
    const rendered = renderMarkdown(section.text || '')
    return {
      id: section.id,
      path: section.path || '',
      heading: section.heading || section.heading_path || '（未命名段落）',
      headingPath: section.heading_path || '',
      startLine: typeof section.start_line === 'number' ? section.start_line : null,
      updatedAt: section.updated_at || '',
      archivedAt: section.archived_at || '',
      rev:
        typeof section.rev === 'number'
          ? section.rev
          : typeof section.edit_version === 'number'
            ? section.edit_version
            : 1,
      html: rendered.html,
      codes: rendered.codes
    }
  })
}

/** 单段 Markdown 渲染（手记预览 / 原文片段）。 */
export function renderMarkdownText(text: string): { html: string; codes: string[] } {
  return renderMarkdown(text)
}
