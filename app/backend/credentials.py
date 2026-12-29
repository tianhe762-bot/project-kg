"""工作台登录凭据：账号 + 密码（scrypt 哈希），持久化在 appdata/credentials.json。

- 首次启动/首次登录时用 .env 的 WEB_USERNAME/WEB_PASSWORD 初始化（不保存明文）。
- 通过 Web「修改密码」后写入哈希并递增 ver；ver 变化会让所有旧会话 Cookie 失效。
- 文件权限 600，位于挂载的 appdata，随备份同步。
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

from . import config

_lock = threading.RLock()
MIN_PASSWORD_LEN = 8


def _path() -> str:
    return os.path.join(config.load().appdata_dir, "credentials.json")


def _hash(password: str, salt_hex: str) -> str:
    return hashlib.scrypt(
        (password or "").encode("utf-8"),
        salt=bytes.fromhex(salt_hex),
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    ).hex()


def _read() -> dict | None:
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None


def _write(data: dict) -> None:
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _load_or_init() -> dict:
    with _lock:
        data = _read()
        if data and data.get("salt") and data.get("hash") and data.get("username"):
            return data
        cfg = config.load()
        salt = secrets.token_hex(16)
        data = {
            "username": (cfg.web_username or "admin").strip(),
            "salt": salt,
            "hash": _hash(cfg.web_password, salt),
            "ver": 1,
            "updated_at": int(time.time()),
        }
        _write(data)
        return data


def verify(username: str, password: str) -> bool:
    data = _load_or_init()
    want = str(data.get("username") or "")
    got = (username or "").strip()
    user_ok = hmac.compare_digest(got.encode("utf-8"), want.encode("utf-8"))
    hash_ok = hmac.compare_digest(
        _hash(password or "", str(data["salt"])).encode("utf-8"),
        str(data["hash"]).encode("utf-8"),
    )
    return bool(user_ok and hash_ok)


def current_username() -> str:
    return str(_load_or_init().get("username") or "admin")


def current_version() -> int:
    try:
        return int(_load_or_init().get("ver") or 1)
    except (TypeError, ValueError):
        return 1


def change_password(old_password: str, new_password: str) -> tuple[bool, str]:
    if len(new_password or "") < MIN_PASSWORD_LEN:
        return False, f"新密码至少 {MIN_PASSWORD_LEN} 位"
    if new_password == old_password:
        return False, "新密码不能与旧密码相同"
    with _lock:
        data = _load_or_init()
        if not verify(data["username"], old_password):
            return False, "旧密码不正确"
        salt = secrets.token_hex(16)
        data.update(
            {
                "salt": salt,
                "hash": _hash(new_password, salt),
                "ver": current_version() + 1,
                "updated_at": int(time.time()),
            }
        )
        _write(data)
        return True, ""
