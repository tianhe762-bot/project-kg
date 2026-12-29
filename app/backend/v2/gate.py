"""SchemaGate —— 数据库版本门禁。

设计：
- FastAPI lifespan 启动时读取 (:SchemaMeta {id:'schema'}).version，要求等于注册表 SCHEMA_VERSION；
- Neo4j 同步驱动在 async 上下文中必须用 await asyncio.to_thread(...) 包裹，禁止阻塞事件循环；
- 版本不符 / SchemaMeta 缺失 / 库不可用：写接口（POST/PUT/PATCH/DELETE /api/v2/* 及 MCP 写工具）返回 503；
  读接口放行（200），由 main.py 中间件加 X-KG-Schema-Degraded: 1 响应头，/stats 带 degraded 字段；
- 门禁在就绪状态下零成本放行；未就绪状态下按防抖间隔自动重检数据库，灌入快照或迁移完成后无需重启即可自动恢复。
"""
from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timezone

from .. import db
from .registry import SCHEMA_VERSION


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SchemaGate:
    """进程内数据版本门禁（线程安全快照，供中间件/路由/MCP 零成本读取，未就绪时防抖自动重检）。"""

    def __init__(self, expected: str | None = None):
        self.expected = expected or SCHEMA_VERSION
        self.ready = False
        self.actual: str | None = None
        self.error = ""
        self.checked_at: str | None = None
        self._last_check_mono: float = 0.0
        self._lock = threading.Lock()
        self._check_lock = threading.Lock()

    # -- 校验 ---------------------------------------------------------------
    def check_sync(self) -> dict:
        """同步驱动校验（只在 asyncio.to_thread / 启动线程里调用）。"""
        actual: str | None = None
        error = ""
        try:
            with db.driver().session(database=db.settings().neo4j_database) as sess:
                rec = sess.run(
                    "MATCH (m:SchemaMeta {id:'schema'}) RETURN m.version AS version LIMIT 1"
                ).single()
            actual = str(rec["version"]) if rec and rec["version"] is not None else None
        except Exception as exc:  # noqa: BLE001 - 库不可用不阻断进程启动，只降级
            error = str(exc)[:300]
        ready = (not error) and actual is not None and actual == self.expected
        if not error and actual is None:
            error = "缺少 (:SchemaMeta {id:'schema'}) 节点"
        with self._lock:
            self.actual = actual
            self.error = error
            self.ready = ready
            self.checked_at = _now_iso()
            self._last_check_mono = time.monotonic()
        return self.snapshot()

    async def check(self) -> dict:
        """lifespan 调用：同步驱动放线程池，避免阻塞事件循环。"""
        return await asyncio.to_thread(self.check_sync)

    def reset_debounce(self) -> None:
        """重置自动重检防抖计时（供显式刷新或单元测试使用）。"""
        with self._lock:
            self._last_check_mono = 0.0

    def _should_recheck(self, min_interval_sec: float) -> bool:
        with self._lock:
            if self.ready:
                return False
            interval = max(0.0, float(min_interval_sec))
            if self._last_check_mono > 0.0 and (time.monotonic() - self._last_check_mono) < interval:
                return False
            return True

    def ensure_ready_sync(self, min_interval_sec: float = 2.0) -> bool:
        """同步确认门禁就绪：已就绪时 0 成本返回 True；未就绪时按防抖间隔自动重检数据库。"""
        if self.ready:
            return True
        if not self._should_recheck(min_interval_sec):
            return self.ready
        with self._check_lock:
            if self.ready or not self._should_recheck(min_interval_sec):
                return self.ready
            self.check_sync()
            return self.ready

    async def ensure_ready(self, min_interval_sec: float = 2.0) -> bool:
        """异步确认门禁就绪：已就绪时 0 成本返回 True；未就绪时放线程池自动重检数据库。"""
        if self.ready:
            return True
        if not self._should_recheck(min_interval_sec):
            return self.ready
        return await asyncio.to_thread(self.ensure_ready_sync, min_interval_sec)

    # -- 查询 ---------------------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            return {
                "ready": self.ready,
                "expected": self.expected,
                "actual": self.actual,
                "error": self.error,
                "checked_at": self.checked_at,
            }

    def write_block_reason(self) -> str:
        snap = self.snapshot()
        actual = snap["actual"] if snap["actual"] is not None else "缺失"
        return (
            f"知识图谱数据版本未就绪（当前 {actual}，期望 {snap['expected']}）："
            "写入已暂停，读取降级可用。完成迁移或快照恢复后将自动重检放行。"
        )


# 进程级单例：main.py 的 lifespan / 中间件、/stats、内置 MCP 共用
GATE = SchemaGate()
