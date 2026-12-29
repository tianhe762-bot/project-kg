# Project-KG v3.0

一个极轻量、高颜值的**私有知识图谱工作台**（Vue 3 + AntV G6 + FastAPI + 内置 SQLite/FTS5 + 原生 AI MCP）。

> **档案为主，图谱为辅，单容器 ~45 MB 内存，Windows 双击 `.exe` 即用。**

---

## 核心特性

- **极简架构、极低占用**：v3.0 内置 **SQLite (WAL) + FTS5 全文索引**，告别笨重的外部图数据库与 JVM；单容器内存仅 **~45 MB**，**1 秒启动**，单文件 `kg.db` 复制即备份。
- **五级天体星图模型（Schema v4.0）**：`Core`(0级奇点) → `Server`(1级恒星) → `Project`(2级行星) → `Service`(3级卫星) → `Issue`(4级陨石)，严格约束 `ORBITS` 单亲主干防环与 `DEPENDS_ON` / `AFFECTS` 关系网络。
- **直观高效的工作台 UI**：
  - 仪表盘总览、五大项结构化表格（页内筛选 / 状态徽标 / 排序 / 分页 / 新建实体 + 相似查重）。
  - 维基档案详情页（Markdown 备注、别名管理、正反向关系分组、一键「+ 新建子节点」与「在图谱查看」）。
  - 自研确定性「嵌套星系」自然星空图谱（AntV G6 v5），支持缩放分级标签 LOD、轨道圈渲染、深色/浅色主题。
  - 全局 **`Ctrl/Cmd + K`** 快捷搜索与页面跳转。
- **内置 AI MCP 读写网关（`/mcp/`）**：支持 Streamable HTTP（JSON-RPC 2.0），包含 19 个领域工具（含 `get_subtree` 子树递归、`append_notes` 增量追加备注、`backup_now` 在线原子热备等）。

---

## 快速开始

### 方式一：Windows 单机版（免安装、双击即用）

1. 前往 [GitHub Releases](https://github.com/tianhe762-bot/project-kg/releases) 下载 `Project-KG-windows-x64.zip` 并解压。
2. 双击运行 **`Project-KG.exe`**，程序会自动初始化本地数据库并在浏览器打开工作台（默认账号 `admin` / `admin123456`，登录后请在右上角修改密码）。
3. 数据默认存放在 `%LOCALAPPDATA%\Project-KG\`（在 `Project-KG.exe` 同目录放一个空文件 `portable.flag` 可切换为绿色便携模式）。

### 方式二：Linux / Docker 单容器部署

```bash
git clone https://github.com/tianhe762-bot/project-kg.git
cd project-kg
cp .env.example .env
chmod 600 .env
# 编辑 .env 设置 WEB_PASSWORD / WEB_SESSION_SECRET / KG_WRITE_TOKEN
docker compose up -d
```

启动完成后访问 `http://<your-host>:8080` 即可使用（首次空库自动初始化 Schema v4.0 与中心根节点）。

---

## 接入 AI MCP 服务

服务内置 Streamable HTTP MCP 端点：`http://<your-host>:8080/mcp/`，请求头携带：

```http
Authorization: Bearer <KG_WRITE_TOKEN>
```

可在网页「管理」页随时切换 MCP 总开关或只读/读写权限。

---

## License

[MIT](./LICENSE)
