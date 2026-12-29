"""project-kg 工作台 · FastAPI 入口（Phase 2 M2：鉴权 + CSRF + v2 读写 API + 静态托管）。

v1 读/写路由（/api/overview、/api/nodes、/api/search、/api/relations、/api/sections、
/api/upload、/api/assets/*）已随 M2 下线，业务读写统一走 /api/v2；本文件只保留
鉴权、健康检查、静态资源（/uploads 历史图片、SPA）与 v2 挂载。
"""
import hmac
import mimetypes
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import bootstrap
from . import config as config_module
from . import mcp_server
from .auth import valid_token
from .routers import auth as auth_router
from .routers import health as health_router
from .v2 import router as v2_router
from .v2.audit import current_request_id, reset_request_id, set_request_id
from .v2.errors import enrich_error_payload
from .v2.gate import GATE

settings = config_module.load()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """v3.0 启动期门禁：校验 (:SchemaMeta {id:'schema'}).version == SCHEMA_VERSION。

    同步 Neo4j 驱动放线程池，避免阻塞事件循环；库不可用/版本不符不阻断进程启动，
    只把门禁标为未就绪：写接口 503，读接口降级可用（见 schema_gate_middleware）。
    """
    await bootstrap.ensure_initialized()
    await GATE.check()
    yield


app = FastAPI(title="知识图谱", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)

PUBLIC_PATHS = {"/", "/login", "/favicon.ico", "/healthz"}
PUBLIC_PREFIXES = ("/assets/",)
# M3：写请求必须带该头（CSRF 防护，防止跨站表单直接提交）
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "kg-web"


def _is_public(path: str, method: str) -> bool:
    if path in PUBLIC_PATHS:
        return True
    if path.startswith(PUBLIC_PREFIXES):
        return True
    if path == "/api/auth/login" and method == "POST":
        return True
    return False


def _needs_csrf(path: str, method: str) -> bool:
    """GET 放行；登录接口公开不需要头；其余 /api/* 写请求必须带头。"""
    return method in WRITE_METHODS and path.startswith("/api/") and not _is_public(path, method)


def _bearer_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return ""
    return auth[7:].strip()


def _valid_bearer(token: str) -> bool:
    expected = os.environ.get("KG_WRITE_TOKEN", "")
    return bool(expected) and bool(token) and hmac.compare_digest(token.encode(), expected.encode())


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if _is_public(path, request.method):
        return await call_next(request)
    # 内置知识图谱 MCP：跳过 Cookie/CSRF，强制校验 Bearer 令牌与总开关
    if path == "/mcp" or path == "/mcp/":
        bearer = _bearer_token(request)
        if not _valid_bearer(bearer):
            return JSONResponse(
                {"detail": "缺少或非法的知识图谱访问令牌（请带 Authorization: Bearer <token>）"},
                status_code=401,
            )
        if not mcp_server.get_mcp_config()["enabled"]:
            return JSONResponse(
                {"detail": "知识图谱 MCP 服务已关闭，请在管理页开启"},
                status_code=503,
            )
        return await call_next(request)
    # 本机桌面单人模式（仅监听 127.0.0.1 时开启）：免登录直进仪表盘（/mcp/ 仍强制校验 Bearer）
    if settings.desktop_auto_login:
        return await call_next(request)
    # 本机 AI/CLI：/api/v2/* 用 Bearer 令牌，跳过 Cookie/CSRF；actor 由调用方传入
    if path.startswith("/api/v2/"):
        bearer = _bearer_token(request)
        if bearer:
            if not _valid_bearer(bearer):
                return JSONResponse({"detail": "非法写库令牌"}, status_code=401)
            return await call_next(request)
    token = request.cookies.get(settings.cookie_name)
    if not valid_token(token):
        if path == "/api" or path.startswith("/api/") or path.startswith("/uploads/"):
            return JSONResponse({"detail": "未登录"}, status_code=401)
        return RedirectResponse("/login", status_code=302)
    if _needs_csrf(path, request.method) and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        return JSONResponse(
            {"detail": "缺少 CSRF 头（写请求需带 X-Requested-With: kg-web）"},
            status_code=403,
        )
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """M4：每个请求生成/透传 request_id，写入 audit（contextvar），并在响应头回显。"""
    incoming = request.headers.get("x-request-id", "").strip()
    token = set_request_id(incoming or uuid.uuid4().hex)
    try:
        response = await call_next(request)
        response.headers.setdefault("X-Request-Id", current_request_id())
        return response
    finally:
        reset_request_id(token)


