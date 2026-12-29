"""v2/v3 身份：不可变 id（ULID）+ 自然键 key + 显示名。

ULID：48 位毫秒时间 + 80 位随机，Crockford base32，26 位小写。
所有类型统一 <type>:<ulid>，不再区分 UUID/ULID。

v3 键规则（D5）：
- 命名型实体（Server/Service/Project）：key 由自然键生成（见 key_for），创建后冻结；
- 记录型实体（Issue/Solution）：新建未显式传 key 时 key = <prefix>:<新 ULID>，
  显式传 key 时仅按 key 精确幂等更新；取消按显示名兜底。
"""
from __future__ import annotations

import re
import secrets
import time
import unicodedata

CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"
# 注意：Solution 已从注册表下线（2026-12-10），但前缀与记录型标签**必须保留**：
# :Archived 里存量归档节点的 id 仍是 solution:<ULID>，resolve.parse_id / archived_business_labels
# 依赖这里识别它们（恢复/查看归档记录）。新写入由注册表 validate_label 拦截，不会新建 Solution。
TYPE_PREFIX = {
    "Core": "core",
    "Server": "server",
    "Service": "service",
    "Project": "project",
    "Issue": "issue",
    "Solution": "solution",
    "Document": "document",
    "Section": "section",
    "Evidence": "evidence",
    "Asset": "asset",
}
KEY_PREFIX = TYPE_PREFIX

# 不可变 id 形态：<小写前缀>:<26 位 Crockford base32>
ID_RE = re.compile(r"^([a-z]+):([0-9a-hjkmnp-tv-z]{26})$")
_ULID_RE = re.compile(r"^[0-9a-hjkmnp-tv-z]{26}$")

RECORD_LABELS = ("Issue", "Solution")  # Solution 仅用于归档节点识别（resolve.py），不参与新写入
NAMED_LABELS = ("Core", "Server", "Service", "Project")


def ulid() -> str:
    value = (int(time.time() * 1000) << 80) | int.from_bytes(secrets.token_bytes(10), "big")
    chars = []
    for _ in range(26):
        chars.append(CROCKFORD[value & 31])
        value >>= 5
    return "".join(reversed(chars))


def new_id(label: str) -> str:
    if label not in TYPE_PREFIX:
        raise ValueError("非法 label：" + str(label))
    return TYPE_PREFIX[label] + ":" + ulid()


def new_key(label: str) -> str:
    """记录型实体的新 key：<prefix>:<ULID>（ULID 与 id 同算法但独立生成）。"""
    if label not in TYPE_PREFIX:
        raise ValueError("非法 label：" + str(label))
    return TYPE_PREFIX[label] + ":" + ulid()


def norm_part(value) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    text = re.sub(r"\s+", "-", text)
    text = text.lower()
    for ch in ("/", "{", "}"):
        text = text.replace(ch, "-")
    text = re.sub(r"-+", "-", text).strip("-")
    return text


def key_for(label: str, props: dict, *, host_name: str | None = None) -> str:
    """命名型实体按自然键生成 key；调用方已做必填校验。

    Service 的 key 主机段使用 RUNS_ON 目标 Server 的 name（v3 起由 host 解析得到），
    不再从可写的 server_name 属性生成。
    """
    if label == "Core":
        base = norm_part(props.get("name") or "root")
        return "core:" + (base or "root")
    if label == "Server":
        base = norm_part(props.get("name") or "")
        if not base:
            raise ValueError("Server 需要 name")
        return "server:" + base
    if label == "Project":
        base = norm_part(props.get("name") or "")
        if not base:
            raise ValueError("Project 需要 name")
        return "project:" + base
    if label == "Service":
        server = norm_part(host_name or props.get("server_name") or "")
        name = norm_part(props.get("name") or "")
        if not server or not name:
            raise ValueError("Service 需要 host（Server）和 name")
        port = props.get("port")
        port_text = "none" if port in (None, "", 0, "0") else str(int(port))
        return f"service:{server}:{name}:{port_text}"
    if label in RECORD_LABELS:
        # 记录型实体不走显示名兜底；新建时由 upsert 生成 new_key()
        return new_key(label)
    raise ValueError("非法 label：" + str(label))


def parse_id(value: str) -> tuple[str, str] | None:
    """返回 (type, ulid) 或 None（严格匹配不可变 id 形态）。"""
    if not isinstance(value, str):
        return None
    match = ID_RE.match(value)
    if match is None:
        return None
    prefix, suffix = match.group(1), match.group(2)
    if prefix not in TYPE_PREFIX.values():
        return None
    return prefix, suffix


def is_record_label(label: str) -> bool:
    return label in RECORD_LABELS
