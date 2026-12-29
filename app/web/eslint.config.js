import pluginVue from 'eslint-plugin-vue'
import tseslint from 'typescript-eslint'
import vueParser from 'vue-eslint-parser'

/**
 * ESLint 9 flat config。
 *
 * 色值门禁（docs/11 §4.1）：src/theme/** 之外禁止出现十六进制 / rgb() / hsl() 字面量，
 * 统一使用 theme token。CSS 侧由 stylelint 的 color-no-hex / function-disallowed-list 兜底。
 */
const COLOR_SELECTOR = "Literal[value=/^(#(?:[0-9a-fA-F]{3,8})|rgba?\\(|hsla?\\()/]"

export default [
  {
    ignores: [
      'dist/**',
      'node_modules/**',
      '.preview/**',
      'src/api/types.gen.ts',
      'src/api/openapi.json'
    ]
  },
  ...pluginVue.configs['flat/essential'],
  ...tseslint.configs.recommended,
  {
    files: ['**/*.vue'],
    languageOptions: {
      parser: vueParser,
      parserOptions: {
        parser: tseslint.parser,
        ecmaVersion: 'latest',
        sourceType: 'module',
        extraFileExtensions: ['.vue']
      }
    }
  },
  {
    files: ['**/*.{ts,vue}'],
    rules: {
      'no-restricted-syntax': [
        'error',
        {
          selector: COLOR_SELECTOR,
          message: '禁止硬编码色值：请使用 src/theme/tokens.css 中的 token（theme/ 目录豁免）。'
        }
      ],
      '@typescript-eslint/no-explicit-any': 'off',
      '@typescript-eslint/no-empty-object-type': 'off',
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
      'vue/multi-word-component-names': 'off',
      'vue/require-default-prop': 'off',
      'vue/max-attributes-per-line': 'off',
      'vue/singleline-html-element-content-newline': 'off',
      'vue/html-self-closing': 'off',
      'vue/html-indent': 'off',
      'vue/attributes-order': 'off',
      'vue/first-attribute-linebreak': 'off',
      'vue/html-closing-bracket-newline': 'off',
      'vue/html-closing-bracket-spacing': 'off',
      'vue/no-v-html': 'off'
    }
  },
  {
    files: ['src/theme/**'],
    rules: { 'no-restricted-syntax': 'off' }
  }
]
