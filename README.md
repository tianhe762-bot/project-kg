# Project-KG

一个面向个人与小团队基础设施、项目资产与故障复盘的**私有知识图谱工作台**（Vue 3 + FastAPI + Neo4j + 内置 AI MCP）。

> **档案为主，图谱为辅，AI 可原生读写。**

---

## 核心特性

- **五级天体星图模型（Schema v4.0）**：`Core`(0级奇点) → `Server`(1级恒星) → `Project`(2级行星) → `Service`(3级卫星) → `Issue`(4级陨石)，通过单亲主干 `ORBITS` 与 `DEPENDS_ON` / `AFFECTS` 关系组织全站资产。
- **现代知识工作台**：
  - 仪表盘总览、五大项档案列表（页内快速筛选 / 状态筛选 / 排序 / 分页）、详情维基页（Markdown 摘要备注、别名、关系分组、局部子图）。
  - 支持网页端新建实体与「新建子节点」、新建前相似条目查重、全局 `Ctrl/Cmd + K` 快捷搜索与跳转。
  - 自研确定性「嵌套星系」自然星空图谱布局（AntV G6 v5），支持缩放分级标签 LOD、轨道圈渲染、深色/浅色主题切换。
- **内置 AI MCP 读写网关（`/mcp/`）**：支持 Streamable HTTP 协议，凭 `Bearer` 令牌直连 AI 助手读写图谱与审计落盘。
- **双路径备份与安全回收站**：支持定时/手动在线 Cypher 导出备份与 SHA-256 校验、软删除回收站与实体合并。
- **开箱即用**：内置空库自动初始化（`KG_AUTO_INIT=true`），一条 `docker compose up -d` 自动建索引、初始化中心根节点与 Schema 门禁。

---

## 快速开始（Linux / Docker）

### 1. 准备配置

```bash
git clone https://github.com/tianhe762-bot/project-kg.git
cd project-kg
cp .env.example .env
chmod 600 .env
```

编辑 `.env`，替换以下占位密码（建议用 `openssl rand -hex 24` 生成）：
- `NEO4J_PASSWORD`
- `WEB_PASSWORD`
- `WEB_SESSION_SECRET`
- `KG_WRITE_TOKEN`（如需开启 AI MCP / CLI 写库）

### 2. 启动服务

```bash
# 使用本地构建启动
docker compose up -d --build
```

启动完成后访问 `http://<your-host>:8080`，使用 `.env` 中配置的 `WEB_USERNAME`（默认 `admin`）与 `WEB_PASSWORD` 登录。

> 国内网络环境构建时，可在 `.env` 中追加：
> ```env
> NPM_REGISTRY=https://registry.npmmirror.com
> PIP_INDEX=https://mirrors.aliyun.com/pypi/simple
> ```

---

## 接入 AI MCP 服务

服务内置 Streamable HTTP MCP 端点：`http://<your-host>:8080/mcp/`，请求头携带：

```http
Authorization: Bearer <KG_WRITE_TOKEN>
```

可在「管理」页在线开启/关闭 MCP 总开关或切换为只读模式。

---

## 技术栈

| 层级 | 技术 |
| --- | --- |
| 前端 | Vue 3.5 + TypeScript + Vite 6 + Naive UI + AntV G6 v5 + Pinia |
| 后端 | Python 3.13 + FastAPI + Uvicorn + Neo4j Driver |
| 数据库 | Neo4j 5.26 Community + APOC（Docker 版） |
| 协议 | REST `/api/v2/*` + Streamable HTTP MCP `/mcp/` |

---

## 路线图（Roadmap）

- [x] Web 工作台 v2.8：列表筛选、新建实体/子节点、`Ctrl+K` 快捷搜索、图谱渲染优化
- [x] Docker 一键部署与空库自动初始化（Linux `amd64` / `arm64`）
- [x] GitHub Actions CI & GHCR 镜像自动构建
- [ ] **Windows 单机桌面版（`.exe`，免依赖 Neo4j）**：抽象后端 `GraphStore` 存储接口，提供内置 SQLite 嵌入式存储后端 + Windows 一键安装包

---

## License

[MIT](./LICENSE)
