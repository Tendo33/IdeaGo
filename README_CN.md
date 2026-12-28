<div align="center">
  <img src="assets/banner_new.png" alt="IdeaGo banner" width="640" />

  <h1>IdeaGo</h1>

  <p><strong>决策优先的创业点子验证与多源情报引擎。</strong></p>

  <p>
    IdeaGo 会把一条产品想法转换成可审计、决策优先的验证报告，并横跨多达 9 个全球与中文实时数据源交叉验证证据：
    GitHub、Tavily、Hacker News、App Store、Product Hunt、Reddit、小红书、B站 和 X。
  </p>

  <p>
    <a href="README.md">English</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#产品能力范围">产品能力</a> ·
    <a href="#工作原理">工作原理</a> ·
    <a href="DEPLOYMENT.md">部署说明</a> ·
    <a href="frontend/README.md">前端说明</a>
  </p>

  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2EA043?style=flat-square" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/Python-3.13%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.13+" />
    <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React 19" />
    <img src="https://img.shields.io/badge/FastAPI-0.141%2B-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Supabase-Auth%20%2B%20Data-3ECF8E?style=flat-square&logo=supabase&logoColor=white" alt="Supabase" />
    <img src="https://img.shields.io/badge/Stripe-已接入但入口隐藏-635BFF?style=flat-square&logo=stripe&logoColor=white" alt="Stripe integration present" />
  </p>
</div>

---

## 项目概览

`main` 是 IdeaGo 的唯一 Web 应用主干（FastAPI 后端 + React/Vite 新粗野主义前端）：

