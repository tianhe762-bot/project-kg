"""知识图谱备份双路径（auto / manual）管理与 SQLite 原生原子热备。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone

from .. import config, db
from .audit import audit
from .errors import GatewayError

BUCKETS = ("auto", "manual")
DEFAULT_CONFIG: dict[str, int] = {
    "auto_cypher_keep": 3,
    "auto_dump_keep": 1,
    "manual_keep": 10,
}
CONFIG_LIMITS: dict[str, tuple[int, int]] = {
    "auto_cypher_keep": (1, 30),
    "auto_dump_keep": (0, 10),
    "manual_keep": (1, 50),
}
TAG_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.(db|json|cypher|dump)$")


def _config_path() -> str:
    return os.path.join(config.load().appdata_dir, "backup_config.json")


def _backups_root() -> str:
    return config.load().backups_dir


def _bucket_dir(bucket: str) -> str:
    if bucket not in BUCKETS:
        raise GatewayError("备份分类只能是 auto 或 manual", status=400)
    path = os.path.join(_backups_root(), bucket)
    os.makedirs(path, exist_ok=True)
    return path


def _atomic_write_text(target: str, content: str) -> None:
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = os.path.join(parent, f".tmp-{os.getpid()}-{uuid.uuid4().hex}")
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _iso_mtime(mtime: float) -> str:
    return datetime.fromtimestamp(mtime, timezone.utc).isoformat(timespec="seconds")


def _file_kind(filename: str) -> str:
    if filename.endswith(".db"):
        return "sqlite"
    if filename.endswith(".json"):
        return "json"
    return "cypher" if filename.endswith(".cypher") else "dump"


def _is_valid_backup_filename(filename: str) -> bool:
    if not isinstance(filename, str) or not filename:
        return False
    if filename.startswith(".") or ".." in filename or "/" in filename or "\\" in filename:
        return False
    return bool(FILENAME_RE.match(filename))


def _validate_int_range(name: str, value) -> int:
    low, high = CONFIG_LIMITS[name]
    if isinstance(value, bool) or not isinstance(value, int):
        raise GatewayError(f"{name} 必须是整数（允许范围 {low}..{high}）", status=400)
    if not (low <= value <= high):
        raise GatewayError(f"{name} 超出范围（允许 {low}..{high}，当前 {value}）", status=400)
    return value


def get_backup_config() -> dict[str, int]:
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(_config_path(), encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            for key, (low, high) in CONFIG_LIMITS.items():
                val = raw.get(key)
                if isinstance(val, int) and not isinstance(val, bool) and low <= val <= high:
                    cfg[key] = val
    except (FileNotFoundError, OSError, ValueError):
        pass
    return cfg


def update_backup_config(
    *,
    auto_cypher_keep: int | None = None,
    auto_dump_keep: int | None = None,
    manual_keep: int | None = None,
    prune_now: bool = False,
    actor: str = "web",
) -> dict:
    cfg = get_backup_config()
    if auto_cypher_keep is not None:
        cfg["auto_cypher_keep"] = _validate_int_range("auto_cypher_keep", auto_cypher_keep)
    if auto_dump_keep is not None:
        cfg["auto_dump_keep"] = _validate_int_range("auto_dump_keep", auto_dump_keep)
    if manual_keep is not None:
        cfg["manual_keep"] = _validate_int_range("manual_keep", manual_keep)
    _atomic_write_text(_config_path(), json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    pruned = _prune_manual(cfg["manual_keep"]) if prune_now else []
    audit("backup.config.update", actor=actor, details=cfg)
    return {"config": cfg, "pruned": pruned}


def _scan_bucket(bucket: str) -> list[dict]:
    folder = _bucket_dir(bucket)
    items: list[dict] = []
    try:
        names = os.listdir(folder)
    except OSError:
        return items
    for name in names:
        if not _is_valid_backup_filename(name):
            continue
        full = os.path.join(folder, name)
        if not os.path.isfile(full):
            continue
        try:
            st = os.stat(full)
        except OSError:
            continue
        sha_path = full + ".sha256"
        sha = ""
        if os.path.isfile(sha_path):
            try:
                sha = open(sha_path, encoding="utf-8").read().strip().split()[0]
            except OSError:
                sha = ""
        created = _iso_mtime(st.st_mtime)
        items.append({
            "bucket": bucket,
            "name": name,
            "filename": name,
            "kind": _file_kind(name),
            "size": st.st_size,
            "modified_at": created,
            "created_at": created,
            "mtime": st.st_mtime,
            "has_sha256": bool(sha),
            "sha256": sha,
        })
    items.sort(key=lambda x: (-x["mtime"], x["filename"]))
    for it in items:
        it.pop("mtime", None)
    return items


def list_backups() -> dict:
    auto_items = _scan_bucket("auto")
    manual_items = _scan_bucket("manual")
    return {
        "config": get_backup_config(),
        "limits": {k: {"min": lo, "max": hi} for k, (lo, hi) in CONFIG_LIMITS.items()},
        "auto": auto_items,
        "manual": manual_items,
        "counts": {
            "auto_cypher": sum(1 for x in auto_items if x["kind"] in ("cypher", "sqlite")),
            "auto_dump": sum(1 for x in auto_items if x["kind"] == "dump"),
            "manual": len(manual_items),
        },
    }


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _prune_manual(keep: int) -> list[str]:
    items = _scan_bucket("manual")
    removed: list[str] = []
    for old in items[keep:]:
        name = old["filename"]
        full = os.path.join(_bucket_dir("manual"), name)
        for p in (full, full + ".sha256"):
            if os.path.isfile(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass
        removed.append(name)
    return removed


def create_manual_backup(tag: str = "", actor: str = "web") -> dict:
    clean_tag = (tag or "").strip()
    if clean_tag and not TAG_RE.match(clean_tag):
        raise GatewayError("备份标签只允许字母、数字、点、横线和下划线（最多 40 字符）", status=400)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    suffix = f"-{clean_tag}" if clean_tag else ""
    filename = f"kg-{ts}{suffix}.db"
    folder = _bucket_dir("manual")
    target = os.path.join(folder, filename)
    tmp_path = os.path.join(folder, f".tmp-{os.getpid()}-{uuid.uuid4().hex}.db")

    try:
        with db.read_conn() as src:
            dst = sqlite3.connect(tmp_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
        os.replace(tmp_path, target)
    except Exception as exc:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise GatewayError(f"SQLite 热备失败：{exc}", status=500) from exc

    sha = _sha256_file(target)
    _atomic_write_text(target + ".sha256", f"{sha}  {filename}\n")
    st = os.stat(target)

    # 更新 backup_status.json 供仪表盘展示
    status_path = os.path.join(config.load().appdata_dir, "backup_status.json")
    _atomic_write_text(
        status_path,
        json.dumps(
            {
                "status": "ok",
                "mode": "sqlite",
                "latest": filename,
                "size": st.st_size,
                "sha256": sha,
                "updated_at": _iso_mtime(st.st_mtime),
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
    )

    cfg = get_backup_config()
    pruned = _prune_manual(cfg["manual_keep"])
    with db.read_conn() as conn:
        n_nodes = int(conn.execute("SELECT count(*) AS c FROM entities WHERE deleted_at IS NULL").fetchone()["c"])
        n_rels = int(conn.execute("SELECT count(*) AS c FROM relations").fetchone()["c"])
    created = _iso_mtime(st.st_mtime)
    item = {
        "bucket": "manual",
        "name": filename,
        "filename": filename,
        "kind": "sqlite",
        "size": st.st_size,
        "sha256": sha,
        "modified_at": created,
        "created_at": created,
    }
    audit("backup.manual.create", actor=actor, details={"filename": filename, "size": st.st_size, "pruned": pruned})
    return {
        **item,
        "backup": item,
        "nodes": n_nodes,
        "relationships": n_rels,
        "pruned": pruned,
    }


def resolve_backup_file(bucket: str, filename: str) -> str:
    if not _is_valid_backup_filename(filename):
        raise GatewayError("非法备份文件名", status=400)
    folder = os.path.realpath(_bucket_dir(bucket))
    target = os.path.realpath(os.path.join(folder, filename))
    if not target.startswith(folder + os.sep) or not os.path.isfile(target):
        raise GatewayError("备份文件不存在", status=404)
    return target


def delete_backup(bucket: str, filename: str, actor: str = "web") -> dict:
    target = resolve_backup_file(bucket, filename)
    os.unlink(target)
    sha_path = target + ".sha256"
    if os.path.isfile(sha_path):
        try:
            os.unlink(sha_path)
        except OSError:
            pass
    audit("backup.delete", actor=actor, details={"bucket": bucket, "filename": filename})
    return {"deleted": True, "name": filename, "filename": filename, "bucket": bucket}
