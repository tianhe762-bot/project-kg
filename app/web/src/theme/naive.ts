import type { GlobalThemeOverrides } from 'naive-ui'

/**
 * 运行时生成 Naive UI themeOverrides：全部取自 tokens.css 的 CSS 变量，
 * 主题切换后由 App.vue 重新调用（不缓存色值）。
 * 说明：Naive UI 内部会做颜色混合运算，因此这里读取的是 getComputedStyle
 * 解析后的具体色值，而不是 var() 表达式。
 */
function readVar(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return value || fallback
}

export function buildThemeOverrides(): GlobalThemeOverrides {
  const text = readVar('--text', 'black')
  const text2 = readVar('--text-2', 'gray')
  const text3 = readVar('--text-3', 'gray')
  const surface = readVar('--surface', 'white')
  const surfaceRaised = readVar('--surface-raised', 'white')
  const surface2 = readVar('--surface-2', 'white')
  const bg = readVar('--bg', 'white')
  const accent = readVar('--accent', 'orange')
  const accentDeep = readVar('--accent-deep', 'orange')
  const accentContrast = readVar('--accent-contrast', 'black')
  const border = readVar('--border', 'gray')
  const borderStrong = readVar('--border-strong', 'gray')
  const success = readVar('--success', 'green')
  const warning = readVar('--warning', 'orange')
  const danger = readVar('--danger', 'red')
  const info = readVar('--info', 'blue')
  const hover = readVar('--graph-hover-bg', 'transparent')
  const hoverSoft = readVar('--graph-hover-bg-soft', 'transparent')

  const fontFamily =
    '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", ' +
    '"Microsoft YaHei", "Noto Sans SC", "Helvetica Neue", Arial, sans-serif'
  const fontFamilyMono =
    'ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace'

  return {
    common: {
      primaryColor: accent,
      primaryColorHover: accentDeep,
      primaryColorPressed: accentDeep,
      primaryColorSuppl: accent,
      infoColor: info,
      successColor: success,
      warningColor: warning,
      errorColor: danger,
      textColorBase: text,
      textColor1: text,
      textColor2: text,
      textColor3: text2,
      textColorDisabled: text3,
      placeholderColor: text3,
      borderColor: border,
      dividerColor: border,
      borderRadius: '8px',
      borderRadiusSmall: '6px',
      fontFamily,
      fontFamilyMono,
      bodyColor: bg,
      cardColor: surface,
      modalColor: surface,
      popoverColor: surface,
      tableColor: surface,
      inputColor: surfaceRaised,
      hoverColor: hoverSoft,
      pressedColor: hover,
      actionColor: hoverSoft,
      tagColor: hoverSoft,
      scrollbarColor: border,
      scrollbarColorHover: borderStrong
    },
    Button: {
      color: surface,
      colorHover: surface2,
      colorPressed: surface2,
      colorFocus: surface,
      textColor: text,
      textColorHover: text,
      textColorPressed: text,
      textColorFocus: text,
      border: '1px solid ' + border,
      borderHover: '1px solid ' + borderStrong,
      borderPressed: '1px solid ' + borderStrong,
      borderFocus: '1px solid ' + borderStrong,
      colorPrimary: accent,
      colorHoverPrimary: accentDeep,
      colorPressedPrimary: accentDeep,
      colorFocusPrimary: accent,
      textColorPrimary: accentContrast,
      textColorHoverPrimary: accentContrast,
      textColorPressedPrimary: accentContrast,
      textColorFocusPrimary: accentContrast,
      borderPrimary: '1px solid ' + accentDeep,
      borderHoverPrimary: '1px solid ' + accentDeep,
      borderPressedPrimary: '1px solid ' + accentDeep,
      borderFocusPrimary: '1px solid ' + accentDeep,
      borderRadiusMedium: '8px',
      heightMedium: '38px',
      heightSmall: '30px',
      fontWeight: '600'
    },
    Input: {
      color: surfaceRaised,
      colorFocus: surfaceRaised,
      textColor: text,
      placeholderColor: text3,
      caretColor: accentDeep,
      border: '1px solid ' + border,
      borderHover: '1px solid ' + borderStrong,
      borderFocus: '1px solid ' + accentDeep,
      boxShadowFocus: 'none',
      borderRadius: '8px',
      heightMedium: '36px',
      heightLarge: '42px'
    },
    Card: {
      color: surface,
      borderColor: border,
      borderRadius: '10px'
    },
    DataTable: {
      thColor: surface2,
      thTextColor: text2,
      tdColor: surface,
      tdColorHover: hoverSoft,
      borderColor: border
    },
    Tag: {
      color: hoverSoft,
      textColor: text2,
      border: '1px solid ' + border
    },
    Dropdown: {
      color: surface,
      optionTextColor: text,
      optionTextColorHover: text,
      optionColorHover: hoverSoft
    },
    Dialog: {
      color: surface,
      titleTextColor: text,
      textColor: text2
    },
    Drawer: {
      color: surface
    },
    Menu: {
      itemTextColor: text2,
      itemTextColorActive: text,
      itemTextColorActiveHover: text,
      itemIconColor: text3,
      itemIconColorActive: accentDeep,
      itemColorActive: hoverSoft,
      itemColorActiveHover: hover,
      itemColorHover: hoverSoft
    }
  }
}
