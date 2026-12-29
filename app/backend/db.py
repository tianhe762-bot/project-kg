"""Neo4j 驱动（懒加载，单例）。"""
from functools import lru_cache

from neo4j import Driver, GraphDatabase

from . import config


@lru_cache(maxsize=1)
def settings() -> config.Settings:
    return config.load()


@lru_cache(maxsize=1)
def driver() -> Driver:
    s = settings()
    # 关闭 UNRECOGNIZED 通知（如 deleted_at 属性不存在的告警），避免查询日志刷屏；
    # 真实错误仍以异常返回，不受影响。
    d = GraphDatabase.driver(
        s.neo4j_uri,
        auth=(s.neo4j_user, s.neo4j_password),
        notifications_min_severity="OFF",
    )
    d.verify_connectivity()
    return d


def health() -> dict:
    s = settings()
    with driver().session(database=s.neo4j_database) as session:
        rec = session.run("RETURN 1 AS ok").single()
        version = None
        try:
            v = session.run(
                "CALL dbms.components() YIELD versions, edition RETURN versions[0] AS v, edition"
            ).single()
            if v:
                version = f"{v['v']} ({v['edition']})"
        except Exception:  # noqa: BLE001 - 版本查询失败不影响健康判定
            pass
    return {"ok": bool(rec and rec["ok"] == 1), "version": version}
