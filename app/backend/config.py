"""运行配置：全部来自环境变量（.env / Docker / 桌面启动器）。"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _bool(raw: str | None, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _int(raw: str | None, default: int) -> int:
    try:
        return int(raw) if raw not in (None, "") else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    db_path: str
    web_username: str
    web_password: str
    session_secret: str
    cookie_name: str
    cookie_days: int
    cookie_secure: bool
    uploads_dir: str
    appdata_dir: str
    static_dir: str
    upload_max_image_mb: int
    upload_max_video_mb: int
    backup_include_videos: bool
    backups_dir: str = "/app/backups"
    mcp_enabled: bool = True
    mcp_allow_write: bool = True
    auto_init: bool = True
    desktop_auto_login: bool = False


def load() -> Settings:
    web_password = os.environ.get("WEB_PASSWORD", "")
    session_secret = os.environ.get("WEB_SESSION_SECRET", "")
    if not web_password or not session_secret:
        raise RuntimeError("缺少 WEB_PASSWORD 或 WEB_SESSION_SECRET 环境变量")
    appdata_dir = os.environ.get("APPDATA_DIR", "/app/appdata")
    db_path = os.environ.get("KG_DB_PATH", os.path.join(appdata_dir, "kg.db"))
    return Settings(
        db_path=db_path,
        web_username=os.environ.get("WEB_USERNAME", "admin"),
        web_password=web_password,
        session_secret=session_secret,
        cookie_name=os.environ.get("WEB_COOKIE_NAME", "kg_session"),
        cookie_days=_int(os.environ.get("WEB_COOKIE_DAYS"), 30),
        cookie_secure=_bool(os.environ.get("WEB_COOKIE_SECURE"), False),
        uploads_dir=os.environ.get("UPLOADS_DIR", "/app/uploads"),
        appdata_dir=appdata_dir,
        static_dir=os.environ.get("STATIC_DIR", "/app/static"),
        upload_max_image_mb=_int(os.environ.get("UPLOAD_MAX_IMAGE_MB"), 20),
        upload_max_video_mb=_int(os.environ.get("UPLOAD_MAX_VIDEO_MB"), 1024),
        backup_include_videos=_bool(os.environ.get("BACKUP_INCLUDE_VIDEOS"), False),
        backups_dir=os.environ.get("BACKUPS_DIR", "/app/backups"),
        mcp_enabled=_bool(os.environ.get("MCP_ENABLED"), True),
        mcp_allow_write=_bool(os.environ.get("MCP_ALLOW_WRITE"), True),
        auto_init=_bool(os.environ.get("KG_AUTO_INIT"), True),
        desktop_auto_login=_bool(os.environ.get("KG_DESKTOP_AUTO_LOGIN"), False),
    )
