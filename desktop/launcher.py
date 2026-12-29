"""Project-KG Windows / Desktop 单文件免依赖启动器（内置 SQLite + FTS5 + Vue 3 前端）。"""
from __future__ import annotations

import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def _data_root() -> Path:
    if os.environ.get("KG_DATA_DIR"):
        return Path(os.environ["KG_DATA_DIR"]).resolve()
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # 支持绿色便携模式：若 exe 同目录存在 portable.flag，则数据放在同目录 data/
        if (exe_dir / "portable.flag").exists():
            return exe_dir / "data"
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "Project-KG"
    return Path.home() / ".project-kg"


def _load_or_init_desktop_secrets(appdata_dir: Path) -> dict:
    cfg_file = appdata_dir / "desktop_config.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("session_secret"):
                return data
        except Exception:
            pass
    data = {
        "username": "admin",
        "initial_password": "admin123456",
        "session_secret": secrets.token_hex(32),
        "write_token": secrets.token_hex(32),
    }
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def _pick_port(preferred: int = 18080) -> int:
    for port in range(preferred, preferred + 100):
        # 先探测是否已有其他服务在监听（防止 Windows 双栈/复用导致 bind 误判）
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.15)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred


def _open_browser_when_ready(url: str) -> None:
    for _ in range(40):
        try:
            with urllib.request.urlopen(url + "/healthz", timeout=1) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.25)


def main() -> None:
    base = _base_dir()
    data_root = _data_root()
    appdata = data_root / "appdata"
    uploads = data_root / "uploads"
    backups = data_root / "backups"
    attachments = data_root / "attachments"
    for p in (appdata, uploads, backups, attachments):
        p.mkdir(parents=True, exist_ok=True)

    sec = _load_or_init_desktop_secrets(appdata)
    static_dir = base / "static"
    if not static_dir.is_dir():
        static_dir = base / "app" / "web" / "dist"

    os.environ.setdefault("WEB_USERNAME", sec["username"])
    os.environ.setdefault("WEB_PASSWORD", sec["initial_password"])
    os.environ.setdefault("WEB_SESSION_SECRET", sec["session_secret"])
    os.environ.setdefault("KG_WRITE_TOKEN", sec["write_token"])
    os.environ.setdefault("APPDATA_DIR", str(appdata))
    os.environ.setdefault("UPLOADS_DIR", str(uploads))
    os.environ.setdefault("BACKUPS_DIR", str(backups))
    os.environ.setdefault("ATTACHMENTS_DIR", str(attachments))
    os.environ.setdefault("STATIC_DIR", str(static_dir))
    os.environ.setdefault("KG_DB_PATH", str(appdata / "kg.db"))
    os.environ.setdefault("KG_AUTO_INIT", "true")
    os.environ.setdefault("MCP_ENABLED", "true")
    os.environ.setdefault("MCP_ALLOW_WRITE", "true")

    if str(base / "app") not in sys.path:
        sys.path.insert(0, str(base / "app"))

    port = _pick_port(int(os.environ.get("WEB_PORT", "18080")))
    url = f"http://127.0.0.1:{port}"

    print("=" * 56)
    print("  Project-KG v3.0 Desktop (SQLite + FTS5 Embedded)")
    print(f"  Web UI   : {url}")
    print(f"  MCP URL  : {url}/mcp/")
    print(f"  Data Dir : {data_root}")
    print(f"  Default  : {sec['username']} / {sec['initial_password']} (登录后请在右上角修改)")
    print("  Press Ctrl+C or close this window to stop.")
    print("=" * 56)

    threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()

    import uvicorn
    from backend.main import app as fastapi_app

    uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
