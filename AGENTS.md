# IdeaGo

AI 驱动的创业点子竞品调研与需求验证产品：FastAPI 后端 + React/Vite 前端。本文件是唯一入口，`CLAUDE.md` 只做 `@AGENTS.md` 指针。

## 分支

- `main`：唯一应用主干（含完整认证、配额、管理后台、Supabase 持久化与可选计费接入；未配置 Supabase 时自动退化为本地 `FileCache` 开发/自托管模式）。
- `skill`：独立的零第三方依赖 Agent Skill 分支（仅含 `skills/ideago/`、示例与说明，不与 `main` 互合）。

## 结构

- `src/ideago/`：后端包。`api/app.py` 是 FastAPI 入口，其余按 `auth/`、`billing/`、`llm/`、`pipeline/`、`sources/`、`models/`、`observability/` 分层。
- `frontend/`：React 19 + Vite 7 + Tailwind CSS 4，包管理固定 pnpm（`frontend/pnpm-lock.yaml`）。
- `supabase/`：迁移与策略（修改迁移后运行 `uv run python scripts/build_migration_snapshot.py` 更新 `000_all_migrations.sql`）。
- `eval/`：检索与提取评测。
- `docs/architecture/`：架构地图、决策记录（ADR）、治理任务池与进度。改动模块边界或规范时同步更新。

## 架构规则

- 所有 Supabase 访问只走 `ideago.http.supabase`（`rest`/`rpc`/`auth_admin`），不要自建 `httpx.AsyncClient`、拼 `/rest/v1` 或读 service-role key。`tests/test_architecture.py` 会拦截。
- 所有 Agent Reach Cloud `/v1` 访问只走 `ideago.sources.agent_reach_client`（ADR-008），禁止引入本地 CLI / 浏览器 Cookie 或在日志/异常/`raw_data` 中暴露 API Key。
- 前端严格遵守 ADR-004 分层：`app/ -> features/ -> components/ -> lib/`；`features/*` 互不导入（除 `history/useReportsList`），`lib/` 不导入 `components/`，按钮统一用 `<Button>`。
- 新的架构约定写进 `docs/architecture/decisions.md`，并尽量配一条自动化检查。

## 命令

```bash
uv sync                          # 后端依赖（含 dev 工具链，Python >= 3.13）
uv run python -m ideago          # 本地起后端
uv run pytest                    # 全量测试，带 80% 覆盖率门禁
uv run ruff check src tests scripts && uv run ruff format --check src tests scripts
uv run mypy                      # src + scripts (pyproject [tool.mypy] files)
pnpm --prefix frontend install
pnpm --prefix frontend run dev
pnpm --prefix frontend run lint
pnpm --prefix frontend run typecheck
pnpm --prefix frontend run test
pnpm --prefix frontend run build
```

Python `>=3.13`，Node.js `>=22`。

## 验证

改了哪一层就跑到哪一层：后端改动跑 pytest、ruff 与 mypy，前端改动跑 lint、typecheck、test 与 build。没跑过对应检查不要说完成。
