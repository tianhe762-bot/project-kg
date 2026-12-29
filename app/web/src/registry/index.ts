import type { Label } from '@/api/types'

import {
  ASSET_LABEL,
  ENTITY_LABELS,
  ENTITY_TYPES,
  FIELDS,
  LIMITS,
  NAME_FIELD,
  PROP_TYPES,
  REL_RULES,
  SCHEMA_VERSION,
  STATUS_ENUMS,
  STATUS_SPECS
} from './registry.generated'
import type { FieldFormat, FieldGroup, FieldSpec, PropKind } from './registry.generated'

/**
 * 前端注册表视图层。
 *
 * 真源唯一：app/backend/v2/registry/ → scripts/schema_gen.py → ./registry.generated.ts。
 * 本文件禁止手写枚举值/属性白名单/关系方向，只保留：
 *  - 生成物再导出；
 *  - 表单展示元数据（中文 label/placeholder/help、required、hidden）；
 *  - 由生成物派生的 NODE_FIELDS / STATUS_OPTIONS / WRITABLE_KEYS / RELATION_RULES；
 *  - key 预览 / 表单值构建工具。
 *
 * TODO(backend-api): v3 生成物（ENTITY_TYPES/RELATIONS/FIELDS 富声明）就绪后，
 * 本文件改为直接消费 ENTITY_TYPES（list_columns/icon/color_token/status.groups/in_nav），
 * 现有导出名保持不变以便页面平滑迁移。
 */

export {
  ASSET_LABEL,
  ENTITY_LABELS,
  ENTITY_TYPES,
  FIELDS,
  LIMITS,
  NAME_FIELD,
  PROP_TYPES,
  REL_RULES,
  SCHEMA_VERSION,
  STATUS_ENUMS,
  STATUS_SPECS
}
export type { FieldFormat, FieldGroup, FieldSpec, PropKind }

export const ALL_LABELS = ENTITY_LABELS as Label[]

/** 侧边导航与常规新建列表（剔除 in_nav=false 的 0级奇点 Core） */
export const NAV_LABELS: Label[] = ALL_LABELS.filter(
  (label) => ENTITY_TYPES[label]?.in_nav !== false
)

/** 五级天体星级中文名（0..4） */
export const RANK_LABELS: Record<number, string> = {
  0: '0级 · 奇点',
  1: '1级 · 恒星',
  2: '2级 · 行星',
  3: '3级 · 卫星',
  4: '4级 · 陨石'
}

export const DEFAULT_RANK_BY_LABEL: Record<Label, number> = {
  Core: 0,
  Server: 1,
  Project: 2,
  Service: 3,
  Issue: 4
}

export function rankLabel(rank?: number, label?: Label): string {
  const resolved =
    typeof rank === 'number' && Number.isInteger(rank)
      ? rank
      : label
        ? DEFAULT_RANK_BY_LABEL[label]
        : 2
  return RANK_LABELS[resolved] || `${resolved}级`
}

/** 中文类型名（导航 / 表格 / 档案页标题） */
export const LABEL_ZH: Record<Label, string> = {
  Core: '奇点',
  Server: '服务器',
  Service: '服务',
  Project: '项目',
  Issue: '故障'
}

/** 状态中文名（徽标展示） */
export const STATUS_LABELS: Record<string, string> = {
  online: '在线',
  offline: '离线',
  archived: '已归档',
  limited: '受限',
  unknown: '未知',
  running: '运行中',
  stopped: '已停止',
  active: '进行中',
  paused: '已暂停',
  planned: '计划中',
  external: '外部',
  open: '未解决',
  fixed: '已修复',
  workaround: '已绕过',
  wontfix: '不修复',
  invalid: '无效',
  by_design: '设计如此',
  unfixed: '未修复'
}

export function statusLabel(status?: string): string {
  if (!status) return '—'
  return STATUS_LABELS[status] || status
}

export type FieldType = 'text' | 'textarea' | 'number' | 'boolean' | 'aliases' | 'status'

export interface FieldDef {
  key: string
  label: string
  type: FieldType
  required?: boolean
  placeholder?: string
  help?: string
}

interface FieldMeta {
  type?: FieldType
  hidden?: boolean
  placeholder?: string
  help?: string
}

type LabelFieldMeta = Partial<Record<string, FieldMeta>>

