<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.svg">
  <img alt="IdeaGo" src="docs/assets/hero-light.svg" width="100%">
</picture>

<br/>

<p><strong>面向创业想法的决策优先型 Source Intelligence 工具，将模糊的产品构想转化为有证据支撑的结构化验证报告。</strong></p>

<p>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/Release-v0.3.9-6366F1?style=flat-square&labelColor=18181B" alt="Release v0.3.9" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-27272A?style=flat-square&labelColor=18181B&logo=python&logoColor=E4E4E7" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/FastAPI-0.141%2B-27272A?style=flat-square&labelColor=18181B&logo=fastapi&logoColor=E4E4E7" alt="FastAPI 0.141+" />
  <img src="https://img.shields.io/badge/React-19-27272A?style=flat-square&labelColor=18181B&logo=react&logoColor=E4E4E7" alt="React 19" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3F3F46?style=flat-square&labelColor=18181B" alt="License: MIT" /></a>
</p>

<p>
  <a href="#核心能力">核心能力</a> &nbsp;&middot;&nbsp;
  <a href="#产品演示">产品演示</a> &nbsp;&middot;&nbsp;
  <a href="#快速开始">快速开始</a> &nbsp;&middot;&nbsp;
  <a href="#架构与管线">架构与管线</a> &nbsp;&middot;&nbsp;
  <a href="#参考手册">参考手册</a> &nbsp;&middot;&nbsp;
  <a href="DEPLOYMENT.md">部署说明</a>
</p>

<sub><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong></sub>

</div>

<br/>

> [!NOTE]
> 本 README 描述的是 `main` 分支 —— IdeaGo 的匿名与个人部署版本。它与 `saas` 分支共用同一套 Source Intelligence V2 分析引擎，但刻意去除了登录、profile、Supabase 启动依赖、管理后台及计费/定价页面。如需托管商业化版本，请切换到 `saas` 分支。

## 核心能力

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>01 · 决策优先的报告契约</h3>
      报告固定按 <code>recommendation</code>、<code>why-now</code>、<code>pain</code>、<code>commercial</code>、<code>whitespace</code>、<code>competitors</code>、<code>evidence</code>、<code>confidence</code> 八个章节组织，与 <code>SectionNav</code> 锚点一一对应。
    </td>
    <td width="50%" valign="top">
      <h3>02 · 六源实时情报抓取</h3>
      按明确的分析分工并行检索 Tavily、Reddit、GitHub、Hacker News、App Store 与 Product Hunt，并按应用类型配置查询预算。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>03 · SSE 进度流与降级恢复</h3>
      提交想法后先经过临时的 <code>/reports/new</code> 过渡态并通过 SSE 流式回报各阶段进度；重连次数耗尽时自动降级到 <code>/api/v1/reports/{id}/status</code> 轮询。
    </td>
    <td width="50%" valign="top">
      <h3>04 · 无账号本地持久化</h3>
      浏览器自动生成稳定的匿名 <code>X-Session-Id</code>，本地文件缓存保存历史报告，SQLite 保存 LangGraph checkpoint，支持一键导出 Markdown。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>05 · 证据溯源与可信度警告</h3>
      每条痛点信号、商业信号和竞品结论都附带来源平台链接，证据面板会明确提示仅由单一来源支撑的判断。
    </td>
    <td width="50%" valign="top">
      <h3>06 · 内建运行时安全防护</h3>
      生产日志默认关闭 <code>backtrace</code> 与 <code>diagnose</code>，响应默认附带基础 <code>Content-Security-Policy</code>，<code>/reports*</code> 限流按读、状态、流、变更四类分桶隔离。
    </td>
  </tr>
</table>

## 产品演示

以下截图均来自运行中的真实报告，分析主题为「一款能自动总结会议记录的 AI 工具」：

### Landing 与想法输入

一个输入框描述产品构想，右侧实时展示本地最近的调研记录及发现的竞品数量。

![IdeaGo 首页：想法输入框与最近的调研列表](docs/assets/screenshots/landing.webp)

