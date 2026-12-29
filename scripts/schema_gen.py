#!/usr/bin/env python3
"""schema_gen.py —— 从 v3 声明式注册表生成前端 TS 与 docs/05 速查表，并校验漂移。

真源：app/backend/v2/registry/（唯一；旧 v2/schema.py 已删除）
生成：
  - app/web/src/registry/registry.generated.ts（实体/字段/关系/状态分组/颜色 token；含 v2 兼容导出）
  - docs/05-*.md 中 <!-- SCHEMA-GEN:START --> ... <!-- SCHEMA-GEN:END --> 标记区
校验：
  - 上述两处是否与真源一致（--check 漂移退出 1）
  - AGENTS.md 的状态枚举行是否与真源一致（人工维护，--write 只提示）

用法：
  python3 scripts/schema_gen.py --check    # 只校验（默认动作）
  python3 scripts/schema_gen.py --write    # 重新生成（改完 registry 必跑）
  python3 scripts/schema_gen.py --write --check   # 写后立即校验

宿主 python3.10 可运行（registry 为纯标准库声明）。
"""
from __future__ import annotations

import argparse
import difflib
import glob
import json
import os
import sys

BASE = os.environ.get("PROJECT_KG_BASE", str(Path(__file__).resolve().parent.parent))
APP_DIR = os.path.join(BASE, "app")
TS_PATH = os.path.join(APP_DIR, "web", "src", "registry", "registry.generated.ts")
AGENTS_MD = os.path.join(BASE, "AGENTS.md")
START = "<!-- SCHEMA-GEN:START -->"
END = "<!-- SCHEMA-GEN:END -->"
BT = chr(96)

if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from backend.v2 import registry  # noqa: E402


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def load_payload() -> dict:
    """富声明 + 兼容快照（同一真源，两个视图）。"""
    rich = registry.rich_payload()
    rich["compat"] = registry.schema_payload()
    return rich


def gen_ts(payload: dict) -> str:
    compat = payload["compat"]
    entities = payload["entities"]
    relations = payload["relations"]
    color_tokens = {item["label"]: item["color_token"] for item in entities}
    rel_style_tokens = {item["name"]: item["style_token"] for item in relations}
    lines = [
        "/* AUTO-GENERATED — DO NOT EDIT.",
        " * 真源：app/backend/v2/registry/（v3 声明式注册表）",
        " * 生成：python3 scripts/schema_gen.py --write",
        " * 校验：python3 scripts/schema_gen.py --check",
        " */",
        "",
        "export type PropKind = 'str' | 'str_list' | 'int' | 'bool'",
        "export type FieldGroup = 'business' | 'meta' | 'system'",
        "export type FieldFormat =",
        "  | 'text' | 'markdown' | 'mono' | 'status' | 'bool' | 'int' | 'derived' | 'aliases' | 'page'",
        "export type EntityKind = 'named' | 'record'",
        "",
        "export interface StatusSpec {",
        "  values: string[]",
        "  groups: { active: string[]; resolved: string[]; archived: string[] }",
        "}",
        "",
        "export interface FieldSpec {",
        "  name: string",
        "  type: PropKind",
        "  label_zh: string",
        "  group: FieldGroup",
        "  long: boolean",
        "  enum: string[] | null",
        "  suggest: string[] | null",
        "  readonly: boolean",
        "  searchable: boolean",
        "  fmt: FieldFormat | ''",
        "  required: boolean",
        "}",
        "",
        "export interface EntityType {",
        "  label: string",
        "  prefix: string",
        "  kind: EntityKind",
        "  name_field: string",
        "  key_parts: string[]",
        "  label_zh: string",
        "  color_token: string",
        "  icon: string",
        "  subtitle: string",
        "  list_columns: string[]",
        "  in_nav: boolean",
        "  fields: FieldSpec[]",
        "  status: StatusSpec",
        "}",
        "",
        "export interface RelType {",
        "  name: string",
        "  from_labels: string[]",
        "  to_labels: string[]",
        "  label_zh: string",
        "  label_zh_rev: string",
        "  max_out: number | null",
        "  max_in: number | null",
        "  min_out: number | null",
        "  min_in: number | null",
        "  exempt_field: string",
        "  acyclic: boolean",
        "  cycle_override: string",
        "  style_token: string",
        "  generic_write: boolean",
        "}",
        "",
        "# ---- v2 兼容导出（frontend-core 现有 import 不需改）----",
        'export const SCHEMA_VERSION = ' + json.dumps(compat["version"]),
        "",
        "export const ENTITY_LABELS: string[] = " + _json(compat["entities"]),
        "",
        "export const NAME_FIELD: Record<string, string> = " + _json(compat["name_field"]),
        "",
        "export const STATUS_ENUMS: Record<string, string[]> = " + _json(compat["status_enums"]),
        "",
        "export const PROP_TYPES: Record<string, Record<string, PropKind>> = " + _json(compat["prop_types"]),
        "",
        "export const REL_RULES: Record<string, { from: string[]; to: string[] }> = "
        + _json(compat["relation_rules"]),
        "",
        "export const ASSET_LABEL = " + json.dumps(compat["asset_label"]),
        "",
        "export const LIMITS: Record<string, number> = " + _json(compat["limits"]),
        "",
        "# ---- v3/v4 富声明 ----",
        "export const PROJECT_KINDS: string[] = " + _json(payload["project_kinds"]),
        "",
        "export const ORBIT_RANKS: number[] = " + _json(payload.get("orbit_ranks", [0, 1, 2, 3, 4])),
        "",
        "export const DEFAULT_RANKS: Record<string, number> = " + _json(payload.get("default_ranks", {})),
        "",
        "export const ENTITY_KINDS: Record<string, EntityKind> = " + _json(registry.ENTITY_KINDS),
        "",
        "export const RECORD_LABELS: string[] = " + _json(list(registry.RECORD_LABELS)),
        "",
        "export const FIELD_GROUPS: FieldGroup[] = " + _json(payload["field_groups"]),
        "",
        "export const LONG_FIELDS: string[] = " + _json(payload["long_fields"]),
        "",
        "export const ENTITY_TYPES: Record<string, EntityType> = "
        + _json({item["label"]: item for item in entities}),
        "",
        "export const RELATIONS: Record<string, RelType> = "
        + _json({item["name"]: item for item in relations}),
        "",
        "export const FIELDS: Record<string, FieldSpec[]> = "
        + _json({item["label"]: item["fields"] for item in entities}),
        "",
        "export const STATUS_SPECS: Record<string, StatusSpec> = "
        + _json({item["label"]: item["status"] for item in entities}),
        "",
        "export const COLOR_TOKENS: Record<string, string> = " + _json(color_tokens),
        "",
        "export const REL_STYLE_TOKENS: Record<string, string> = " + _json(rel_style_tokens),
        "",
    ]
    # 上面的 "# ----" 只是 Python 列表元素，TS 注释用 //；这里统一替换
    fixed = []
    for line in lines:
        if line.startswith("# ----"):
            line = "//" + line[1:]
        fixed.append(line)
    return "\n".join(fixed)


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _bool(value) -> str:
    return "是" if value else "—"


