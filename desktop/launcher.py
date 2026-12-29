"""Project-KG Windows 原生桌面窗口应用入口（免登录直进 + 单实例互斥 + 无黑框 + 内置 SQLite/FTS5）。"""
from __future__ import annotations

import ctypes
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

MUTEX_NAME = "ProjectKG_SingleInstance"


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _data_root() -> Path:
    if os.environ.get("KG_DATA_DIR"):
        return Path(os.environ["KG_DATA_DIR"]).resolve()
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable.flag").exists():
            return exe_dir / "data"
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "Project-KG"
    return Path.home() / ".project-kg"


def _acquire_single_instance_mutex():
    """Windows 单实例互斥量（同时供 Inno Setup 安装/卸载时检测运行中进程）。"""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        last_err = kernel32.GetLastError()
        if last_err == 183:  # ERROR_ALREADY_EXISTS
            # 已有实例运行：前置已有窗口并退出
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Project-KG · 知识图谱工作台")
            if hwnd:
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            sys.exit(0)
        return handle
    except Exception:
        return None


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


def _wait_ready(url: str, timeout_sec: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/healthz", timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.12)
    return False


def main() -> None:
    _mutex = _acquire_single_instance_mutex()  # 保持句柄存活至进程退出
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
    os.environ.setdefault("KG_DESKTOP_AUTO_LOGIN", "true")
    os.environ.setdefault("MCP_ENABLED", "true")
    os.environ.setdefault("MCP_ALLOW_WRITE", "true")

    if str(base / "app") not in sys.path:
        sys.path.insert(0, str(base / "app"))

    port = _pick_port(int(os.environ.get("WEB_PORT", "18080")))
    url = f"http://127.0.0.1:{port}"

    import uvicorn
    from backend.main import app as fastapi_app

    config = uvicorn.Config(fastapi_app, host="127.0.0.1", port=port, log_config=None)
    server = uvicorn.Server(config)

    srv_thread = threading.Thread(target=server.run, daemon=True)
    srv_thread.start()
    _wait_ready(url)

    try:
        import webview

        webview.create_window(
            "Project-KG · 知识图谱工作台",
            url,
            width=1380,
            height=880,
            min_size=(1024, 680),
            text_select=True,
        )
        webview.start(private_mode=False)
    except Exception:
        webbrowser.open(url)
        try:
            while srv_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    finally:
        server.should_exit = True
        srv_thread.join(timeout=3)
        del _mutex


if __name__ == "__main__":
    main()