/** 中文展示元数据（与生成的白名单逐键对齐；缺省 label 回退为字段名）。 */
const FIELD_META: Record<Label, LabelFieldMeta> = {
  Core: {
    name: { placeholder: '例如 root' },
    rank: { hidden: true },
    pin_x: { hidden: true },
    pin_y: { hidden: true }
  },
  Server: {
    name: { placeholder: '例如 prod-server-01', help: '参与生成自然键 key，创建后改名不改 key。' },
    ip: { placeholder: '192.168.x.x' },
    rank: { type: 'number', help: '1=恒星（默认）/ 2=行星 / 3=卫星 / 4=陨石' },
    pin_x: { hidden: true },
    pin_y: { hidden: true }
  },
  Service: {
    name: { placeholder: '例如 dsh-web' },
    server_name: { hidden: true },
    port: { placeholder: '3080（无则留空）' },
    rank: { type: 'number', help: '3=卫星（默认）/ 2=行星 / 1=恒星' },
    pin_x: { hidden: true },
    pin_y: { hidden: true }
  },
  Project: {
    rank: { type: 'number', help: '2=行星（默认）/ 1=恒星 / 3=卫星' },
    project_kind: { placeholder: 'deployment / standalone / orchestration / topic / asset' },
    pin_x: { hidden: true },
    pin_y: { hidden: true }
  },
  Issue: {
    name: { placeholder: '一句话描述故障' },
    rank: { type: 'number', help: '4=陨石（默认折叠）/ 提升到 1..3 可常驻星图' },
    pin_x: { hidden: true },
    pin_y: { hidden: true }
  }
}

function defaultFieldType(spec: FieldSpec): FieldType {
  if (spec.type === 'str_list' || spec.fmt === 'aliases') return 'aliases'
  if (spec.type === 'int') return 'number'
  if (spec.type === 'bool') return 'boolean'
  if (spec.fmt === 'status') return 'status'
  if (spec.long || spec.fmt === 'markdown') return 'textarea'
  return 'text'
}

function deriveFields(label: Label): FieldDef[] {
  const meta = FIELD_META[label] || {}
  const fields: FieldDef[] = []
  for (const spec of FIELDS[label] || []) {
    if (spec.readonly) continue
    const item: FieldMeta = meta[spec.name] || {}
    if (item.hidden) continue
    fields.push({
      key: spec.name,
      label: spec.label_zh || spec.name,
      type: item.type || defaultFieldType(spec),
      required: spec.required === true,
      placeholder: item.placeholder,
      help: item.help
    })
  }
  return fields
}

export const NODE_FIELDS: Record<Label, FieldDef[]> = ALL_LABELS.reduce((acc, label) => {
  acc[label] = deriveFields(label)
  return acc
}, {} as Record<Label, FieldDef[]>)

export const STATUS_OPTIONS: Record<Label, string[]> = ALL_LABELS.reduce((acc, label) => {
  acc[label] = [...(STATUS_ENUMS[label] || [])]
  return acc
}, {} as Record<Label, string[]>)

export function statusOptionsFor(label: Label, current?: unknown): string[] {
  const options = STATUS_OPTIONS[label].slice()
  if (typeof current === 'string' && current && !options.includes(current)) options.unshift(current)
  return options
}

/** 可写属性键（生成字段中去掉只读派生字段；hidden 仅表示不进表单，不是不可写）。 */
export const WRITABLE_KEYS: Record<Label, string[]> = ALL_LABELS.reduce((acc, label) => {
  acc[label] = (FIELDS[label] || []).filter((spec) => !spec.readonly).map((spec) => spec.name)
  return acc
}, {} as Record<Label, string[]>)

/* ---------------- 关系规则（由生成物 REL_RULES 派生） ---------------- */

export interface RelationRule {
  type: string
  label: string
  from: Label[]
  to: Label[]
}

export const REL_LABELS: Record<string, string> = {
  ORBITS: '围绕',
  DEPENDS_ON: '依赖',
  AFFECTS: '影响',
  HAS_ASSET: '附件'
}

const isEntityLabel = (value: string): value is Label => (ALL_LABELS as string[]).includes(value)
const HIDDEN_RELATION_TYPES = new Set(['HAS_ASSET'])

export const RELATION_RULES: RelationRule[] = Object.entries(REL_RULES)
  .filter(([type]) => !HIDDEN_RELATION_TYPES.has(type))
  .map(([type, rule]) => ({
    type,
    label: REL_LABELS[type] || type,
    from: rule.from.filter(isEntityLabel),
    to: rule.to.filter(isEntityLabel)
  }))
  .filter((rule) => rule.from.length > 0 && rule.to.length > 0)

export function relationTypeLabel(type: string): string {
  const rule = RELATION_RULES.find((item) => item.type === type)
  return rule ? rule.label : REL_LABELS[type] || type
}

/** 反向关系中文名（档案页「反向关系」分组用，如 A 的 ORBITS 反向 = 下辖 B）。 */
export const REL_LABELS_REV: Record<string, string> = {
  ORBITS: '下辖',
  DEPENDS_ON: '被依赖',
  AFFECTS: '被影响'
}

