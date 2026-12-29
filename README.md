<div align="center">

# Project-KG

**轻量级私有知识图谱工作台 · 专为个人与小团队基础设施、项目资产与故障复盘打造**

[![Release](https://img.shields.io/github/v/release/tianhe762-bot/project-kg?style=flat-square&color=blue)](https://github.com/tianhe762-bot/project-kg/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/tianhe762-bot/project-kg/ci.yml?style=flat-square&label=CI)](https://github.com/tianhe762-bot/project-kg/actions)
[![Docker](https://img.shields.io/badge/Docker-GHCR%20amd64%20%2F%20arm64-2496ED?style=flat-square&logo=docker&logoColor=white)](https://github.com/tianhe762-bot/project-kg/pkgs/container/project-kg)
[![Windows](https://img.shields.io/badge/Windows-Standalone%20EXE-0078D6?style=flat-square&logo=windows&logoColor=white)](https://github.com/tianhe762-bot/project-kg/releases/latest)
[![License](https://img.shields.io/github/license/tianhe762-bot/project-kg?style=flat-square)](./LICENSE)

**档案为主 · 图谱为辅 · 内置 SQLite/FTS5（~40 MB 内存） · 原生 AI MCP 读写网关**

</div>

---

## 为什么做 Project-KG？

通用树形笔记软件擅长记长文，但在管理**服务器、部署项目、运行服务与故障复盘**时，往往缺乏结构化状态一览、严格关系约束与自动拓扑视图；而传统图数据库（如 Neo4j）动辄占用 1.5–2 GB 内存与独立 JVM，对个人和小团队过于笨重。

**Project-KG v3.0** 将两者优势合一：
- **内置 SQLite (WAL) + FTS5 全文引擎**：单容器运行仅占 **~40 MB 内存**，**1 秒启动**，全库单个 `kg.db` 文件复制即备份。
- **双端开箱即用**：Linux 提供单容器 Docker 镜像（`amd64` / `arm64`），Windows 提供 **18 MB 免安装单文件 `.exe`**，双击即用。
- **AI 原生协作**：内置 Streamable HTTP **MCP 服务（`/mcp/`）**，让 Claude / Cursor / Antigravity 等 AI 助手直接按 Schema 读写你的资产图谱。

---

## 界面预览

### 1. 仪表盘总览
一眼掌握全局实体计数、离线服务器、未解决故障、状态分布条形图与备份健康状态。

![仪表盘总览](docs/screenshots/dashboard.png)

### 2. 五大项结构化档案列表
按类型提供专用字段列（IP、端口、所属宿主、状态徽标），支持**页内实时关键词筛选**、状态分组过滤、排序、分页以及**新建实体（自带相似条目防重提醒）**。

![结构化档案列表](docs/screenshots/entity-list.png)

### 3. 维基档案详情页
支持 Markdown 摘要与备注、别名增删、归属上级改挂、正/反向关系分组、一键「**+ 新建子节点**」与「**在图谱查看**」，内置局部关系子图。

![实体维基详情页](docs/screenshots/entity-detail.png)

### 4. 自研「嵌套星系」自然星空图谱
基于 AntV G6 v5 自研确定性 360° 嵌套星系布局算法，带虚线引力轨道圈、五级天体视觉阶梯、缩放分级标签 LOD、离线状态标识与未解决故障角标。

![全局星系图谱](docs/screenshots/graph-star.png)

### 5. 深色模式 & `Ctrl / Cmd + K` 全局快捷搜索
随时随地按下 `Ctrl + K`（macOS 为 `Cmd + K`）即时检索全库实体或快速跳转页面，支持键盘 `↑↓` 选择与回车直达。

![深色模式与全局快捷搜索](docs/screenshots/quick-search-dark.png)

---

## 核心功能详解

### 1. 五级天体星图数据模型（Schema v4.0）

严格的数据模型既保证人类浏览清晰，也防止 AI 写入脏数据：

| 星级 | 实体类型 | 中文名 | 典型用途 | 内置状态枚举 |
| :---: | --- | --- | --- | --- |
| **0级** | `Core` | 奇点 | 全局唯一中心根节点 | `active` |
| **1级** | `Server` | 服务器 | 物理机 / VPS / 边缘设备 / NAS | `online` / `offline` / `limited` / `archived` / `unknown` |
| **2级** | `Project` | 项目 | 业务系统 / 独立项目 / 运维专题 | `active` / `paused` / `planned` / `external` / `archived` |
| **3级** | `Service` | 服务 | 容器 / API / 数据库 / 网关进程 | `running` / `stopped` / `archived` / `unknown` |
| **4级** | `Issue` | 故障处理 | 故障记录 / 排障过程 / 解决方案 | `open` / `unfixed` / `workaround` / `fixed` / `wontfix` / `invalid` / `by_design` / `archived` |

**三种关系与内置防错约束**：
- **`ORBITS`（主干归属树）**：每个非奇点实体有且仅有 1 条归属上级，服务端强制校验**禁止成环**与**上级星级 ≤ 下级星级**。
- **`DEPENDS_ON`（横向依赖）**：表达服务/项目间的依赖关系，默认防环校验。
- **`AFFECTS`（故障影响）**：将故障关联到受影响的服务器、项目或服务，在图谱与详情页高亮预警。

### 2. 完整工作台操作闭环
- **新建与防重**：列表页支持新建对应类型实体；详情页支持「+ 新建子节点」自动带入当前节点为 `ORBITS` 上级；输入名称时实时调用 `/api/v2/entities/similar` 提示相似条目。
- **合并与安全回收站**：支持将重复实体原子合并（自动归并关系、别名与备注）；软删除进入回收站，支持一键恢复或二次确认永久清理；支持业务归档（含项目级联归档下属服务与故障）。
- **文档中心与版本历史**：支持多章节 Markdown 文档管理、乐观锁并发保护（`rev` / `source_hash`）与历史版本回溯。
- **SQLite 原生原子热备**：在「管理」页一键触发在线原子热备（输出 `.db` + `.sha256` 校验文件），支持自动滚动清理策略配置。

### 3. 内置 AI MCP 读写网关（`/mcp/`）

遵循 Streamable HTTP（JSON-RPC 2.0）协议，凭 `Authorization: Bearer <KG_WRITE_TOKEN>` 即可直连 AI 助手，且可在管理页一键切换总开关与只读/读写权限：

| 分类 | 内置 MCP 工具（共 19 个） |
| --- | --- |
| **只读检索（9）** | `overview`、`search`、`get_context`、`get_subtree`（递归星系子树）、`list_entities`（支持 `parent` 筛选）、`list_documents`、`get_document`、`health`、`describe_schema` |
| **写入治理（10）** | `upsert_entity`、`update_entity`（支持 `append_notes` 增量追加）、`relate`、`unrelate`、`archive_entity`、`restore_entity`、`merge_entities`、`create_section`、`update_section`、`backup_now` |

**MCP 客户端配置示例**：
```json
{
  "mcpServers": {
    "project-kg": {
      "url": "http://127.0.0.1:8080/mcp/",
      "headers": {
        "Authorization": "Bearer <YOUR_KG_WRITE_TOKEN>"
      }
    }
  }
}
```

---

## 快速开始

### 方式一：Windows 桌面安装版（推荐，支持自选目录与卸载向导）

1. 前往 [GitHub Releases](https://github.com/tianhe762-bot/project-kg/releases/latest) 下载 **`Project-KG-Setup-x64.exe`**（或绿色便携版 `Project-KG-portable-x64.zip`）。
2. 运行安装向导：默认安装至当前用户目录（免管理员 UAC 弹窗，也可自由改选 D 盘等任意目录），自动创建桌面快捷方式与卸载程序（`unins000.exe` / Windows 应用列表可一键卸载，卸载时询问是否保留个人知识库数据）。
3. 双击桌面 **`Project-KG`** 图标：**无黑色命令行框、免登录直接进入仪表盘**，关闭窗口自动退出后台服务。

### 方式二：Linux / Docker 单容器部署

```bash
git clone https://github.com/tianhe762-bot/project-kg.git
cd project-kg
cp .env.example .env
chmod 600 .env
```

编辑 `.env`，替换以下安全密钥（可用 `openssl rand -hex 24` 生成）：
- `WEB_PASSWORD`：Web 登录密码
- `WEB_SESSION_SECRET`：会话签名密钥
- `KG_WRITE_TOKEN`：AI MCP 与 CLI 写库令牌

启动单容器服务：
```bash
docker compose up -d
```

访问 `http://<your-host>:8080` 即可使用（首次启动自动初始化 Schema v4.0 与中心根节点）。

---

## 技术栈

| 层级 | 技术选型 |
| --- | --- |
| **前端** | Vue 3.5 + TypeScript + Vite 6 + Naive UI + AntV G6 v5 + Pinia + `md-editor-v3` |
| **后端** | Python 3.13 + FastAPI + Uvicorn + ItsDangerous |
| **存储引擎** | 内置 SQLite (WAL) + FTS5 全文检索（单文件 `kg.db`，0 外部依赖） |
| **分发方式** | Docker 多架构单容器（`amd64` / `arm64`） + PyInstaller Windows 单文件 `.exe` |

---

## License

[MIT](./LICENSE)