- 横跨多达 9 个全球与中文研究信源的 Source Intelligence V2 分析管线
- 基于 Supabase 的认证、数据归属、历史持久化、每日配额与 PostgREST 限流（未配置 Supabase 时自动退回本地 `FileCache` 开发/自托管模式）
- 邮箱密码、Supabase OAuth（GitHub / Google）以及 LinuxDo OAuth 会话管理
- 管理后台与运营 API
- 如果你只想在 Claude Code / Codex 中作为零服务端 Skill 使用，请查看独立的 [`skill` 分支](https://github.com/Tendo33/IdeaGo/tree/skill)。

## 产品能力范围

### 当前产品契约

IdeaGo 已经不是单纯的竞品搜索工具。报告契约是决策优先的：

1. recommendation / why-now
2. pain signals
3. commercial signals
4. whitespace opportunities
5. competitors
6. evidence
7. confidence

竞品发现仍然重要，但它只是更大验证报告中的一个章节。

### 当前托管版能力

- 公共路由：landing、login、auth callback、法律页面
- 登录后路由：home 工作区、报告历史、报告详情、profile
- 管理员路由：`/admin`
- API 家族：`analyze`、`reports`、`auth`、`admin`、`billing`、`health`
- 报告持久化：`ReportRepository` 抽象，底层可用 file cache 与 Supabase
- 运行时状态：SQLite checkpoint + 托管共享运行时
- 进度更新：SSE

### Billing 当前状态

Stripe 代码链路已经存在，但对用户的定价入口目前是故意隐藏的：

- 前端 `PRICING_ENABLED` 现在是 `false`
- SPA 不暴露 `/pricing`
- `POST /api/v1/billing/checkout`
- `POST /api/v1/billing/portal`
- `GET /api/v1/billing/status`

这些用户侧 billing 接口现在会返回临时不可用的 not-found 响应，只有明确恢复定价流程时才应重新开放。

## 产品演示

下面四段是登录用户实际经过的流程。配图是这套流程的概念示意，不是产品截图。

### Landing 与想法输入

未登录访客先看到营销页；登录用户直接进入产品工作区，填一条想法就开始分析。

### 实时研究流水线

每次分析通过 SSE 流式返回进度：意图解析、查询规划、平台适配、多源检索、抽取、聚合、报告组装。

![概念示意：从想法输入到报告生成的流水线](assets/usage_new.png)

### 决策摘要

报告开头是推荐结论、why-now、机会分值和各平台信号计数。

### 证据驱动的报告工作区

报告工作区包含历史记录、竞品详情、带计数的平台筛选、可信度元数据、竞争格局图表和多达 9 个来源的支撑证据。

![概念示意：多类证据源汇入 IdeaGo 引擎](assets/banner_new.png)

## 快速开始

### 前置要求

- Python 3.13+
- [uv](https://github.com/astral-sh/uv)
- Node.js 22+
- `pnpm`
- 一个 OpenAI API Key
- 一个 Supabase 项目（本地开发可留空退回 `FileCache`；生产多用户持久化必填）

推荐同时准备：

- Tavily API Key
- Agent Reach Cloud API Key（`AGENT_REACH_API_KEY`，解锁小红书、B站、X 及 Reddit 云端兜底）
- Cloudflare Turnstile site key 与 secret key
- GitHub Token
- Product Hunt Token
- Reddit OAuth 凭据
- Sentry DSN

当前属于可选集成，但代码已接好：

- Stripe 密钥、Webhook Secret、Price ID
- LinuxDo OAuth 客户端凭据

### 安装依赖

```bash
uv sync
pnpm --prefix frontend install
```

### 配置环境变量

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env
```

环境文件职责：

- 根 `.env`：后端运行时与 Docker Compose 变量
- `frontend/.env`：仅供前端本地开发
- 生产部署只用根 `.env`（不要用 `.env.prod` / `.env.production`）

托管版最小后端配置：

- `OPENAI_API_KEY`
- `SUPABASE_URL`
- `SUPABASE_ANON_KEY`
- `SUPABASE_SERVICE_ROLE_KEY`
- `SUPABASE_DB_URL`
- `AUTH_SESSION_SECRET`
- `FRONTEND_APP_URL`
- `TURNSTILE_SECRET_KEY`

前端配置由后端在运行时通过 `GET /api/v1/config` 下发，因此浏览器需要的值同样写在根 `.env`：

- `TURNSTILE_SITE_KEY`（与 `TURNSTILE_SECRET_KEY` 配套）
- `SUPABASE_URL` 与 `SUPABASE_ANON_KEY`（浏览器复用）

可选：`FRONTEND_SENTRY_DSN`、`PRICING_ENABLED`。

唯一的前端构建期输入是 `VITE_API_BASE_URL`，且只有在前端与 API 不同源时才需要填写。

可选认证增强：

- 在 Supabase 后台启用 GitHub / Google provider
- `LINUXDO_CLIENT_ID`
- `LINUXDO_CLIENT_SECRET`

可选监控与 billing：

- `SENTRY_DSN`
- `FRONTEND_SENTRY_DSN`
- `STRIPE_SECRET_KEY`
- `STRIPE_WEBHOOK_SECRET`
- `STRIPE_PRO_PRICE_ID`

Docker 构建不再需要 Supabase / Turnstile 的构建期参数，SPA 会向后端取这些值。构建参数只有
`VITE_API_BASE_URL`，默认同源部署时留空即可（CI 发布的镜像就是留空构建的）。CI 会拒绝把 `VITE_SUPABASE_*`、
`VITE_TURNSTILE_*`、`VITE_SENTRY_*` 写进 Dockerfile 或 compose 构建参数。

### 本地开发运行

终端 1：

```bash
uv run uvicorn ideago.api.app:create_app --factory --reload --port 8000
```

终端 2：

```bash
pnpm --prefix frontend dev
```

打开：

- 前端：[http://localhost:5173](http://localhost:5173)
- 后端健康检查：[http://localhost:8000/api/v1/health](http://localhost:8000/api/v1/health)

### 单进程本地运行

```bash
pnpm --prefix frontend build
uv run python -m ideago
```

打开：[http://localhost:8000](http://localhost:8000)

### Docker Compose

CI 从 `main` 自动构建 `linux/amd64` + `linux/arm64` 双架构镜像并推到 GHCR：`ghcr.io/tendo33/ideago:latest`（每个提交另有 `sha-<7 位>` 标签）。
`docker-compose.yml` 直接拉这个镜像，服务器不构建：

```bash
docker compose pull
docker compose up -d
```

回滚：`IMAGE_TAG=sha-abc1234 docker compose up -d`。要从源码自行构建：

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

完整托管部署流程请看 [DEPLOYMENT.md](DEPLOYMENT.md)。

## 工作原理

IdeaGo 运行的是明确的 Source Intelligence V2 管线：

`intent_parser -> query_planning_rewriting -> platform_adaptation -> sources -> extractor -> aggregator`

托管版在这条分析管线外侧再包上认证、配额、持久化归属、管理后台与会话处理。

```mermaid
flowchart TD
    A["用户想法"] --> B["POST /api/v1/analyze"]
    B --> C["LangGraph 引擎"]
    C --> D["意图解析"]
    D --> E["查询规划与改写"]
    E --> F["平台适配"]
    F --> G{"缓存 / 托管运行时"}
    G -->|命中| H["返回已持久化报告"]
    G -->|未命中| I["抓取多达 9 类实时数据源"]
    I --> J["提取结构化信号"]
    J --> K["聚合洞察"]
    K --> L["组装决策优先报告"]
    L --> M["持久化报告与运行状态"]
    M --> N["历史 / 详情 / 导出 / 管理台可见性"]
    C -.-> O["SSE 实时进度流"]
```

数据源分工：

- Tavily：广覆盖网页召回
- Reddit：痛点与迁移讨论（无 OAuth 或触发 403/429 时支持 Agent Reach Cloud 云端兜底）
- GitHub：开源成熟度与生态信号
- Hacker News：开发者社区反馈
- App Store：移动端评论聚类痛点
- Product Hunt：新产品发布定位
- 小红书：中文真实用户吐槽、避坑与购买意愿（中文意图门控，纯英文想法 0 请求）
- B站：中文深度测评、横评与弹幕/评论讨论（中文意图门控，纯英文想法 0 请求）
- X (Twitter)：独立开发者与全球实时动态

## 认证与用户模型

托管版当前支持：

- Supabase 邮箱密码登录
- Supabase OAuth，例如 GitHub、Google
- LinuxDo OAuth，通过后端 callback 与 HTTP-only cookie 建立会话

用户账户相关能力包括：

- 通过 `/api/v1/auth/me` 做当前用户引导
- 通过 `/api/v1/auth/quota` 查看配额
- 通过 `/api/v1/auth/profile` 编辑资料
- 通过 `/api/v1/auth/account` 删除账户

配额约定：

- 管理员覆盖值存在 `profiles.plan_limit_override`
- API 响应继续用 `plan_limit` 作为实际展示的上限
- `503 DEPENDENCY_UNAVAILABLE` 表示 Supabase 或托管持久化异常，不代表用户没有数据
- 账户删除失败时按阶段补偿：早期失败会尝试清掉 `deletion_pending`；后期失败可能只能恢复访问，或把账户留在待删除状态，直到人工介入

## API 概览

### 分析与报告

- `POST /api/v1/analyze`
- `GET /api/v1/reports`
- `GET /api/v1/reports/{id}`
- `GET /api/v1/reports/{id}/status`
- `GET /api/v1/reports/{id}/stream`
- `GET /api/v1/reports/{id}/export`
- `DELETE /api/v1/reports/{id}`
- `DELETE /api/v1/reports/{id}/cancel`
- `GET /api/v1/health`

### Auth

- `POST /api/v1/auth/linuxdo/start`
- `GET /api/v1/auth/linuxdo/callback`
- `GET /api/v1/auth/me`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`
- `GET /api/v1/auth/quota`
- `GET /api/v1/auth/profile`
- `PUT /api/v1/auth/profile`
- `DELETE /api/v1/auth/account`

对依赖 Cookie 会话的写操作，请继续携带 `X-Requested-With`；当浏览器发送
`Origin` 或 `Referer` 时，它们也必须命中已配置的 allowlist。

### Admin

- `GET /api/v1/admin/users`
- `PATCH /api/v1/admin/users/{user_id}/quota`
- `GET /api/v1/admin/stats`
- `GET /api/v1/admin/metrics`
- `GET /api/v1/admin/health`

### Billing 集成

- `POST /api/v1/billing/checkout`
- `POST /api/v1/billing/portal`
- `GET /api/v1/billing/status`
- `POST /api/v1/billing/webhook`

注意：checkout、portal、status 现在仍是“代码已接好、用户入口未开放”的状态。
`/api/v1/billing/webhook` 仍会保持真实挂载，确保 Stripe 事件可以正常进入后端。

分析持久化说明：

- `POST /api/v1/analyze` 的初始 `processing` 状态写入被视为关键写操作
- 如果 hosted `report_status` 持久化失败，请求现在会返回 `503`，并回滚 quota 与 processing reservation

## 项目结构

### 后端

- `src/ideago/api`：FastAPI app、路由、中间件、schema、依赖注入
- `src/ideago/auth`：认证依赖、session helper、Supabase 管理接口
- `src/ideago/billing`：Stripe 集成层
- `src/ideago/cache`：file / Supabase 报告仓储
- `src/ideago/config`：运行时配置
- `src/ideago/models`：领域模型与报告契约
- `src/ideago/pipeline`：编排、提取、聚合、报告组装
- `src/ideago/sources`：9 类数据源与共享 `AgentReachCloudClient` 接入

### 前端

- `frontend/src/app`：路由、壳层、导航、错误边界
- `frontend/src/features/auth`：登录与回调流程
- `frontend/src/features/history`：报告历史
- `frontend/src/features/home`：登录后的主工作区
- `frontend/src/features/landing`：访客入口页
- `frontend/src/features/profile`：用户资料与订阅状态
- `frontend/src/features/reports`：报告详情与进度 UI
- `frontend/src/features/admin`：管理后台
- `frontend/src/lib/api`：typed API client 与 SSE
- `frontend/src/lib/auth`：auth context、redirect helper、token/session 处理

## 文档导航

- 前端专属说明：[frontend/README.md](frontend/README.md)
- 部署 runbook：[DEPLOYMENT.md](DEPLOYMENT.md)
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)

## 验证命令

在宣称完成之前，按任务范围运行：

```bash
# Backend
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy
uv run pytest

# Frontend
pnpm --prefix frontend lint
pnpm --prefix frontend typecheck
pnpm --prefix frontend test
pnpm --prefix frontend build
```
