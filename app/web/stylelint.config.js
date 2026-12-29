/**
 * Stylelint：只包样式文件（.css / .vue style 块）。
 * 色值门禁：除 src/theme/**（三层 tokens 的 palette 层必须写字面色值）外，
 * 禁止十六进制与 rgb()/hsl() 字面量；组件统一用 var(--token) / color-mix()。
 */
export default {
  extends: ['stylelint-config-standard'],
  ignoreFiles: ['dist/**', 'node_modules/**', '.preview/**'],
  overrides: [
    {
      files: ['**/*.vue'],
      customSyntax: 'postcss-html'
    },
    {
      files: ['src/theme/**/*.css'],
      rules: {
        'color-no-hex': null,
        'function-disallowed-list': null,
        'selector-pseudo-class-no-unknown': [true, { ignorePseudoClasses: ['deep', 'global', 'slotted'] }]
      }
    }
  ],
  rules: {
    'color-no-hex': true,
    'function-disallowed-list': ['rgb', 'rgba', 'hsl', 'hsla'],
    'selector-pseudo-class-no-unknown': [true, { ignorePseudoClasses: ['deep', 'global', 'slotted'] }],
    'custom-property-pattern': null,
    'selector-class-pattern': null,
    'no-descending-specificity': null,
    'no-duplicate-selectors': null,
    'declaration-block-no-redundant-longhand-properties': null,
    'shorthand-property-no-redundant-values': null,
    'alpha-value-notation': null,
    'color-function-notation': null,
    'value-keyword-case': null,
    'property-no-vendor-prefix': null,
    'media-feature-range-notation': null,
    'at-rule-no-unknown': [true, { ignoreAtRules: ['property', 'custom-variant'] }],
    'custom-property-empty-line-before': null,
    'comment-empty-line-before': null,
    'declaration-empty-line-before': null,
    'rule-empty-line-before': null,
    'selector-not-notation': null
  }
}