def _bt(text) -> str:
    return BT + str(text) + BT


def gen_docs(payload: dict) -> str:
    compat = payload["compat"]
    entities = payload["entities"]
    relations = payload["relations"]
    out = [
        "> 本段由 " + _bt("scripts/schema_gen.py") + " 从 " + _bt("app/backend/v2/registry/")
        + " 自动生成，**勿手改**。",
        "> 改真源后执行：" + _bt("python3 scripts/schema_gen.py --write")
        + "；校验：" + _bt("--check") + "。",
        "",
        "### 实体类型（v3 注册表）",
        "",
        "| 实体 | 中文名 | kind | key 前缀 | name 字段 | 颜色 token | 图标 | 导航 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for item in entities:
        out.append("| " + " | ".join([
            item["label"], item["label_zh"], item["kind"], item["prefix"],
            item["name_field"], _bt(item["color_token"]), item["icon"], _bool(item["in_nav"]),
        ]) + " |")
    out += ["", "### 字段声明（按实体，顺序 = 表单顺序）", "",
            "| 实体 | 字段 | 类型 | 中文名 | 分组 | 长文本 | 枚举/建议 | 只读 | 可搜索 | 格式 | 必填 |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for item in entities:
        for field in item["fields"]:
            enum_text = ""
            if field.get("enum"):
                enum_text = "枚举：" + " / ".join(field["enum"])
            elif field.get("suggest"):
                enum_text = "建议：" + " / ".join(field["suggest"])
            out.append("| " + " | ".join([
                item["label"], field["name"], field["type"], _cell(field["label_zh"]),
                field["group"], _bool(field["long"]), _cell(enum_text), _bool(field["readonly"]),
                _bool(field["searchable"]), field.get("fmt") or "—", _bool(field["required"]),
            ]) + " |")
    out += ["", "### 状态枚举与分组", "",
            "| 实体 | status 可选值（顺序） | active | resolved | archived |", "|---|---|---|---|---|"]
    for item in entities:
        status = item["status"]
        groups = status["groups"]
        out.append("| " + " | ".join([
            item["label"],
            " / ".join(_bt(value) for value in status["values"]) if status["values"] else "（无 status）",
            ", ".join(groups["active"]) or "—",
            ", ".join(groups["resolved"]) or "—",
            ", ".join(groups["archived"]) or "—",
        ]) + " |")
    out += ["", "### 关系声明", "",
            "| 关系 | 中文名 | 反向中文名 | from | to | max_out | max_in | 无环 | 样式 token | 通用写接口 |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for item in relations:
        out.append("| " + " | ".join([
            item["name"], _cell(item["label_zh"]), _cell(item["label_zh_rev"]),
            ", ".join(item["from_labels"]), ", ".join(item["to_labels"]),
            str(item["max_out"]) if item["max_out"] is not None else "—",
            str(item["max_in"]) if item["max_in"] is not None else "—",
            _bool(item["acyclic"]), _bt(item["style_token"]), _bool(item["generic_write"]),
        ]) + " |")
    out += ["", "### 可写属性白名单（v2 兼容视图，按表单顺序）", "",
            "| 实体 | 可写属性 |", "|---|---|"]
    for label in compat["entities"]:
        out.append("| " + label + " | " + _cell(", ".join(compat["prop_types"].get(label) or {})) + " |")
    out += ["", "### 常量", "",
            "- " + _bt("SCHEMA_VERSION") + " = " + _bt(compat["version"]),
            "- " + _bt("ASSET_LABEL") + " = " + _bt(compat["asset_label"]),
            "- " + _bt("PROJECT_KINDS") + " = " + " / ".join(_bt(value) for value in payload["project_kinds"]),
            "- " + _bt("LIMITS") + " = " + _bt(json.dumps(compat["limits"], ensure_ascii=False)),
            "- " + _bt("LONG_FIELDS") + " = " + " / ".join(_bt(value) for value in payload["long_fields"]),
            ]
    return "\n".join(out)


def replace_block(text: str, body: str) -> str:
    if START not in text or END not in text:
        raise SystemExit("文档缺少 SCHEMA-GEN 标记：" + START + " / " + END)
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    return head + START + "\n" + body + "\n" + END + tail


def check_agents(payload: dict) -> list[str]:
    if not os.path.isfile(AGENTS_MD):
        return ["找不到 AGENTS.md：" + AGENTS_MD]
    text = open(AGENTS_MD, encoding="utf-8").read()
    problems = []
    for label, values in payload["compat"]["status_enums"].items():
        if not values or label == "Core":
            continue
        line = next((ln for ln in text.splitlines() if ln.strip().startswith("- " + label + "：")), None)
        if line is None:
            problems.append("AGENTS.md 缺少状态枚举行：" + label)
            continue
        parts = line.split(BT)
        if len(parts) < 3:
            problems.append("AGENTS.md 状态枚举行格式异常：" + label)
            continue
        got = {x.strip() for x in parts[1].split("/")}
        if got != set(values):
            problems.append("AGENTS.md 状态枚举不一致：" + label
                            + " 文档=" + "/".join(sorted(got)) + " 真源=" + "/".join(values))
    return problems


def unified(old: str, new: str, name: str) -> str:
    rows = list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                     fromfile=name + "（当前）", tofile=name + "（应为）", lineterm=""))
    return "\n".join(rows[:120])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只校验（默认动作）")
    ap.add_argument("--write", action="store_true", help="重新生成生成物")
    args = ap.parse_args()
    if not args.write:
        args.check = True

    payload = load_payload()
    problems: list[str] = []

    ts_new = gen_ts(payload)
    ts_old = open(TS_PATH, encoding="utf-8").read() if os.path.isfile(TS_PATH) else ""
    if ts_old != ts_new:
        problems.append("前端 TS 生成物已过期：" + TS_PATH)
        if args.write:
            os.makedirs(os.path.dirname(TS_PATH), exist_ok=True)
            open(TS_PATH, "w", encoding="utf-8").write(ts_new)
            problems.remove("前端 TS 生成物已过期：" + TS_PATH)
        elif args.check:
            print(unified(ts_old, ts_new, TS_PATH))

    doc_files = sorted(glob.glob(os.path.join(BASE, "docs", "05-*.md")))
    if not doc_files:
        pass  # docs/05 已下架：不再生成/校验速查表
    elif len(doc_files) != 1:
        problems.append("docs/05 定位失败：" + str(doc_files))
    else:
        path = doc_files[0]
        old = open(path, encoding="utf-8").read()
        new = replace_block(old, gen_docs(payload))
        if old != new:
            problems.append("docs/05 生成表已过期：" + path)
            if args.write:
                open(path, "w", encoding="utf-8").write(new)
                problems.remove("docs/05 生成表已过期：" + path)
            elif args.check:
                print(unified(old, new, path))

    agents_problems = check_agents(payload)
    if args.write and agents_problems:
        print("⚠ 无法自动修 AGENTS.md，请手改：")
        for item in agents_problems:
            print("  - " + item)
    problems += agents_problems

    if problems:
        print("✗ schema 漂移/错误 %d 项：" % len(problems))
        for item in problems:
            print("  - " + item)
        return 1
    print("✓ schema 单一真源一致（v" + payload["version"] + "）：TS / docs/05 / AGENTS.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