export function allowedRelationRules(fromLabel: Label, toLabel: Label): RelationRule[] {
  return RELATION_RULES.filter(
    (rule) => rule.from.includes(fromLabel) && rule.to.includes(toLabel)
  )
}

export function validateRelation(type: string, fromLabel: Label, toLabel: Label): string {
  if (fromLabel === toLabel) return '不能创建自环关系。'
  const rule = RELATION_RULES.find((item) => item.type === type)
  if (!rule) return '未知的关系类型。'
  if (!rule.from.includes(fromLabel)) return rule.label + ' 不允许从 ' + fromLabel + ' 出发。'
  if (!rule.to.includes(toLabel)) return rule.label + ' 不允许指向 ' + toLabel + '。'
  return ''
}

/* ---------------- key 预览（服务端最终生成，仅参考） ---------------- */

/** 与后端 v2/identity.py 的 norm_part 对齐：NFKC、去空白、小写、/ { } 转 -、合并并去首尾 -。 */
export function normalizeKeyPart(value: string): string {
  return value
    .normalize('NFKC')
    .trim()
    .replace(/\s+/g, '-')
    .toLowerCase()
    .replace(/[/{}]/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '')
}

/**
 * 预测自然键 key（仅作输入提示，最终以服务端 identity 为准）。
 * v3：Issue 未显式传 key 时由服务端生成 <prefix>:<ULID>。
 */
export function predictKey(label: Label, values: Record<string, unknown>): string {
  const nameField = NAME_FIELD[label] || 'name'
  const rawName = String(values[nameField] || '')
  const name = normalizeKeyPart(rawName)
  if (!name) return '（填写名称后由服务端生成）'
  if (label === 'Service') {
    const server = normalizeKeyPart(String(values.server_name || ''))
    if (!server) return '（填写所属服务器后由服务端生成）'
    const portText = String(values.port ?? '').trim()
    const portNumber = Number(portText)
    const port = portText && Number.isInteger(portNumber) && portNumber > 0 ? String(portNumber) : 'none'
    return 'service:' + server + ':' + name + ':' + port
  }
  if (label === 'Issue') return label.toLowerCase() + ':<服务端 ULID>'
  return label.toLowerCase() + ':' + name
}

/* ---------------- 表单值 ⇄ 属性对象 ---------------- */

export function initialFormValues(
  label: Label,
  props: Record<string, unknown> | undefined
): Record<string, unknown> {
  const values: Record<string, unknown> = {}
  const source = props || {}
  for (const field of NODE_FIELDS[label]) {
    const raw = source[field.key]
    if (field.type === 'aliases') {
      values[field.key] = Array.isArray(raw) ? raw.map((item) => String(item)) : []
    } else if (field.type === 'boolean') {
      values[field.key] = raw === true
    } else if (field.type === 'number') {
      values[field.key] = raw === null || raw === undefined ? '' : String(raw)
    } else {
      values[field.key] = raw === null || raw === undefined ? '' : String(raw)
    }
  }
  return values
}

export interface BuildPropertiesResult {
  properties: Record<string, unknown>
  errors: string[]
}

export function buildProperties(
  label: Label,
  values: Record<string, unknown>,
  mode: 'create' | 'update'
): BuildPropertiesResult {
  const properties: Record<string, unknown> = {}
  const errors: string[] = []

  for (const field of NODE_FIELDS[label]) {
    const raw = values[field.key]
    if (field.type === 'aliases') {
      const list = Array.isArray(raw)
        ? raw.map((item) => String(item).trim()).filter(Boolean)
        : String(raw || '')
            .split(/[,，\n]/)
            .map((item) => item.trim())
            .filter(Boolean)
      if (list.length > 0 || mode === 'update') properties[field.key] = list
      continue
    }
    if (field.type === 'boolean') {
      properties[field.key] = raw === true
      continue
    }
    if (field.type === 'number') {
      const text = String(raw ?? '').trim()
      if (!text) {
        if (mode === 'update') properties[field.key] = null
        continue
      }
      const number = Number(text)
      if (!Number.isFinite(number) || !Number.isInteger(number)) {
        errors.push(field.label + '必须是整数。')
        continue
      }
      properties[field.key] = number
      continue
    }
    const text = String(raw ?? '').trim()
    if (field.required && !text) {
      errors.push(field.label + '不能为空。')
      continue
    }
    if (text) properties[field.key] = text
    else if (mode === 'update') properties[field.key] = null
  }

  return { properties, errors }
}

export const LABEL_OPTIONS = ALL_LABELS
