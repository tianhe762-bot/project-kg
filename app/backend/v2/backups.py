"""知识图谱备份双路径（auto / manual）管理与在线手动备份。

设计约定：
- 配置文件：<APPDATA_DIR>/backup_config.json（原子写）；
- 备份目录：<BACKUPS_DIR>/auto/（定时备份）与 <BACKUPS_DIR>/manual/（在线手动备份）；
- 所有删除/滚动清理均连带清理对应 .sha256 校验文件，严格防止路径穿越；
- 在线手动备份通过 APOC 流式导出全量 Cypher 语句并原子落盘，同时记录审计日志。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone

from .. import config
from . import service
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
FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.(cypher|dump)$")

_APOC_EXPORT_CYPHER = (
    "CALL apoc.export.cypher.all(null, {"
    "stream: true, "
    "format: 'cypher-shell', "
    "useOptimizations: {type: 'UNWIND_BATCH', unwindBatchSize: 500}"
    "}) YIELD cypherStatements, nodes, relationships, time"
)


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
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _iso_mtime(mtime: float) -> str:
    return datetime.fromtimestamp(mtime, timezone.utc).isoformat(timespec="seconds")


def _file_kind(filename: str) -> str:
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
    """读取备份保留策略配置；文件缺失或损坏时回退默认值。"""
    cfg = dict(DEFAULT_CONFIG)
    path = _config_path()
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            for key, (low, high) in CONFIG_LIMITS.items():
                val = raw.get(key)
                if isinstance(val, int) and not isinstance(val, bool) and low <= val <= high:
                    cfg[key] = val
    except (FileNotFoundError, OSError, ValueError):
        pass
    return cfg


def _scan_bucket(bucket: str) -> list[dict]:
    directory = _bucket_dir(bucket)
    items: list[tuple[float, str, dict]] = []
    try:
        entries = os.listdir(directory)
    except OSError:
        entries = []
    for name in entries:
        if not _is_valid_backup_filename(name):
            continue
        full = os.path.join(directory, name)
        try:
            if not os.path.isfile(full):
                continue
            st = os.stat(full)
        except OSError:
            continue
        record = {
            "bucket": bucket,
            "name": name,
            "kind": _file_kind(name),
            "size": int(st.st_size),
            "modified_at": _iso_mtime(st.st_mtime),
        }
        items.append((st.st_mtime, name, record))
    items.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return [pair[2] for pair in items]


def _remove_file_and_sha(directory: str, filename: str) -> bool:
    root_real = os.path.realpath(directory)
    target = os.path.realpath(os.path.join(directory, filename))
    if os.path.commonpath([root_real, target]) != root_real:
        raise GatewayError("非法备份文件路径", status=400)
    removed = False
    if os.path.isfile(target):
        os.unlink(target)
        removed = True
    sha_target = target + ".sha256"
    if os.path.isfile(sha_target):
        try:
            os.unlink(sha_target)
        except OSError:
            pass
    return removed


def _prune_bucket(bucket: str, keep: int, *, kind: str | None = None) -> list[str]:
    """保留最新 keep 份，删除超额最老文件及对应 .sha256，返回已删除路径列表。"""
    directory = _bucket_dir(bucket)
    items = _scan_bucket(bucket)
    if kind is not None:
        items = [item for item in items if item["kind"] == kind]
    if len(items) <= keep:
        return []
    victims = items[keep:]
    pruned: list[str] = []
    for item in victims:
        name = item["name"]
        try:
            if _remove_file_and_sha(directory, name):
                pruned.append(f"{bucket}/{name}")
        except OSError:
            continue
    return pruned


def list_backups() -> dict:
    """列出 auto 与 manual 全部有效备份文件，附当前保留策略与分类计数。"""
    cfg = get_backup_config()
    auto_items = _scan_bucket("auto")
    manual_items = _scan_bucket("manual")
    return {
        "config": cfg,
        "auto": auto_items,
        "manual": manual_items,
        "counts": {
            "auto_cypher": sum(1 for item in auto_items if item["kind"] == "cypher"),
            "auto_dump": sum(1 for item in auto_items if item["kind"] == "dump"),
            "manual": len(manual_items),
        },
    }


def update_backup_config(
    auto_cypher_keep: int | None = None,
    auto_dump_keep: int | None = None,
    manual_keep: int | None = None,
    prune_now: bool = True,
    actor: str = "web",
) -> dict:
    """校验并原子保存备份保留策略；prune_now=True 时立即清理超额旧文件。"""
    cfg = get_backup_config()
    updates = {
        "auto_cypher_keep": auto_cypher_keep,
        "auto_dump_keep": auto_dump_keep,
        "manual_keep": manual_keep,
    }
    errors: list[str] = []
    for key, val in updates.items():
        if val is None:
            continue
        try:
            cfg[key] = _validate_int_range(key, val)
        except GatewayError as exc:
            errors.append(str(exc))
    if errors:
        raise GatewayError("；".join(errors), status=400)

    _atomic_write_text(_config_path(), json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")

    pruned: list[str] = []
    if prune_now:
        pruned.extend(_prune_bucket("auto", cfg["auto_cypher_keep"], kind="cypher"))
        pruned.extend(_prune_bucket("auto", cfg["auto_dump_keep"], kind="dump"))
        pruned.extend(_prune_bucket("manual", cfg["manual_keep"]))

    audit().record(
        "backup.config",
        actor=actor,
        label="Backup",
        key="backup_config.json",
        after={"config": cfg, "prune_now": bool(prune_now), "pruned": pruned},
    )
    return {"config": cfg, "pruned": pruned}


def _next_manual_filename(directory: str, tag: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = f"{tag}-{stamp}"
    candidate = f"{base}.cypher"
    if not os.path.exists(os.path.join(directory, candidate)):
        return candidate
    for idx in range(1, 100):
        candidate = f"{base}-{idx}.cypher"
        if not os.path.exists(os.path.join(directory, candidate)):
            return candidate
    return f"{base}-{uuid.uuid4().hex[:6]}.cypher"


def create_manual_backup(tag: str = "manual", actor: str = "web") -> dict:
    """执行一次在线全量 Cypher 手动备份到 backups/manual/，自动生成 .sha256 并按保留数滚存。"""
    clean_tag = str(tag if tag is not None else "manual").strip()
    if not clean_tag:
        clean_tag = "manual"
    if clean_tag.startswith(".") or ".." in clean_tag or not TAG_RE.match(clean_tag):
        raise GatewayError(
            "备份标签仅支持 1-40 位字母、数字、点、下划线或连字符（且不能以点开头或含 ..）",
            status=400,
        )

    directory = _bucket_dir("manual")
    statements: list[str] = []
    nodes_count = 0
    rels_count = 0

    try:
        with service._session() as sess:
            rows = sess.run(_APOC_EXPORT_CYPHER)
            for row in rows:
                stmt = row["cypherStatements"] if "cypherStatements" in row.keys() else None
                if stmt:
                    statements.append(str(stmt))
                row_nodes = row["nodes"] if "nodes" in row.keys() else None
                row_rels = row["relationships"] if "relationships" in row.keys() else None
                if isinstance(row_nodes, int):
                    nodes_count = max(nodes_count, row_nodes)
                if isinstance(row_rels, int):
                    rels_count = max(rels_count, row_rels)
    except GatewayError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise GatewayError(
            "在线备份失败（请确认数据库与 APOC 导出插件运行正常）：" + str(exc)[:240],
            status=500,
        ) from exc

    content = "".join(statements)
    filename = _next_manual_filename(directory, clean_tag)
    target = os.path.join(directory, filename)
    _atomic_write_text(target, content)

    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    _atomic_write_text(target + ".sha256", f"{digest}  {filename}\n")

    st = os.stat(target)
    backup_item = {
        "bucket": "manual",
        "name": filename,
        "kind": "cypher",
        "size": int(st.st_size),
        "modified_at": _iso_mtime(st.st_mtime),
    }

    cfg = get_backup_config()
    pruned = _prune_bucket("manual", cfg["manual_keep"])

    audit().record(
        "backup.manual",
        actor=actor,
        label="Backup",
        entity_id=filename,
        key=f"manual/{filename}",
        after={
            "backup": backup_item,
            "nodes": nodes_count,
            "relationships": rels_count,
            "sha256": digest,
            "pruned": pruned,
        },
    )
    return {
        "backup": backup_item,
        "nodes": nodes_count,
        "relationships": rels_count,
        "pruned": pruned,
    }


def delete_backup(bucket: str, filename: str, actor: str = "web") -> dict:
    """严格校验 bucket 与 filename，删除目标备份文件及 .sha256，写审计日志。"""
    if bucket not in BUCKETS:
        raise GatewayError("备份分类只能是 auto 或 manual", status=400)
    if not _is_valid_backup_filename(filename):
        raise GatewayError(
            "非法备份文件名：仅允许字母、数字、点、下划线、连字符且扩展名为 .cypher 或 .dump",
            status=400,
        )
    directory = _bucket_dir(bucket)
    removed = _remove_file_and_sha(directory, filename)
    if not removed:
        raise GatewayError(f"备份文件不存在：{bucket}/{filename}", status=404)

    audit().record(
        "backup.delete",
        actor=actor,
        label="Backup",
        entity_id=filename,
        key=f"{bucket}/{filename}",
        after={"deleted": True, "bucket": bucket, "name": filename},
    )
    return {"deleted": True, "bucket": bucket, "name": filename}