### 实时研究流水线

通过 SSE 实时展示意图解析、查询规划、平台适配、多源检索、信号抽取、聚合与报告组装全流程进度。

![研究流水线进度界面](docs/assets/screenshots/pipeline.webp)

### 决策摘要

报告开篇直接给出推荐结论、why-now 切入理由、机会分值及各维度信号计数，随后再展开明细证据。

![决策摘要：推荐结论、机会评分、痛点与商业信号计数](docs/assets/screenshots/decision.webp)

### 证据支撑的全景

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/pain.webp" alt="痛点信号：每条带强度和频次，并标注来源" width="100%" />
      <p align="center"><sub><strong>痛点信号</strong> — 强度、频次与原始来源标注</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/commercial.webp" alt="商业信号：每条带意向分值与含义" width="100%" />
      <p align="center"><sub><strong>商业信号</strong> — 付费意向评分与商业含义拆解</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/competitors.webp" alt="竞品表：可按来源平台筛选，逐个列出优势与不足" width="100%" />
      <p align="center"><sub><strong>竞品对比</strong> — 按来源平台筛选，逐项列出优势与缺口</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/evidence.webp" alt="证据摘要、可信度元数据与信任警告" width="100%" />
      <p align="center"><sub><strong>证据与可信度</strong> — 来源摘要与单一来源信任警告</sub></p>
    </td>
  </tr>
</table>

## 快速开始

### 前置要求

- **Python 3.10+** 与 [uv](https://github.com/astral-sh/uv)
- **Node.js 20+** 与 `pnpm`
- **最小必要密钥**：`OPENAI_API_KEY`
- **推荐补充密钥以增强数据覆盖**：`TAVILY_API_KEY`、`GITHUB_TOKEN`、`PRODUCTHUNT_DEV_TOKEN`、`REDDIT_CLIENT_ID`、`REDDIT_CLIENT_SECRET`

> [!IMPORTANT]
> `main` 分支的前端包管理器仅允许使用 `pnpm`，请勿运行 `npm install` 或提交 npm lockfile。未配置 Reddit OAuth 时，公开只读 fallback 在 `main` 上默认可用。

### 安装与配置

```bash
uv sync --all-extras
pnpm --prefix frontend install

cp .env.example .env
cp frontend/.env.example frontend/.env
```

在 `.env` 中填入 `OPENAI_API_KEY`（以及可选的数据源密钥）。匿名 session 标识与 SSE 恢复均由前端自动处理，无需额外前端环境变量。

### 本地开发模式

```bash
# 终端 1 — FastAPI 后端（http://localhost:8000/api/v1/health）
uv run uvicorn ideago.api.app:create_app --factory --reload --port 8000

# 终端 2 — Vite 前端（http://localhost:5173）
pnpm --prefix frontend dev
```

### 单进程本地运行

```bash
pnpm --prefix frontend build
uv run python -m ideago
```

访问 [http://localhost:8000](http://localhost:8000)。

### Docker Compose

`main` 自带的 `docker-compose.yml` 默认从 GHCR（`ghcr.io/tendo33/ideago`）拉取已发布的多架构镜像（`linux/amd64`、`linux/arm64`）：

```bash
docker compose pull
docker compose up -d
```

> [!TIP]
> `latest` 跟随 `main`。如需固定版本或回滚，可指定 `IMAGE_TAG=0.3.9 docker compose up -d` 或 `IMAGE_TAG=sha-abc1234 docker compose up -d`。如需从源码本地构建，运行 `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`。

## 架构与管线

IdeaGo 基于 LangGraph 运行一条明确的 Source Intelligence V2 管线：

`intent_parser -> query_planning_rewriting -> platform_adaptation -> sources -> extractor -> aggregator`

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'primaryColor': '#18181B', 'primaryTextColor': '#F4F4F5', 'primaryBorderColor': '#3F3F46', 'lineColor': '#71717A', 'secondaryColor': '#27272A', 'tertiaryColor': '#09090B', 'fontFamily': 'ui-sans-serif, system-ui, sans-serif'}}}%%
flowchart TD
    A["用户想法"] --> B["POST /api/v1/analyze"]
    B --> C["LangGraph 引擎"]
    C --> D["意图解析"]
    D --> E["查询规划与改写"]
    E --> F["平台适配"]
    F --> G{"本地缓存命中?"}
    G -->|是| H["返回已持久化报告"]
    G -->|否| I["抓取六类实时数据源"]
    I --> J["提取结构化信号"]
    J --> K["聚合洞察"]
    K --> L["组装决策优先报告"]
    L --> M["持久化报告与运行状态"]
    M --> N["历史 / 详情 / 导出"]
    C -.-> O["SSE 实时进度流"]

    classDef surface fill:#18181B,stroke:#3F3F46,color:#F4F4F5,stroke-width:1.2px
    classDef accent fill:#6366F1,stroke:#6366F1,color:#FFFFFF,stroke-width:1.2px
    class A,B,D,E,F,G,H,I,J,K,M,N,O surface
    class C,L accent
