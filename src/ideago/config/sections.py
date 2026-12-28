"""Cohesive domain field sections composed into Settings (D03).

Preserves 100% flat environment variable names and ``Settings.<field>``
attributes while splitting configuration concerns by subsystem.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RuntimeLogSettingsSection(BaseModel):
    """Runtime environment and logging fields."""

    environment: str = Field(
        default="development",
        description="Environment: development/staging/production / 运行环境",
    )
    log_level: str = Field(default="INFO", description="Log level / 日志级别")
    log_file: str = Field(
        default="logs/app.log", description="Log file path / 日志文件路径"
    )


class LlmSourceSettingsSection(BaseModel):
    """LLM and external source provider fields (excluding Agent Reach & service_role)."""

    openai_api_key: str = Field(
        default="",
        description="OpenAI API key / OpenAI 密钥",
    )
    openai_model: str = Field(
        default="gpt-4o-mini",
        description="OpenAI model name / 模型名称",
    )
    openai_base_url: str = Field(
        default="",
        description=(
            "OpenAI-compatible API base URL, optional / "
            "OpenAI 兼容接口 Base URL（可选）"
        ),
    )
    openai_timeout_seconds: int = Field(
        default=120,
        ge=5,
        le=300,
        description="LLM request timeout in seconds / LLM 请求超时秒数",
    )
    openai_fallback_endpoints: str = Field(
        default="",
        description=(
            "JSON array for fallback LLM endpoints. Each item supports: "
            "name, base_url, api_key, model, timeout"
        ),
    )
    tavily_api_key: str = Field(
        default="",
        description="Tavily search API key / Tavily 搜索密钥",
    )
    tavily_base_url: str = Field(
        default="",
        description="Tavily API base URL (optional) / Tavily API Base URL（可选）",
    )
    github_token: str = Field(
        default="",
        description="GitHub PAT, optional, improves rate limit / GitHub 令牌（可选）",
    )
    appstore_country: str = Field(
        default="us",
        description="iTunes Search country code / iTunes 搜索国家代码",
    )
    producthunt_dev_token: str = Field(
        default="",
        description=(
            "Product Hunt developer token for GraphQL source / Product Hunt 开发者令牌"
        ),
    )
    reddit_client_id: str = Field(
        default="",
        description="Reddit OAuth client ID (from https://www.reddit.com/prefs/apps)",
    )
    reddit_client_secret: str = Field(
        default="",
        description="Reddit OAuth client secret",
    )
    reddit_enable_public_fallback: bool = Field(
        default=False,
        description="Allow public read-only Reddit fallback when OAuth credentials are missing",
    )
    reddit_public_fallback_limit: int = Field(
        default=10,
        ge=1,
        le=25,
        description="Per-query result limit for public Reddit fallback",
    )
    reddit_public_fallback_delay_seconds: float = Field(
        default=1.5,
        ge=0.0,
        le=10.0,
        description="Delay between public Reddit fallback requests in seconds",
    )
    reddit_enable_agent_reach_fallback: bool = Field(
        default=True,
        description=(
            "Fall back to Agent Reach Cloud Reddit search when Reddit OAuth is "
            "unconfigured or throttled / Reddit OAuth 未配置或限流时启用 Agent Reach Cloud 兜底"
        ),
    )


class PipelineSettingsSection(BaseModel):
    """Pipeline execution, concurrency, freshness, and checkpointing fields."""

    max_results_per_source: int = Field(
        default=20,
        ge=1,
        le=50,
        description="Max fetched results per data source / 每个数据源抓取结果上限",
    )
    extractor_max_results_per_source: int = Field(
        default=15,
        ge=1,
        le=50,
        description=(
            "Max ranked results per data source sent to extractor / "
            "每个数据源送入提取器的排序后结果上限"
        ),
    )
    source_timeout_seconds: int = Field(
        default=60,
        ge=5,
        le=120,
        description="Per-source fetch timeout / 单源抓取超时秒数",
    )
    source_query_concurrency: int = Field(
        default=2,
        ge=1,
        le=8,
        description="Max concurrent requests per source / 每个数据源内部最大并发请求数",
    )
    source_global_concurrency: int = Field(
        default=9,
        ge=1,
        le=12,
        description="Max concurrent source fetches across platforms / 跨数据源全局并发上限",
    )
    extractor_max_concurrent_llm: int = Field(
        default=9,
        ge=1,
        le=12,
        description="Max concurrent per-source LLM extraction calls / 跨数据源并发 LLM 提取上限",
    )
    source_query_caps: str = Field(
        default="",
        description=(
            "JSON object mapping source platform to max query count. "
            'Example: {"github": 4, "tavily": 5}'
        ),
    )
    query_family_default_weights: str = Field(
        default="",
        description=(
            "JSON object mapping query family to orchestration weight. "
            'Example: {"pain_discovery": 1.2, "workflow_discovery": 0.6}'
        ),
    )
    app_type_orchestration_profiles: str = Field(
        default="",
        description=(
            "JSON object mapping app_type to orchestration profile. "
            "Each profile can override role_query_budgets, "
            "family_weight_overrides, and family_trim_threshold."
        ),
    )
    source_max_age_days: int = Field(
        default=730,
        ge=1,
        le=3650,
        description="Global content freshness window in days. "
        "Sources will prefer content within this window. / "
        "全局数据源时效性窗口（天），各源优先获取该时间段内的内容",
    )
    producthunt_posted_after_days: int = Field(
        default=730,
        ge=1,
        le=3650,
        description="Product Hunt post freshness window in days / "
        "Product Hunt 抓取时间窗口（天）",
    )
    extraction_timeout_seconds: int = Field(
        default=240,
        ge=10,
        le=300,
        description="Per-source LLM extraction timeout / 单源 LLM 提取超时秒数",
    )
    aggregation_timeout_seconds: int = Field(
        default=180,
        ge=1,
        le=300,
        description="Aggregation timeout / 聚合分析超时秒数",
    )
    langgraph_checkpoint_db_path: str = Field(
        default=".cache/ideago/langgraph-checkpoints.db",
        description="LangGraph checkpoint SQLite path / LangGraph 检查点数据库路径",
    )
    langgraph_max_retries: int = Field(
        default=2,
        ge=0,
        le=8,
        description="Max LLM retries for retryable errors / 可重试错误最大重试次数",
    )
    langgraph_json_parse_max_retries: int = Field(
        default=1,
        ge=0,
        le=3,
        description="Max retries when LLM returns invalid JSON / LLM 返回非法 JSON 时的最大重试次数",
    )


class AuthCacheSettingsSection(BaseModel):
    """Auth, OAuth provider, Turnstile, and report cache fields."""

    supabase_url: str = Field(
        default="",
        description="Supabase project URL / Supabase 项目地址",
    )
    supabase_anon_key: str = Field(
        default="",
        description="Supabase anon (publishable) key / Supabase 匿名密钥",
    )
    supabase_jwt_audience: str = Field(
        default="authenticated",
        description="Expected Supabase JWT audience for local JWKS verification",
    )
    supabase_jwks_cache_ttl_seconds: int = Field(
        default=300,
        ge=0,
        le=86400,
        description="How long to cache Supabase JWKS responses in memory",
    )
    supabase_db_url: str = Field(
        default="",
        description="Direct PostgreSQL connection string for Supabase DB "
        "(Dashboard → Settings → Database → Connection string). "
        "Used for LangGraph checkpoints and distributed state. "
        "Use direct connection (port 5432), not pooler.",
    )
    auth_session_secret: str = Field(
        default="",
        description="Backend session JWT secret for custom OAuth providers",
    )
    auth_session_expire_hours: int = Field(
        default=24 * 30,
        ge=1,
        le=24 * 365,
        description="Backend session JWT expiration time in hours",
    )
    auth_session_cache_ttl_seconds: int = Field(
        default=30,
        ge=0,
        le=600,
        description=(
            "How long resolved custom-session auth state is cached in-process. "
            "Revocations performed by this process invalidate the cache "
            "immediately; this window only applies to out-of-process changes. "
            "Set to 0 to disable caching. / 自定义会话认证状态的进程内缓存秒数"
        ),
    )
    frontend_app_url: str = Field(
        default="",
        description="Public frontend base URL for OAuth callback redirects",
    )
    turnstile_secret_key: str = Field(
        default="",
        description="Cloudflare Turnstile secret key for backend verification",
    )
    turnstile_site_key: str = Field(
        default="",
        description=(
            "Cloudflare Turnstile site key. Public value served to the browser "
            "through GET /api/v1/config. / Turnstile 站点密钥（公开值）"
        ),
    )
    linuxdo_client_id: str = Field(
        default="",
        description="LinuxDoConnect OAuth client id",
    )
    linuxdo_client_secret: str = Field(
        default="",
        description="LinuxDoConnect OAuth client secret",
    )
    linuxdo_authorize_url: str = Field(
        default="https://connect.linux.do/oauth2/authorize",
        description="LinuxDoConnect OAuth authorize endpoint",
    )
    linuxdo_token_url: str = Field(
        default="https://connect.linux.do/oauth2/token",
        description="LinuxDoConnect OAuth token endpoint",
    )
    linuxdo_userinfo_url: str = Field(
        default="https://connect.linux.do/api/user",
        description="LinuxDoConnect user info endpoint",
    )
    linuxdo_scope: str = Field(
        default="openid profile email",
        description="LinuxDoConnect OAuth scopes",
    )
    cache_dir: str = Field(
        default=".cache/ideago",
        description="Cache directory path / 缓存目录路径",
    )
    anonymous_cache_ttl_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="TTL for anonymous (unowned) reports. "
        "User-owned reports persist indefinitely.",
    )
    file_cache_max_entries: int = Field(
        default=500,
        ge=10,
        le=10000,
        description="Maximum number of entries in the local file cache. "
        "Oldest entries are evicted when limit is reached.",
    )


class ServerOpsSettingsSection(BaseModel):
    """Rate limiting, billing, observability, HTTP server, and admission control fields."""

    rate_limit_analyze_max: int = Field(
        default=10,
        ge=1,
        le=100,
        description="Max analyze requests per user within the rate-limit window",
    )
    rate_limit_analyze_window_seconds: int = Field(
        default=60,
        ge=10,
        le=3600,
        description="Rate-limit sliding window for analyze (seconds)",
    )
    rate_limit_reports_max: int = Field(
        default=60,
        ge=1,
        le=300,
        description="Max report read requests per user within the rate-limit window",
    )
    rate_limit_reports_window_seconds: int = Field(
        default=60,
        ge=10,
        le=3600,
        description="Rate-limit sliding window for report reads (seconds)",
    )
    stripe_secret_key: str = Field(
        default="",
        description="Stripe secret key (sk_live_... or sk_test_...)",
    )
    stripe_webhook_secret: str = Field(
        default="",
        description="Stripe webhook endpoint signing secret (whsec_...)",
    )
    stripe_pro_price_id: str = Field(
        default="",
        description="Stripe Price ID for the Pro plan (price_...)",
    )
    sentry_dsn: str = Field(
        default="",
        description="Sentry DSN for error tracking. Leave empty to disable.",
    )
    sentry_traces_sample_rate: float = Field(
        default=0.1,
        ge=0.0,
        le=1.0,
        description="Sentry performance traces sample rate (0.0-1.0)",
    )
    frontend_sentry_dsn: str = Field(
        default="",
        description=(
            "Sentry DSN for the browser bundle. Public value served through "
            "GET /api/v1/config. Usually a different project than SENTRY_DSN."
        ),
    )
    pricing_enabled: bool = Field(
        default=False,
        description=(
            "Expose pricing discovery in the SPA. Served through "
            "GET /api/v1/config. / 是否在前端暴露定价入口"
        ),
    )
    host: str = Field(
        default="0.0.0.0",
        description="Server bind host / 服务绑定地址",
    )
    port: int = Field(
        default=8000,
        ge=1,
        le=65535,
        description="Server bind port / 服务绑定端口",
    )
    cors_allow_origins: str = Field(
        default="*",
        description="Comma-separated CORS allow origins, use * for all",
    )
    trust_proxy_headers: bool = Field(
        default=True,
        description=(
            "Honour X-Forwarded-* headers. Required for correct client IPs "
            "behind a reverse proxy. / 是否信任 X-Forwarded-* 头"
        ),
    )
    forwarded_allow_ips: str = Field(
        default="127.0.0.1",
        description=(
            "Comma-separated proxy addresses whose X-Forwarded-* headers are "
            "trusted. In Docker the proxy is another container, so the default "
            "loopback value silently discards them — set this to the proxy "
            "address, or '*' only when the app port is unreachable from "
            "outside. / 可信反向代理地址"
        ),
    )
    max_concurrent_analyses: int = Field(
        default=8,
        ge=1,
        le=200,
        description=(
            "Global cap on analyses running at once. Rate limiting bounds how "
            "fast requests arrive; this bounds how much work is in flight. "
            "/ 全局同时进行的分析数上限"
        ),
    )
    max_concurrent_analyses_per_user: int = Field(
        default=2,
        ge=1,
        le=50,
        description=(
            "Per-user cap on analyses running at once, so one account cannot "
            "consume the whole global budget. / 单用户同时进行的分析数上限"
        ),
    )
    analysis_total_timeout_seconds: int = Field(
        default=600,
        ge=60,
        le=3600,
        description=(
            "Hard ceiling on one analysis. Per-stage timeouts do not bound the "
            "total: LLM calls retry 3x per endpoint, and every fallback endpoint "
            "multiplies that again, so a single run can occupy an admission slot "
            "far longer than any stage limit suggests. "
            "/ 单次分析的总时长上限"
        ),
    )
    quota_warning_threshold: float = Field(
        default=0.8,
        ge=0.0,
        le=1.0,
        description=(
            "Fraction of the daily limit that triggers a usage warning "
            "notification. / 触发配额告警的使用率阈值"
        ),
    )
