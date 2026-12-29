# Windows 单机版（.exe）架构设计（路线 A：内置嵌入式存储）

## 目标

让 Windows 用户**双击 `Project-KG.exe` 即可运行**，无需安装 Docker、Java 或 Neo4j，完整保留 Web 工作台、星图可视化、全文搜索、回收站与内置 MCP 能力。

## 架构分层

```text
Project-KG.exe (PyInstaller)
 ├── desktop/launcher.py      # 端口探测 + 自动初始化数据目录 + 启动 Uvicorn + 打开窗口/浏览器
 ├── static/                  # Vue 3 + Vite 生产静态资源
 └── backend/
      ├── v2/router.py        # REST API（保持契约不变）
      ├── mcp_server.py       # 内置 MCP（保持契约不变）
      └── store/
           ├── base.py        # GraphStore 抽象协议
           ├── neo4j_store.py # Docker / 服务器模式（KG_STORAGE=neo4j）
           └── sqlite_store.py# Windows 单机模式（KG_STORAGE=sqlite，零外部依赖）
```

## 数据目录规范（Windows）

默认存放于 `%LOCALAPPDATA%\Project-KG\`：
- `kg.db`：SQLite 主库（WAL 模式 + FTS5 全文检索表）
- `appdata/`：凭证、审计日志、备份配置
- `backups/`：一键导出 `.json` / `.db` 备份
- `uploads/`：本地上传图片与附件

## SQLite 核心表设计

- `entities (id TEXT PK, key TEXT UNIQUE, label TEXT, name TEXT, status TEXT, rank INT, summary TEXT, props_json TEXT, deleted_at TEXT, created_at TEXT, updated_at TEXT)`
- `relations (id TEXT PK, type TEXT, from_id TEXT, to_id TEXT, props_json TEXT, created_at TEXT, updated_at TEXT)`
- `entities_fts`（FTS5 虚表，覆盖 `name / key / summary / aliases / notes`，支持中英文检索）
- `documents` / `sections`：文档中心与正文版本

## 落地里程碑

1. **M1 存储抽象**：将 `backend/v2/service.py`、`read.py`、`search.py`、`stats.py` 收拢到 `GraphStore` 接口，`Neo4jStore` 全量回归通过。
2. **M2 SQLite 嵌入式实现**：实现 `SQLiteStore`（实体 CRUD、ORBITS/DEPENDS_ON/AFFECTS 校验、1~3 跳/全量 BFS 子图查询、FTS5 搜索、统计与回收站）。
3. **M3 桌面打包与自动发版**：编写 `desktop/launcher.py`（支持 `pywebview` 或系统默认浏览器）+ `.github/workflows/windows-exe.yml`（`windows-latest` + PyInstaller），打 tag 自动上传 `Project-KG-windows-x64.zip` 至 GitHub Releases。