```

### 六类数据源固定分工

| 数据源 | 核心信号分工 |
| --- | --- |
| **Tavily** | 全网广覆盖召回与市场发现 |
| **Reddit** | 用户痛点表达与替代迁移讨论 |
| **GitHub** | 开源成熟度与生态活跃信号 |
| **Hacker News** | 开发者与构建者社区评价（builder sentiment） |
| **App Store** | 移动应用评论聚类痛点 |
| **Product Hunt** | 产品发布定位与早期用户反馈 |

## 参考手册

<details>
<summary><strong>公开 API、路由面与请求行为</strong></summary>

### 当前路由面（`main`）

- `/` — 首页与想法输入
- `/reports` — 本地报告历史列表
- `/reports/:id` — 报告详情与 Markdown 导出（提交想法后会先经过临时的 `/reports/new` 创建过渡态，再跳转至真实报告 id）

### 公开 API 列表

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/v1/analyze` | 发起新的想法分析任务 |
| `GET` | `/api/v1/reports` | 获取本地持久化的报告列表 |
| `GET` | `/api/v1/reports/{id}` | 获取单份报告详情 |
| `GET` | `/api/v1/reports/{id}/status` | 查询执行状态（SSE 降级轮询） |
| `GET` | `/api/v1/reports/{id}/stream` | 通过 SSE 订阅实时阶段进度 |
| `GET` | `/api/v1/reports/{id}/export` | 导出 Markdown 格式报告 |
| `DELETE` | `/api/v1/reports/{id}` | 删除本地报告 |
| `DELETE` | `/api/v1/reports/{id}/cancel` | 取消运行中的分析任务 |
| `GET` | `/api/v1/health` | 后端健康检查 |

### 匿名请求与校验约定

- 变更型请求需要携带 `X-Requested-With`。
- 报告读取、状态查询、SSE 流式订阅和导出请求自动附带客户端生成的稳定 `X-Session-Id`。
- `/reports*` 限流按 read、status、stream、mutation 四类分桶隔离。
- 查询校验会先折叠空白字符，要求至少包含 4 个有效字母/数字字符，且必须包含至少一个字母。
- `main` 分支不暴露 auth、billing、profile、pricing、admin 相关接口。

</details>

<details>
<summary><strong>环境变量与运行时配置</strong></summary>

### 后端核心配置（`.env`）

