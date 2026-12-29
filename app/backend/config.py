"""运行配置：全部来自环境变量（.env -> compose -> 容器）。"""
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
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    neo4j_database: str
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
    auto_init: bool = False


def load() -> Settings:
    web_password = os.environ.get("WEB_PASSWORD", "")
    session_secret = os.environ.get("WEB_SESSION_SECRET", "")
    if not web_password or not session_secret:
        raise RuntimeError("缺少 WEB_PASSWORD 或 WEB_SESSION_SECRET 环境变量")
    return Settings(
        neo4j_uri=os.environ.get("NEO4J_URI", "bolt://neo4j:7687"),
        neo4j_user=os.environ.get("NEO4J_USER", "neo4j"),
        neo4j_password=os.environ.get("NEO4J_PASSWORD", ""),
        neo4j_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
        web_username=os.environ.get("WEB_USERNAME", "admin"),
        web_password=web_password,
        session_secret=session_secret,
        cookie_name=os.environ.get("WEB_COOKIE_NAME", "kg_session"),
        cookie_days=_int(os.environ.get("WEB_COOKIE_DAYS"), 30),
        cookie_secure=_bool(os.environ.get("WEB_COOKIE_SECURE"), False),
        uploads_dir=os.environ.get("UPLOADS_DIR", "/app/uploads"),
        appdata_dir=os.environ.get("APPDATA_DIR", "/app/appdata"),
        static_dir=os.environ.get("STATIC_DIR", "/app/static"),
        upload_max_image_mb=_int(os.environ.get("UPLOAD_MAX_IMAGE_MB"), 20),
        upload_max_video_mb=_int(os.environ.get("UPLOAD_MAX_VIDEO_MB"), 1024),
        backup_include_videos=_bool(os.environ.get("BACKUP_INCLUDE_VIDEOS"), False),
        backups_dir=os.environ.get("BACKUPS_DIR", "/app/backups"),
        mcp_enabled=_bool(os.environ.get("MCP_ENABLED"), True),
        mcp_allow_write=_bool(os.environ.get("MCP_ALLOW_WRITE"), True),
        auto_init=_bool(os.environ.get("KG_AUTO_INIT"), False),
    )
