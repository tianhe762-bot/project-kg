"""正文哈希（Document 同步通道）：\r\n → \n、strip()、UTF-8 SHA-256。

唯一算法，service.py 与 scripts/kgdoc_sync.py 必须复用同一实现/同一公式，
用于 Section.source_hash 的写入与校验（sync 协议的 base_hash/new_hash）。
"""
from __future__ import annotations

import hashlib


def normalize_text(text: str | None) -> str:
    """规范化正文：CRLF 统一为 LF，再去掉首尾空白。"""
    value = "" if text is None else str(text)
    return value.replace("\r\n", "\n").strip()


def hash_text(text: str | None) -> str:
    """规范化后正文的 UTF-8 SHA-256 hex（64 位小写）。"""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()