| 变量 | 说明 |
| --- | --- |
| `OPENAI_API_KEY` | 必填，LLM API 密钥 |
| `OPENAI_MODEL` | 对话模型标识（默认：`gpt-4o-mini`） |
| `TAVILY_API_KEY` | 可选，Tavily 全网检索密钥 |
| `GITHUB_TOKEN` | 可选，提升 GitHub 检索速率上限 |
| `PRODUCTHUNT_DEV_TOKEN` | 可选，Product Hunt 开发者令牌 |
| `CACHE_DIR` | 本地报告缓存目录（默认：`.cache/ideago`） |
| `ANONYMOUS_CACHE_TTL_HOURS` | 报告缓存过期时长，单位小时（默认：`24`） |
| `FILE_CACHE_MAX_ENTRIES` | 本地文件缓存最大条目数（默认：`500`） |
| `LANGGRAPH_CHECKPOINT_DB_PATH` | LangGraph SQLite checkpoint 路径（默认：`.cache/ideago/langgraph-checkpoints.db`） |
| `RATE_LIMIT_ANALYZE_MAX` / `RATE_LIMIT_ANALYZE_WINDOW_SECONDS` | 分析接口限流配额（默认：`10` 次 / `60s`） |
| `RATE_LIMIT_REPORTS_MAX` / `RATE_LIMIT_REPORTS_WINDOW_SECONDS` | 报告接口限流配额（默认：`60` 次 / `60s`） |
| `CORS_ALLOW_ORIGINS` | 允许的 CORS 来源（`production` 环境下必须显式配置） |

### Reddit 可选配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `REDDIT_CLIENT_ID` | 空 | Reddit OAuth Client ID |
| `REDDIT_CLIENT_SECRET` | 空 | Reddit OAuth Client Secret |
| `REDDIT_ENABLE_PUBLIC_FALLBACK` | `true` | 未配置 OAuth 时启用公开只读 fallback |
| `REDDIT_PUBLIC_FALLBACK_LIMIT` | `10` | 公开 fallback 单次抓取条数上限 |
| `REDDIT_PUBLIC_FALLBACK_DELAY_SECONDS` | `1.5` | 公开 fallback 请求间隔（秒） |

### 前端配置（`frontend/.env`）

- `VITE_API_BASE_URL` — 同源部署时留空，跨源部署时填写后端完整地址。
- `VITE_SENTRY_DSN` — 可选，前端 Sentry DSN。

</details>

<details>
<summary><strong>项目结构、分支模型与文档导航</strong></summary>

### 目录结构

```text
src/ideago/
├── api/            FastAPI 应用工厂、路由、中间件与 schema
├── cache/          本地文件缓存报告持久化
├── config/         Pydantic 运行时配置
├── models/         领域模型与报告契约
├── pipeline/       LangGraph 编排、信号提取、聚合与报告组装
└── sources/        六类数据源适配器（Tavily、Reddit、GitHub、HN、App Store、PH）

frontend/src/
├── app/            路由、应用壳层、导航栏、主题切换与错误边界
├── features/home/  首页与想法输入
├── features/history/  本地报告历史
├── features/reports/  报告详情与实时进度视图
├── lib/api/        类型化 API 客户端与 SSE hook
├── lib/i18n/       国际化配置与文案
└── components/ui/  共享基础 UI 组件
```

### 分支模型

- `main`：匿名 / 个人部署产品线
- `saas`：基于 `main` 构建的托管 / 商业化产品线
- 同步方向：通用产品能力先合入 `main`，再由 `saas` 合并 `main`；不将托管版依赖带回 `main`。

### 文档导航

- Trellis spec 入口：[.trellis/spec/README.md](.trellis/spec/README.md)
- 后端约定：[.trellis/spec/backend/index.md](.trellis/spec/backend/index.md)
- 前端约定：[.trellis/spec/frontend/index.md](.trellis/spec/frontend/index.md)
- 配置与日志说明：[.trellis/spec/backend/config-logging.md](.trellis/spec/backend/config-logging.md)
- 部署说明：[DEPLOYMENT.md](DEPLOYMENT.md)

</details>

<details>
<summary><strong>验证命令</strong></summary>

在完成改动前，按修改范围执行对应检查：

```bash
# Backend
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src
uv run pytest

# Frontend
pnpm --prefix frontend lint
pnpm --prefix frontend typecheck
pnpm --prefix frontend test
pnpm --prefix frontend build
```

</details>

---

<p align="center">
  <sub>基于 <a href="LICENSE">MIT License</a> 开源 &middot; 作者 <a href="https://github.com/Tendo33">Tendo33</a></sub>
</p>
