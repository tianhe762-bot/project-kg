"""存活与连图检查。

- GET /healthz  ：公开、无数据，仅给容器 healthcheck 用；
- GET /api/health：需登录；返回 {status, neo4j:"ok", version, time}（与前端契约一致）。
"""
from datetime import datetime, timezone

from fastapi import APIRouter

from .. import db

router = APIRouter()


@router.get("/healthz")
def healthz():
    return {"status": "ok"}


@router.get("/api/health")
def api_health():
    detail = db.health()
    return {
        "status": "ok",
        "time": datetime.now(timezone.utc).isoformat(),
        "neo4j": "ok" if detail.get("ok") else "error",
        "version": detail.get("version"),
    }
