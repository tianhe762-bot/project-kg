"""SQLite + FTS5 嵌入式图存储引擎（线程安全、WAL 模式、零外部依赖）。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from . import config

_WRITE_LOCK = threading.RLock()
_SCHEMA_LOCK = threading.Lock()
_INITIALIZED_PATHS: set[str] = set()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    key TEXT UNIQUE,
    label TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT DEFAULT '',
    rank INTEGER NOT NULL DEFAULT 2,
    summary TEXT DEFAULT '',
    props_json TEXT NOT NULL DEFAULT '{}',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    deleted_at TEXT DEFAULT NULL,
    deleted_by TEXT DEFAULT '',
    delete_reason TEXT DEFAULT '',
    merged_into TEXT DEFAULT '',
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_entities_label ON entities(label);
CREATE INDEX IF NOT EXISTS idx_entities_status ON entities(status);
CREATE INDEX IF NOT EXISTS idx_entities_rank ON entities(rank);
CREATE INDEX IF NOT EXISTS idx_entities_deleted ON entities(deleted_at);
CREATE INDEX IF NOT EXISTS idx_entities_updated ON entities(updated_at DESC);

CREATE TABLE IF NOT EXISTS relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    from_id TEXT NOT NULL,
    to_id TEXT NOT NULL,
    props_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT '',
    UNIQUE(type, from_id, to_id)
);

CREATE INDEX IF NOT EXISTS idx_rel_from ON relations(from_id, type);
CREATE INDEX IF NOT EXISTS idx_rel_to ON relations(to_id, type);
CREATE INDEX IF NOT EXISTS idx_rel_type ON relations(type);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    key TEXT UNIQUE,
    path TEXT DEFAULT '',
    title TEXT DEFAULT '',
    managed_by TEXT DEFAULT 'web',
    archived_at TEXT DEFAULT NULL,
    props_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_documents_path ON documents(path);

CREATE TABLE IF NOT EXISTS sections (
    id TEXT PRIMARY KEY,
    key TEXT UNIQUE,
    doc_id TEXT DEFAULT '',
    path TEXT DEFAULT '',
    heading TEXT DEFAULT '',
    heading_path TEXT DEFAULT '',
    text TEXT DEFAULT '',
    order_num INTEGER DEFAULT 0,
    start_line INTEGER DEFAULT 1,
    anchor TEXT DEFAULT '',
    rev INTEGER DEFAULT 1,
    source_hash TEXT DEFAULT '',
    archived_at TEXT DEFAULT NULL,
    props_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sections_doc ON sections(doc_id, order_num);
CREATE INDEX IF NOT EXISTS idx_sections_path ON sections(path, order_num);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    props_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS entity_assets (
    entity_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    PRIMARY KEY (entity_id, asset_id)
);

CREATE TABLE IF NOT EXISTS migrations (
    id TEXT PRIMARY KEY,
    name TEXT DEFAULT '',
    applied_at TEXT DEFAULT '',
    props_json TEXT NOT NULL DEFAULT '{}'
);

CREATE VIRTUAL TABLE IF NOT EXISTS entities_fts USING fts5(
    entity_id UNINDEXED,
    label UNINDEXED,
    name,
    key,
    summary,
    aliases,
    notes,
    tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS sections_fts USING fts5(
    section_id UNINDEXED,
    heading,
    text,
    tokenize='unicode61'
);
"""


@lru_cache(maxsize=1)
def settings() -> config.Settings:
    return config.load()


def db_path() -> str:
    return settings().db_path


def _open_raw(path: str) -> sqlite3.Connection:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def ensure_schema(path: str | None = None) -> None:
    target = path or db_path()
    if target in _INITIALIZED_PATHS and os.path.exists(target):
        return
    with _SCHEMA_LOCK:
        if target in _INITIALIZED_PATHS and os.path.exists(target):
            return
        conn = _open_raw(target)
        try:
            conn.executescript(_SCHEMA_SQL)
            conn.commit()
            _INITIALIZED_PATHS.add(target)
        finally:
            conn.close()


@contextmanager
def read_conn(path: str | None = None) -> Iterator[sqlite3.Connection]:
    target = path or db_path()
    ensure_schema(target)
    conn = _open_raw(target)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def write_conn(path: str | None = None) -> Iterator[sqlite3.Connection]:
    target = path or db_path()
    ensure_schema(target)
    with _WRITE_LOCK:
        conn = _open_raw(target)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def sync_entity_fts(conn: sqlite3.Connection, entity_id: str) -> None:
    """保持 entities_fts 与 entities 同步（已删除/回收站实体从索引移除）。"""
    conn.execute("DELETE FROM entities_fts WHERE entity_id = ?", (entity_id,))
    row = conn.execute(
        "SELECT id, label, name, key, summary, props_json, aliases_json, deleted_at "
        "FROM entities WHERE id = ?",
        (entity_id,),
    ).fetchone()
    if not row or row["deleted_at"] is not None:
        return
    props = json.loads(row["props_json"] or "{}")
    aliases = json.loads(row["aliases_json"] or "[]")
    notes_parts = [
        str(props.get(f) or "")
        for f in ("notes", "description", "goal", "symptom", "steps", "method", "result")
        if props.get(f)
    ]
    conn.execute(
        "INSERT INTO entities_fts(entity_id, label, name, key, summary, aliases, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            row["id"],
            row["label"],
            row["name"] or "",
            row["key"] or "",
            row["summary"] or "",
            " ".join(str(a) for a in aliases if a),
            "\n".join(notes_parts),
        ),
    )


def sync_section_fts(conn: sqlite3.Connection, section_id: str) -> None:
    conn.execute("DELETE FROM sections_fts WHERE section_id = ?", (section_id,))
    row = conn.execute(
        "SELECT id, heading, text, archived_at FROM sections WHERE id = ?",
        (section_id,),
    ).fetchone()
    if not row or row["archived_at"] is not None:
        return
    conn.execute(
        "INSERT INTO sections_fts(section_id, heading, text) VALUES (?, ?, ?)",
        (row["id"], row["heading"] or "", row["text"] or ""),
    )


def health() -> dict:
    with read_conn() as conn:
        rec = conn.execute("SELECT 1 AS ok, sqlite_version() AS v").fetchone()
    return {
        "ok": bool(rec and rec["ok"] == 1),
        "version": f"SQLite {rec['v']} (embedded)" if rec else "SQLite",
    }