@app.middleware("http")
async def schema_gate_middleware(request: Request, call_next):
    """v3.0 门禁（docs/11 3.6）：

    - schema 版本不符 / 库不可用：写接口（POST/PUT/PATCH/DELETE）返回 503；
    - 读接口放行（200），响应带 X-KG-Schema-Degraded: 1 标记，/stats 的 degraded 字段同源；
    - 非 /api/v2/* 请求不受影响（/healthz、登录、静态资源照常）。
    """
    if not request.url.path.startswith("/api/v2/"):
        return await call_next(request)
    if not GATE.ready:
        await GATE.ensure_ready()
    if request.method in WRITE_METHODS and not GATE.ready:
        snapshot = GATE.snapshot()
        payload = enrich_error_payload(503, GATE.write_block_reason(), code="schema_gate")
        payload.update({
            "expected": snapshot["expected"],
            "actual": snapshot["actual"],
        })
        return JSONResponse(payload, status_code=503)
    response = await call_next(request)
    if not GATE.ready:
        response.headers.setdefault("X-KG-Schema-Degraded", "1")
    return response


app.include_router(auth_router.router, prefix="/api/auth", tags=["auth"])
app.include_router(health_router.router)
app.include_router(mcp_server.router, tags=["mcp"])
# 业务读写统一挂载在 /api/v2
app.include_router(v2_router.router, prefix="/api/v2", tags=["v2"])


@app.api_route("/api", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def api_not_found(rest: str = ""):
    """v1 路由已下线：未匹配的 /api/* 统一 404（避免 POST 被 405 或 SPA fallback 干扰）。"""
    return JSONResponse({"detail": "该 API 不存在或已下线，请使用 /api/v2/*"}, status_code=404)


_assets_dir = Path(settings.static_dir) / "assets"
if _assets_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=_assets_dir), name="assets")


@app.get("/favicon.ico")
def favicon():
    return JSONResponse(status_code=204, content=None)


def _index() -> FileResponse:
    path = Path(settings.static_dir) / "index.html"
    if not path.is_file():
        raise HTTPException(status_code=500, detail="前端未构建（缺少 /app/static/index.html）")
    return FileResponse(path)


@app.get("/")
@app.get("/login")
def index():
    return _index()


_CHUNK = 1024 * 1024


def _parse_range(header: str, size: int):
    """解析单区间 Range：返回 (start,end)；None 表示按整体返回；'invalid' 表示 416。"""
    if not header or not header.lower().startswith("bytes=") or size <= 0:
        return None
    spec = header[6:].strip()
    if "," in spec:  # 多区间不支持，退化为整体 200
        return None
    start_text, _, end_text = spec.partition("-")
    try:
        if start_text == "":
            suffix = int(end_text)
            if suffix <= 0:
                return "invalid"
            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else size - 1
    except ValueError:
        return "invalid"
    if start < 0 or start >= size or start > end:
        return "invalid"
    return start, min(end, size - 1)


def _iter_file(path: Path, start: int, length: int):
    with open(path, "rb") as handle:
        handle.seek(start)
        remaining = length
        while remaining > 0:
            chunk = handle.read(min(_CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@app.get("/uploads/{file_path:path}")
def serve_upload(file_path: str, request: Request):
    """上传文件：需登录、防路径穿越；视频支持 HTTP Range（可拖动进度条）。"""
    base = Path(settings.uploads_dir).resolve()
    target = (base / file_path).resolve()
    if target != base and base not in target.parents:
        raise HTTPException(status_code=404, detail="not found")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="not found")
    media_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
    size = target.stat().st_size
    range_header = request.headers.get("range")
    if range_header and media_type.startswith("video/"):
        parsed = _parse_range(range_header, size)
        if parsed == "invalid":
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        if parsed is not None:
            start, end = parsed
            length = end - start + 1
            return StreamingResponse(
                _iter_file(target, start, length),
                status_code=206,
                media_type=media_type,
                headers={
                    "Content-Range": f"bytes {start}-{end}/{size}",
                    "Content-Length": str(length),
                    "Accept-Ranges": "bytes",
                },
            )
    extra = {"Accept-Ranges": "bytes"} if media_type.startswith("video/") else None
    return FileResponse(target, media_type=media_type, headers=extra)


@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    """SPA fallback（vue-router history 模式）：/api、/uploads、/assets 不吞。

    - /assets/* 未命中 → 404（静态资源缺失必须显式失败，不能返回 index.html）；
    - 其余 GET（非 /api、非 /uploads、非 /assets）返回 static/index.html；
    - /login /healthz 已有显式路由，优先命中。
    """
    if full_path in ("mcp", "mcp/") or full_path.startswith(("api/", "uploads/", "assets/", "mcp/")):
        raise HTTPException(status_code=404, detail="not found")
    return _index()
