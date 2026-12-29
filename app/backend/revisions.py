"""Section 正文修订备份：appdata/revisions/<section_id>/<UTC时间>.md（每节保留 50 份）。"""
import os
import re
from datetime import datetime, timezone

from . import config

KEEP = 50
_NAME_RE = re.compile(r"^[A-Za-z0-9_.:\-\u3400-\u9fff]{1,160}$")


def _base() -> str:
    return os.path.join(config.load().appdata_dir, "revisions")


def _dir(section_id: str) -> str:
    value = section_id or ""
    if not _NAME_RE.match(value) or ".." in value:
        raise ValueError("非法 Section id")
    return os.path.join(_base(), value)


def _prune(directory: str) -> None:
    names = sorted(name for name in os.listdir(directory) if name.endswith(".md"))
    for stale in names[:-KEEP]:
        try:
            os.remove(os.path.join(directory, stale))
        except OSError:
            pass


def save_revision(section_id: str, text: str) -> str:
    """把旧正文写成新修订文件（文件名 = UTC 时间），返回文件名。"""
    directory = _dir(section_id)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    name = f"{stamp}.md"
    target = os.path.join(directory, name)
    temp = target + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(text or "")
    os.replace(temp, target)
    _prune(directory)
    return name


_REVISION_FILE_RE = re.compile(r"^[A-Za-z0-9_.:\-\u3400-\u9fff]{1,160}\.md$")


def _revision_path(section_id: str, name: str) -> str:
    """校验修订文件名并把路径锁死在 revisions/<section_id>/ 下（防路径穿越）。"""
    value = name or ""
    if not _REVISION_FILE_RE.match(value) or ".." in value or "/" in value or "\\" in value:
        raise ValueError("非法修订文件名")
    directory = _dir(section_id)
    base = os.path.realpath(_base())
    target = os.path.realpath(os.path.join(directory, value))
    if os.path.dirname(target) != os.path.realpath(directory) or os.path.commonpath([base, target]) != base:
        raise ValueError("非法修订文件路径")
    return target


def revision_info(section_id: str, name: str) -> dict:
    """单个修订的元信息（name/size/created_at）；文件不存在抛 FileNotFoundError。"""
    target = _revision_path(section_id, name)
    if not os.path.isfile(target):
        raise FileNotFoundError("修订不存在")
    try:
        stat = os.stat(target)
    except OSError as exc:
        raise OSError("读取修订元信息失败") from exc
    return {
        "name": os.path.basename(target),
        "size": stat.st_size,
        "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
    }


def read_revision(section_id: str, name: str) -> str:
    """读取单个修订文本；只允许读取 revisions/<section_id>/ 下已存在的 .md 文件。"""
    target = _revision_path(section_id, name)
    if not os.path.isfile(target):
        raise FileNotFoundError("修订不存在")
    try:
        with open(target, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as exc:
        raise OSError("读取修订失败") from exc


def list_revisions(section_id: str, limit: int = 50) -> list[dict]:
    """最新的在前；文件创建时间取 mtime（UTC ISO）。"""
    directory = _dir(section_id)
    if not os.path.isdir(directory):
        return []
    names = sorted(
        (name for name in os.listdir(directory) if name.endswith(".md")),
        reverse=True,
    )[: max(1, min(limit, KEEP))]
    items = []
    for name in names:
        try:
            stat = os.stat(os.path.join(directory, name))
        except OSError:
            continue
        items.append(
            {
                "name": name,
                "size": stat.st_size,
                "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
            }
        )
    return items
