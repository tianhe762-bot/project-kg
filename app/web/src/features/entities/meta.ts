/**
 * 实体展示元数据（feature 层，页面专用）。
 *
 * 真源唯一：app/backend/v2/registry/ → scripts/schema_gen.py → ./registry.generated.ts。
 * 本文件不维护字段白名单/列表列/状态分组，全部从生成物派生：
 *  - 字段列表：FIELDS
 *  - 名称字段：NAME_FIELD（所有类型均为 name）
 *  - 列表列/状态分组：在页面直接消费 ENTITY_TYPES / STATUS_SPECS
 */
import type { Label } from '@/api/types'
import { ENTITY_TYPES, FIELDS, NAME_FIELD } from '@/registry'
import type { FieldFormat, FieldGroup, FieldSpec } from '@/registry'

export type FieldType = FieldSpec['type']
export type { FieldGroup, FieldFormat }

export interface EntityFieldSpec {
  name: string
  label: string
  type: FieldType
  group: FieldGroup
  fmt: FieldFormat
  long: boolean
  enum?: string[]
  suggest?: string[]
  readonly?: boolean
  required?: boolean
}

function toFieldSpec(spec: FieldSpec): EntityFieldSpec {
  return {
    name: spec.name,
    label: spec.label_zh || spec.name,
    type: spec.type,
    group: spec.group,
    fmt: spec.fmt || 'text',
    long: spec.long,
    enum: spec.enum ?? undefined,
    suggest: spec.suggest ?? undefined,
    readonly: spec.readonly,
    required: spec.required
  }
}

/** 由生成物派生的字段视图（不手写字段名）。 */
const FIELD_VIEWS: Record<Label, EntityFieldSpec[]> = Object.fromEntries(
  Object.entries(FIELDS).map(([label, specs]) => [label, specs.map(toFieldSpec)])
) as Record<Label, EntityFieldSpec[]>

export function fieldsOf(label: Label, group?: FieldGroup): EntityFieldSpec[] {
  const list = FIELD_VIEWS[label] || []
  return group ? list.filter((item) => item.group === group) : list
}

export function fieldOf(label: Label, name: string): EntityFieldSpec | undefined {
  return (FIELD_VIEWS[label] || []).find((item) => item.name === name)
}

/** 类型图标 path（与 layouts/icons.ts 的实体图标一致，避免额外图标依赖）。 */
export const TYPE_ICONS: Record<Label, string> = {
  Core: 'M8 3.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9zM8 6.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3zM2 8h2M12 8h2M8 2v2M8 12v2',
  Server: 'M3 3h12v4H3zM3 9h12v4H3zM5 5h.01M5 11h.01',
  Service: 'M8 2l5 3v6l-5 3-5-3V5zM8 6l2.5 1.5v3L8 12l-2.5-1.5v-3z',
  Project: 'M2 5h5l1.5 2H16v8H2z',
  Issue: 'M8 2l6 12H2zM8 6v4M8 12h.01'
}

export const GROUP_LABELS: Record<'active' | 'resolved' | 'archived', string> = {
  active: '在用 / 未了结',
  resolved: '已了结 / 停用',
  archived: '业务归档'
}

/** 实体显示名：注册表 NAME_FIELD（当前全部类型均为 name）。 */
export function primaryField(label: Label): string {
  return NAME_FIELD[label] || ENTITY_TYPES[label]?.name_field || 'name'
}

export function displayName(label: Label, props: Record<string, unknown> | undefined, fallback = ''): string {
  const source = props || {}
  const raw = source[primaryField(label)] ?? source.name
  const text = typeof raw === 'string' ? raw.trim() : ''
  return text || fallback
}

/** 从 props 中取状态；列表节点 status 在顶层。 */
export function nodeStatus(props: Record<string, unknown> | undefined, status?: string): string {
  if (status) return status
  const raw = props?.status
  return typeof raw === 'string' ? raw : ''
}

/** 从 props 中取别名列表。 */
export function nodeAliases(props: Record<string, unknown> | undefined): string[] {
  const raw = props?.aliases
  if (!Array.isArray(raw)) return []
  return raw.filter((item): item is string => typeof item === 'string' && item.trim() !== '')
}
