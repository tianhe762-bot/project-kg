#!/usr/bin/env python3
"""将现有 Neo4j 知识图谱数据 100% 无损只读导出并迁移至 SQLite (kg.db)。

用法：
  python3 scripts/neo4j_to_sqlite.py --from-json /tmp/neo4j_export.json --out /path/to/kg.db
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from backend import db  # noqa: E402
from backend.v2.registry import DEFAULT_RANKS, SCHEMA_VERSION  # noqa: E402


def import_snapshot(snapshot: dict, out_path: str) -> dict:
    if os.path.exists(out_path):
        os.unlink(out_path)
    for ext in ("-wal", "-shm"):
        if os.path.exists(out_path + ext):
            os.unlink(out_path + ext)

    db.ensure_schema(out_path)
    counts = {"entities": 0, "archived": 0, "relations": 0, "documents": 0, "sections": 0, "migrations": 0}

    with db.write_conn(out_path) as conn:
        for ent in snapshot.get("entities") or []:
            props = dict(ent.get("props") or {})
            aliases = ent.get("aliases")
            if not isinstance(aliases, list):
                aliases = props.get("aliases") if isinstance(props.get("aliases"), list) else []
            label = str(ent.get("label") or "Project")
            rank = ent.get("rank")
            if not isinstance(rank, int) or isinstance(rank, bool):
                rank = int(DEFAULT_RANKS.get(label, 2))
            deleted_at = ent.get("deleted_at")
            conn.execute(
                "INSERT OR REPLACE INTO entities("
                "id, key, label, name, status, rank, summary, props_json, aliases_json, "
                "deleted_at, deleted_by, delete_reason, merged_into, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ent["id"],
                    ent.get("key") if deleted_at is None else None,
                    label,
                    ent.get("name") or ent["id"],
                    ent.get("status") or "",
                    rank,
                    ent.get("summary") or "",
                    json.dumps(props, ensure_ascii=False),
                    json.dumps(aliases, ensure_ascii=False),
                    deleted_at,
                    ent.get("deleted_by") or "",
                    ent.get("delete_reason") or "",
                    ent.get("merged_into") or "",
                    ent.get("created_at") or "",
                    ent.get("updated_at") or "",
                ),
            )
            db.sync_entity_fts(conn, ent["id"])
            if deleted_at is None:
                counts["entities"] += 1
            else:
                counts["archived"] += 1

        for rel in snapshot.get("relations") or []:
            conn.execute(
                "INSERT OR IGNORE INTO relations(type, from_id, to_id, props_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    rel["type"],
                    rel["from_id"],
                    rel["to_id"],
                    json.dumps(rel.get("props") or {}, ensure_ascii=False),
                    rel.get("created_at") or "",
                    rel.get("updated_at") or "",
                ),
            )
            counts["relations"] += 1

        for doc in snapshot.get("documents") or []:
            conn.execute(
                "INSERT OR REPLACE INTO documents(id, key, path, title, managed_by, archived_at, props_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    doc["id"],
                    doc.get("key"),
                    doc.get("path") or "",
                    doc.get("title") or doc.get("path") or doc["id"],
                    doc.get("managed_by") or ("web" if str(doc.get("path") or "").startswith("web/") else "file"),
                    doc.get("archived_at"),
                    json.dumps(doc.get("props") or {}, ensure_ascii=False),
                    doc.get("created_at") or "",
                    doc.get("updated_at") or "",
                ),
            )
            counts["documents"] += 1

        for sec in snapshot.get("sections") or []:
            conn.execute(
                "INSERT OR REPLACE INTO sections("
                "id, key, doc_id, path, heading, heading_path, text, order_num, start_line, anchor, rev, source_hash, archived_at, props_json, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sec["id"],
                    sec.get("key"),
                    sec.get("doc_id") or "",
                    sec.get("path") or "",
                    sec.get("heading") or "",
                    sec.get("heading_path") or "",
                    sec.get("text") or "",
                    int(sec.get("order") or 0),
                    int(sec.get("start_line") or 1),
                    sec.get("anchor") or "",
                    int(sec.get("rev") or 1),
                    sec.get("source_hash") or "",
                    sec.get("archived_at"),
                    json.dumps(sec.get("props") or {}, ensure_ascii=False),
                    sec.get("created_at") or "",
                    sec.get("updated_at") or "",
                ),
            )
            db.sync_section_fts(conn, sec["id"])
            counts["sections"] += 1

        for mig in snapshot.get("migrations") or []:
            conn.execute(
                "INSERT OR REPLACE INTO migrations(id, name, applied_at, props_json) VALUES (?, ?, ?, ?)",
                (mig["id"], mig.get("name") or "", mig.get("applied_at") or "", json.dumps(mig.get("props") or {}, ensure_ascii=False)),
            )
            counts["migrations"] += 1

        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(snapshot.get("schema_version") or SCHEMA_VERSION),),
        )
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Neo4j JSON snapshot into SQLite kg.db")
    parser.add_argument("--from-json", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    with open(args.from_json, encoding="utf-8") as fh:
        snap = json.load(fh)
    counts = import_snapshot(snap, args.out)
    print(json.dumps({"ok": True, "out": args.out, "counts": counts}, ensure_ascii=False))


if __name__ == "__main__":
    main()
