"""鉴权：账号+密码（credentials 模块校验）+ itsdangerous 签名 Cookie + 登录限速 + 退出吊销。

- Cookie 无状态签名；登出时把 jti 追加到 appdata/revoked_sessions.txt，进程重启后仍有效。
- Cookie 内含 ver；修改密码会递增 ver，旧会话全部失效。
- Cookie 的 Secure 属性由 WEB_COOKIE_SECURE 控制（局域网 HTTP 默认 false）。
"""
import hmac
import os
import threading
import time
import uuid
from collections import defaultdict, deque

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from . import config, credentials

_serializer: URLSafeTimedSerializer | None = None
_attempts: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()
_revoked: set[str] | None = None
WINDOW_SECONDS = 300
MAX_FAILS = 5
REVOKED_FILE = "revoked_sessions.txt"


def settings() -> config.Settings:
    return config.load()


def _s() -> URLSafeTimedSerializer:
    global _serializer
    if _serializer is None:
        _serializer = URLSafeTimedSerializer(settings().session_secret, salt="kg-web-session")
    return _serializer


def _revoked_file() -> str:
    return os.path.join(settings().appdata_dir, REVOKED_FILE)


def _load_revoked() -> set[str]:
    global _revoked
    if _revoked is not None:
        return _revoked
    values: set[str] = set()
    cutoff = time.time() - settings().cookie_days * 86400
    try:
        with open(_revoked_file(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                jti, _, ts = line.partition("\t")
                try:
                    if int(ts or "0") < cutoff:
                        continue
                except ValueError:
                    pass
                values.add(jti)
    except FileNotFoundError:
        pass
    _revoked = values
    return values


def _append_revoked(jti: str) -> None:
    values = _load_revoked()
    with _lock:
        if jti in values:
            return
        values.add(jti)
        path = _revoked_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{jti}\t{int(time.time())}\n")


def verify_credentials(username: str, password: str) -> bool:
    return credentials.verify(username, password)


def issue_token() -> str:
    return _s().dumps({"auth": True, "jti": uuid.uuid4().hex, "ver": credentials.current_version()})


def _payload(token: str, check_age: bool = True) -> dict | None:
    try:
        if check_age:
            return _s().loads(token, max_age=settings().cookie_days * 86400)
        return _s().loads(token)
    except (BadSignature, SignatureExpired, Exception):
        return None


def valid_token(token: str | None) -> bool:
    if not token:
        return False
    data = _payload(token)
    if not data or not data.get("auth"):
        return False
    try:
        if int(data.get("ver") or 0) != credentials.current_version():
            return False
    except (TypeError, ValueError):
        return False
    jti = data.get("jti")
    if jti and jti in _load_revoked():
        return False
    return True


def revoke_token(token: str | None) -> None:
    if not token:
        return
    data = _payload(token, check_age=False)
    if data and data.get("jti"):
        _append_revoked(str(data["jti"]))


def client_key(host: str | None) -> str:
    return host or "unknown"


def allow_attempt(key: str) -> bool:
    now = time.time()
    with _lock:
        q = _attempts[key]
        while q and now - q[0] > WINDOW_SECONDS:
            q.popleft()
        return len(q) < MAX_FAILS


def record_fail(key: str) -> None:
    with _lock:
        _attempts[key].append(time.time())


def clear_attempts(key: str) -> None:
    with _lock:
        _attempts.pop(key, None)
