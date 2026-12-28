"""Tests for FastAPI application and routes."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import hashlib
import importlib
import json
import runpy
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ideago.api import app as app_module
from ideago.api import dependencies as deps
from ideago.api import rate_limit as rate_limit_module
from ideago.api import report_access
from ideago.api.app import create_app
from ideago.api.errors import AppError, ErrorCode
from ideago.api.routes import admin as admin_route
from ideago.api.routes import analyze as analyze_route
from ideago.api.routes import auth as auth_route
from ideago.api.routes import billing as billing_route
from ideago.api.routes import health as health_route
from ideago.api.routes import reports as reports_route
from ideago.api.schemas import (
    REPORT_DETAIL_V2_FIELD_ORDER,
    ReportDetailV2,
    ReportRuntimeStatus,
)
from ideago.auth import account_deletion, session_cache, supabase_admin
from ideago.auth import dependencies as auth_deps
from ideago.auth.session import OAUTH_STATE_COOKIE_NAME
from ideago.billing import stripe_service
from ideago.cache.base import ReportIndex
from ideago.cache.file_cache import FileCache
from ideago.config.settings import Settings
from ideago.http import clients as http_clients
from ideago.http.errors import DependencyUnavailableError
from ideago.models.research import (
    CommercialSignal,
    Competitor,
    ConfidenceMetrics,
    EvidenceCategory,
    EvidenceItem,
    EvidenceSummary,
    Intent,
    OpportunityScoreBreakdown,
    PainSignal,
    Platform,
    ResearchReport,
    SearchQuery,
    WhitespaceOpportunity,
)
from ideago.notifications import service as notification_service
from ideago.observability.metrics import metrics as app_metrics
from ideago.pipeline.events import EventType, PipelineEvent

# The LinuxDo callback now requires the browser to prove it started the
# handshake. Stubbed states must carry the matching binding hash, and fake
# requests must present the binding cookie.
_TEST_OAUTH_BINDING = "test-oauth-binding"


def _audit_request():
    """Minimal request stub for routes that record an audit IP."""
    return type("Req", (), {"client": type("Client", (), {"host": "127.0.0.1"})()})()


def _bound_state(**extra):
    """Build a stubbed parsed-state payload bound to _TEST_OAUTH_BINDING."""
    return {"bh": auth_route._hash_state_binding(_TEST_OAUTH_BINDING), **extra}


@contextlib.contextmanager
def _patch_settings(module: str, settings: object):
    """Patch ``module.get_settings`` and the Supabase gateway's settings together.

    Supabase configuration is read by ``ideago.http.supabase``; callers may also
    read their own settings, so both views must agree.
    """
    with contextlib.ExitStack() as stack:
        if hasattr(importlib.import_module(module), "get_settings"):
            stack.enter_context(patch(f"{module}.get_settings", return_value=settings))
        stack.enter_context(
            patch("ideago.http.supabase.get_settings", return_value=settings)
        )
        yield


@pytest.fixture(autouse=True)
def reset_runtime_state() -> None:
    rate_limit_module._rate_limit_store.clear()
    app_metrics.reset()
    auth_deps._clear_jwks_cache()
    session_cache.clear()
    # Shared HTTP clients are created lazily and cached in module globals. A test
    # that patches client construction can otherwise leave a mock installed for
    # the rest of the session, which shows up much later as a confusing
    # AttributeError during an unrelated lifespan shutdown.
    http_clients._supabase_client = None
    http_clients._external_client = None
    health_route._clear_probe_cache()
    with contextlib.suppress(RuntimeError):
        asyncio.run(deps.shutdown_runtime_state())
    deps._cache = None
    yield
    rate_limit_module._rate_limit_store.clear()
    app_metrics.reset()
    auth_deps._clear_jwks_cache()
    session_cache.clear()
    http_clients._supabase_client = None
    http_clients._external_client = None
    health_route._clear_probe_cache()
    with contextlib.suppress(RuntimeError):
        asyncio.run(deps.shutdown_runtime_state())
    deps._cache = None


@pytest.fixture
def client():
    auth_secret = "test-session-secret-0123456789abcdef"
    token = jwt.encode(
        {
            "sub": "test-user-id",
            "email": "test@example.com",
            "aud": "ideago-auth",
        },
        auth_secret,
        algorithm="HS256",
    )
    fake_settings = Settings(
        _env_file=None,
        environment="development",
        auth_session_secret=auth_secret,
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
    )
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        _patch_settings("ideago.api.dependencies", fake_settings),
        patch("ideago.api.app.get_settings", return_value=fake_settings),
        _patch_settings("ideago.api.routes.health", fake_settings),
        patch("ideago.http.supabase.is_configured", return_value=False),
    ):
        app = create_app()
        with TestClient(
            app,
            headers={
                "X-Requested-With": "IdeaGo",
                "Authorization": f"Bearer {token}",
            },
        ) as test_client:
            yield test_client


@pytest.mark.asyncio
async def test_shutdown_runtime_state_cancels_tasks_and_clears_maps() -> None:
    async def never_finishes() -> None:
        await asyncio.sleep(10)

    task = asyncio.create_task(never_finishes())
    deps._pipeline_task_registry.register("shutdown-report", task)
    deps._processing_dedup_registry.reservations["shutdown-query"] = "shutdown-report"
    deps.get_or_create_report_run("shutdown-report")

    await deps.shutdown_runtime_state()

    assert "shutdown-report" not in deps._pipeline_task_registry.tasks
    assert "shutdown-query" not in deps._processing_dedup_registry.reservations
    assert deps.get_report_run("shutdown-report") is None
    assert task.cancelled() or task.done()


def test_shutdown_runtime_state_handles_tasks_from_different_event_loop() -> None:
    async def never_finishes() -> None:
        await asyncio.sleep(10)

    foreign_loop = asyncio.new_event_loop()
    task = foreign_loop.create_task(never_finishes())
    foreign_loop.run_until_complete(asyncio.sleep(0))
    deps._pipeline_task_registry.register("foreign-loop-report", task)

    try:
        asyncio.run(deps.shutdown_runtime_state())
    finally:
        deps._pipeline_task_registry.tasks.clear()
        deps._processing_dedup_registry.reservations.clear()
        deps._report_run_registry.runs.clear()
        if not task.done():
            task.cancel()
            foreign_loop.run_until_complete(
                asyncio.gather(task, return_exceptions=True)
            )
        foreign_loop.close()

    assert "foreign-loop-report" not in deps._pipeline_task_registry.tasks


def test_health_endpoint(client) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "sources" not in data
    assert "dependencies" not in data


def test_analyze_endpoint_returns_report_id(client) -> None:
    response = client.post(
        "/api/v1/analyze",
        json={"query": "I want to build a markdown notes extension"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "report_id" in data
    assert len(data["report_id"]) > 0


def test_analyze_endpoint_validates_short_query(client) -> None:
    response = client.post("/api/v1/analyze", json={"query": "hi"})
    assert response.status_code == 422


def test_analyze_endpoint_rejects_garbage_query(client) -> None:
    response = client.post("/api/v1/analyze", json={"query": "12345 67890 !!!"})
    assert response.status_code == 422


def test_analyze_endpoint_normalizes_whitespace(client) -> None:
    response = client.post(
        "/api/v1/analyze",
        json={"query": "I  want   to  build   a   markdown   notes   tool"},
    )
    assert response.status_code == 200


def test_analyze_endpoint_accepts_non_latin_query(client) -> None:
    response = client.post(
        "/api/v1/analyze",
        json={"query": "一个可以自动整理会议纪要的AI工具"},
    )
    assert response.status_code == 200


def test_analyze_endpoint_deduplicates_concurrent_same_query(client) -> None:
    query = "I want to build a markdown notes extension for teams"
    start_barrier = threading.Barrier(parties=8)

    async def fake_run_pipeline(
        _query: str, _report_id: str, _user_id: str = "", **_kwargs: object
    ) -> None:
        await asyncio.sleep(1)

    with patch("ideago.api.routes.analyze._run_pipeline", new=fake_run_pipeline):

        def send_request() -> str:
            with contextlib.suppress(threading.BrokenBarrierError):
                start_barrier.wait(timeout=0.5)
            response = client.post("/api/v1/analyze", json={"query": query})
            assert response.status_code == 200
            return response.json()["report_id"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            report_ids = list(pool.map(lambda _i: send_request(), range(8)))

    assert len(set(report_ids)) == 1


def test_cancel_analysis_not_found(client) -> None:
    response = client.delete("/api/v1/reports/nonexistent-id/cancel")
    assert response.status_code == 404


def _make_test_report() -> ResearchReport:
    intent = Intent(
        keywords_en=["test"],
        app_type="web",
        target_scenario="test",
        search_queries=[SearchQuery(platform=Platform.GITHUB, queries=["test"])],
        cache_key="test_cache_key",
    )
    return ResearchReport(
        query="test idea",
        intent=intent,
        competitors=[
            Competitor(
                name="TestProduct",
                links=["https://test.com"],
                one_liner="A test product",
                source_platforms=[Platform.GITHUB],
                source_urls=["https://github.com/test/test"],
                relevance_score=0.8,
            )
        ],
        pain_signals=[
            PainSignal(
                theme="Slow onboarding",
                summary="Users repeatedly report setup friction.",
                intensity=0.81,
                frequency=0.72,
                evidence_urls=["https://test.com/evidence/pain"],
                source_platforms=[Platform.GITHUB],
            )
        ],
        commercial_signals=[
            CommercialSignal(
                theme="Budgeted demand",
                summary="Teams compare paid options for reliability.",
                intent_strength=0.74,
                monetization_hint="Team plan",
                evidence_urls=["https://test.com/evidence/commercial"],
                source_platforms=[Platform.GITHUB],
            )
        ],
        whitespace_opportunities=[
            WhitespaceOpportunity(
                title="SMB onboarding wedge",
                description="Focus on fast first-run activation.",
                target_segment="SMB teams",
                wedge="Guided setup in minutes",
                potential_score=0.77,
                confidence=0.68,
                supporting_evidence=["https://test.com/evidence/pain"],
            )
        ],
        opportunity_score=OpportunityScoreBreakdown(
            pain_intensity=0.8,
            solution_gap=0.73,
            commercial_intent=0.71,
            freshness=0.66,
            competition_density=0.42,
            score=0.72,
        ),
        market_summary="Test market summary.",
        go_no_go="Go",
        confidence=ConfidenceMetrics(
            sample_size=3,
            source_coverage=1,
            source_success_rate=1.0,
            source_diversity=1,
            evidence_density=0.6,
            recency_score=0.7,
            degradation_penalty=0.0,
            contradiction_penalty=0.0,
            reasons=["Evidence is concentrated but consistent."],
            score=71,
        ),
        evidence_summary=EvidenceSummary(
            top_evidence=["Users complain about onboarding friction."],
            evidence_items=[
                EvidenceItem(
                    title="Pain thread",
                    url="https://test.com/evidence/pain",
                    platform=Platform.GITHUB,
                    snippet="Setup still takes too long.",
                    category=EvidenceCategory.PAIN,
                    freshness_hint="2026-03-20T00:00:00+00:00",
                    matched_query="onboarding pain",
                    query_family="pain_discovery",
                )
            ],
            category_counts={"pain": 1},
            source_platforms=[Platform.GITHUB],
            freshness_distribution={"recent": 1},
            degraded_sources=[],
            uncertainty_notes=["Evidence is concentrated in early adopters."],
        ),
    )


def test_get_report_found(client, tmp_path) -> None:
    report = _make_test_report()
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)

    import asyncio

    asyncio.run(cache.put(report, user_id="test-user-id"))

    with (
        patch("ideago.api.dependencies._cache", cache),
        patch("ideago.api.dependencies.get_cache", return_value=cache),
    ):
        response = client.get(f"/api/v1/reports/{report.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["query"] == "test idea"
    assert len(data["competitors"]) == 1
    assert data["pain_signals"][0]["theme"] == "Slow onboarding"
    assert data["commercial_signals"][0]["theme"] == "Budgeted demand"
    assert data["whitespace_opportunities"][0]["wedge"] == "Guided setup in minutes"
    assert data["opportunity_score"]["score"] == pytest.approx(0.72)
    assert data["evidence_summary"]["category_counts"]["pain"] == 1
    assert data["confidence"]["source_diversity"] == 1
    assert data["confidence"]["reasons"] == ["Evidence is concentrated but consistent."]


def test_get_report_route_uses_explicit_v2_response_model() -> None:
    route = next(
        route
        for route in reports_route.router.routes
        if isinstance(route, APIRoute) and route.path == "/reports/{report_id}"
    )

    assert route.response_model is ReportDetailV2
    assert route.responses[202]["model"] is ReportRuntimeStatus


def test_get_report_uses_explicit_contract_mapping_without_model_dump(
    client, tmp_path
) -> None:
    report = _make_test_report()
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)

    asyncio.run(cache.put(report, user_id="test-user-id"))

    with (
        patch.object(
            ResearchReport,
            "model_dump",
            side_effect=AssertionError("model_dump should not be used"),
        ),
        patch.object(cache, "get_by_id", AsyncMock(return_value=report)),
        patch("ideago.api.dependencies._cache", cache),
        patch("ideago.api.dependencies.get_cache", return_value=cache),
        patch("ideago.api.routes.reports.get_cache", return_value=cache),
    ):
        response = client.get(f"/api/v1/reports/{report.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == report.id
    assert data["recommendation_type"] == report.recommendation_type.value


def test_get_report_processing_returns_202_runtime_status(client, tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "processing-report-detail"
    asyncio.run(
        cache.put_status(
            report_id,
            "processing",
            "query text",
            user_id="test-user-id",
        )
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        response = client.get(f"/api/v1/reports/{report_id}")

    assert response.status_code == 202
    payload = response.json()
    assert payload["status"] == "processing"
    assert payload["report_id"] == report_id
    assert payload["query"] == "query text"
    assert payload["query"] == "query text"


def test_get_report_not_found(client) -> None:
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_report_user_id = AsyncMock(return_value="test-user-id")
    mock_cache.get_by_id = AsyncMock(return_value=None)
    mock_cache.get_status = AsyncMock(return_value=None)

    with patch("ideago.api.routes.reports.get_cache", return_value=mock_cache):
        response = client.get("/api/v1/reports/nonexistent-id")
    assert response.status_code == 404


def test_get_report_status_complete(client, tmp_path) -> None:
    report = _make_test_report()
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    asyncio.run(cache.put(report, user_id="test-user-id"))

    with (
        patch("ideago.api.dependencies._cache", cache),
        patch("ideago.api.dependencies.get_cache", return_value=cache),
    ):
        response = client.get(f"/api/v1/reports/{report.id}/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "complete"
    assert payload["report_id"] == report.id
    assert payload["query"] == report.query


def test_get_report_status_reads_runtime_status_payload(client, tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "report-failed-status"
    asyncio.run(
        cache.put_status(
            report_id,
            "failed",
            "query text",
            error_code="PIPELINE_FAILURE",
            message="Pipeline failed. Please retry.",
            user_id="test-user-id",
        )
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        response = client.get(f"/api/v1/reports/{report_id}/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "failed"
    assert payload["report_id"] == report_id
    assert payload["error_code"] == "PIPELINE_FAILURE"
    assert payload["message"] == "Pipeline failed. Please retry."
    assert payload["query"] == "query text"


def test_get_report_status_not_found(client, tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    app_metrics.reset()

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        response = client.get("/api/v1/reports/nonexistent-id/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "not_found"
    assert payload["report_id"] == "nonexistent-id"
    metrics = app_metrics.snapshot()
    assert metrics["event_counts"]["report_status_not_found"] == 1
    assert metrics["event_reasons"]["report_status_not_found"] == {"missing_owner": 1}


def test_get_report_status_not_found_when_status_has_no_owner(client, tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "status-without-owner"
    app_metrics.reset()
    asyncio.run(cache.put_status(report_id, "processing", "query text", user_id=""))

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        response = client.get(f"/api/v1/reports/{report_id}/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "not_found"
    assert payload["report_id"] == report_id
    metrics = app_metrics.snapshot()
    assert metrics["event_counts"]["report_status_not_found"] == 1
    assert metrics["event_reasons"]["report_status_not_found"] == {"missing_owner": 1}


def test_get_report_status_processing_from_runtime_map(client, tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "processing-report"
    deps._processing_dedup_registry.reservations["query-hash"] = report_id
    asyncio.run(
        cache.put_status(report_id, "processing", "query text", user_id="test-user-id")
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        response = client.get(f"/api/v1/reports/{report_id}/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "processing"
    assert payload["report_id"] == report_id


def test_get_report_status_cancelled_from_status_file(client, tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "cancelled-report"
    asyncio.run(
        cache.put_status(
            report_id,
            "cancelled",
            "query text",
            error_code="PIPELINE_CANCELLED",
            message="Analysis cancelled by user",
            user_id="test-user-id",
        )
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        response = client.get(f"/api/v1/reports/{report_id}/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "cancelled"
    assert payload["report_id"] == report_id
    assert payload["error_code"] == "PIPELINE_CANCELLED"


def test_get_report_status_returns_503_when_report_lookup_degrades(client) -> None:
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_report_user_id = AsyncMock(return_value="test-user-id")
    mock_cache.get_status = AsyncMock(return_value=None)
    mock_cache.get_by_id = AsyncMock(
        side_effect=DependencyUnavailableError(
            "report_lookup_failed", dependency="supabase_reports"
        )
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=mock_cache):
        response = client.get("/api/v1/reports/report-123/status")

    assert response.status_code == 503
    payload = response.json()
    assert payload["error"]["code"] == "DEPENDENCY_UNAVAILABLE"


def test_list_reports(client) -> None:
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_report_user_id = AsyncMock(return_value="test-user-id")
    mock_cache.get_status = AsyncMock(return_value=None)
    mock_cache.list_reports = AsyncMock(
        return_value=(
            [
                ReportIndex(
                    report_id="abc",
                    query="test idea",
                    cache_key="k",
                    created_at=datetime.now(UTC),
                    competitor_count=3,
                )
            ],
            False,
            1,
        )
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=mock_cache):
        response = client.get("/api/v1/reports")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["has_next"] is False
    assert len(data["items"]) == 1
    assert data["items"][0]["query"] == "test idea"
    mock_cache.list_reports.assert_awaited_once_with(
        limit=20,
        offset=0,
        user_id="test-user-id",
        q="",
    )


def test_list_reports_with_pagination_query_params(client) -> None:
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_report_user_id = AsyncMock(return_value="test-user-id")
    mock_cache.get_status = AsyncMock(return_value=None)
    mock_cache.list_reports = AsyncMock(
        return_value=(
            [
                ReportIndex(
                    report_id="paginated-id",
                    query="paged idea",
                    cache_key="k",
                    created_at=datetime.now(UTC),
                    competitor_count=1,
                )
            ],
            True,
            None,
        )
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=mock_cache):
        response = client.get("/api/v1/reports?limit=1&offset=20")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 0
    assert payload["has_next"] is True
    assert len(payload["items"]) == 1
    assert payload["items"][0]["id"] == "paginated-id"
    mock_cache.list_reports.assert_awaited_once_with(
        limit=1,
        offset=20,
        user_id="test-user-id",
        q="",
    )


def test_delete_report(client) -> None:
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_report_user_id = AsyncMock(return_value="test-user-id")
    mock_cache.get_status = AsyncMock(return_value=None)
    mock_cache.delete = AsyncMock(return_value=True)

    with patch("ideago.api.routes.reports.get_cache", return_value=mock_cache):
        response = client.delete("/api/v1/reports/some-id")
    assert response.status_code == 200


def test_delete_report_succeeds_when_status_cleanup_degrades(client) -> None:
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_report_user_id = AsyncMock(return_value="test-user-id")
    mock_cache.get_status = AsyncMock(return_value=None)
    mock_cache.delete = AsyncMock(return_value=True)
    mock_cache.remove_status = AsyncMock(
        side_effect=DependencyUnavailableError(
            "report_status_cleanup_failed", dependency="supabase_report_status"
        )
    )

    with patch("ideago.api.routes.reports.get_cache", return_value=mock_cache):
        response = client.delete("/api/v1/reports/some-id")

    assert response.status_code == 200
    assert response.json() == {"status": "deleted"}


def test_delete_report_not_found(client) -> None:
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_report_user_id = AsyncMock(return_value="test-user-id")
    mock_cache.get_status = AsyncMock(return_value=None)
    mock_cache.delete = AsyncMock(return_value=False)

    with patch("ideago.api.routes.reports.get_cache", return_value=mock_cache):
        response = client.delete("/api/v1/reports/nonexistent")
    assert response.status_code == 404


def test_export_report(client, tmp_path) -> None:
    report = _make_test_report()
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)

    import asyncio

    asyncio.run(cache.put(report, user_id="test-user-id"))

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        response = client.get(f"/api/v1/reports/{report.id}/export")
    assert response.status_code == 200
    assert "text/markdown" in response.headers["content-type"]
    assert "Source Intelligence Report" in response.text
    assert "Recommendation" in response.text
    assert "Why Now" in response.text
    assert "Pain Signals" in response.text
    assert "Commercial Signals" in response.text
    assert "Whitespace Opportunities" in response.text
    assert "Competitors" in response.text
    assert "Evidence" in response.text
    assert "Confidence" in response.text
    assert "Evidence And Confidence" not in response.text
    assert "TestProduct" in response.text


def test_linuxdo_start_redirects_to_authorize_url(client) -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "linuxdo_client_id": "ld-client",
            "linuxdo_authorize_url": "https://connect.linux.do/oauth2/authorize",
            "linuxdo_scope": "openid profile email",
            "auth_session_secret": "state-secret-state-secret-state-secret",
            "frontend_app_url": "https://ideago.simonsun.cc",
            "turnstile_secret_key": "turnstile-secret",
        },
    )()
    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth._verify_turnstile_token",
            new=AsyncMock(return_value=True),
        ),
    ):
        response = client.post(
            "/api/v1/auth/linuxdo/start",
            headers={"X-Requested-With": "IdeaGo"},
            json={
                "redirect_to": "https://ideago.simonsun.cc/auth/callback",
                "captcha_token": "test-token",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("https://connect.linux.do/oauth2/authorize?")
    assert "client_id=ld-client" in location
    assert "redirect_uri=" in location
    assert "state=" in location


def test_linuxdo_start_prefetch_returns_authorize_url_json(client) -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "linuxdo_client_id": "ld-client",
            "linuxdo_authorize_url": "https://connect.linux.do/oauth2/authorize",
            "linuxdo_scope": "openid profile email",
            "auth_session_secret": "state-secret-state-secret-state-secret",
            "frontend_app_url": "https://ideago.simonsun.cc",
            "turnstile_secret_key": "turnstile-secret",
        },
    )()
    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth._verify_turnstile_token",
            new=AsyncMock(return_value=True),
        ),
    ):
        response = client.post(
            "/api/v1/auth/linuxdo/start",
            headers={"X-Requested-With": "IdeaGo"},
            json={
                "redirect_to": "https://ideago.simonsun.cc/auth/callback",
                "captcha_token": "test-token",
                "prefetch": True,
            },
            follow_redirects=False,
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["url"].startswith("https://connect.linux.do/oauth2/authorize?")
    assert "client_id=ld-client" in payload["url"]
    assert "state=" in payload["url"]


def test_linuxdo_start_requires_captcha_token(client) -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "linuxdo_client_id": "ld-client",
            "linuxdo_authorize_url": "https://connect.linux.do/oauth2/authorize",
            "linuxdo_scope": "openid profile email",
            "auth_session_secret": "state-secret-state-secret-state-secret",
            "frontend_app_url": "https://ideago.simonsun.cc",
            "turnstile_secret_key": "turnstile-secret",
        },
    )()
    with patch("ideago.api.routes.auth.get_settings", return_value=fake_settings):
        response = client.post(
            "/api/v1/auth/linuxdo/start",
            headers={"X-Requested-With": "IdeaGo"},
            json={"redirect_to": "https://ideago.simonsun.cc/auth/callback"},
            follow_redirects=False,
        )

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["message"] == "Missing captcha token"


def test_linuxdo_start_prefetch_returns_error_payload_for_invalid_captcha(
    client,
) -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "linuxdo_client_id": "ld-client",
            "linuxdo_authorize_url": "https://connect.linux.do/oauth2/authorize",
            "linuxdo_scope": "openid profile email",
            "auth_session_secret": "state-secret-state-secret-state-secret",
            "frontend_app_url": "https://ideago.simonsun.cc",
            "turnstile_secret_key": "turnstile-secret",
        },
    )()
    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth._verify_turnstile_token",
            new=AsyncMock(return_value=False),
        ),
    ):
        response = client.post(
            "/api/v1/auth/linuxdo/start",
            headers={"X-Requested-With": "IdeaGo"},
            json={
                "redirect_to": "https://ideago.simonsun.cc/auth/callback",
                "captcha_token": "bad-token",
                "prefetch": True,
            },
            follow_redirects=False,
        )

    assert response.status_code == 401
    body = response.json()
    assert body["error"]["message"] == "Invalid captcha token"


def test_linuxdo_start_prefers_cf_connecting_ip_for_turnstile_when_proxy_trusted(
    client,
) -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "linuxdo_client_id": "ld-client",
            "linuxdo_authorize_url": "https://connect.linux.do/oauth2/authorize",
            "linuxdo_scope": "openid profile email",
            "auth_session_secret": "state-secret-state-secret-state-secret",
            "frontend_app_url": "https://ideago.cc",
            "turnstile_secret_key": "turnstile-secret",
            "trust_proxy_headers": True,
        },
    )()
    verify_mock = AsyncMock(return_value=True)
    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch("ideago.api.routes.auth._verify_turnstile_token", new=verify_mock),
    ):
        response = client.post(
            "/api/v1/auth/linuxdo/start",
            headers={
                "X-Requested-With": "IdeaGo",
                "CF-Connecting-IP": "203.0.113.42",
            },
            json={
                "redirect_to": "https://ideago.cc/auth/callback",
                "captcha_token": "test-token",
                "prefetch": True,
            },
            follow_redirects=False,
        )

    assert response.status_code == 200
    verify_mock.assert_awaited_once_with(
        token="test-token",
        remote_ip="203.0.113.42",
    )


def test_linuxdo_callback_sets_cookie_and_redirects_to_callback(client) -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "frontend_app_url": "https://ideago.simonsun.cc",
            "auth_session_secret": "state-secret-state-secret-state-secret",
        },
    )()
    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth._parse_state_token",
            return_value={
                # The callback now requires the browser to prove it started the
                # handshake, so the stubbed state must carry the binding hash.
                "bh": auth_route._hash_state_binding(_TEST_OAUTH_BINDING),
                "redirect_to": "https://ideago.simonsun.cc/auth/callback",
            },
        ),
        patch(
            "ideago.api.routes.auth._exchange_linuxdo_code",
            new=AsyncMock(return_value="linuxdo-token"),
        ),
        patch(
            "ideago.api.routes.auth._fetch_linuxdo_userinfo",
            new=AsyncMock(
                return_value={
                    "id": 123,
                    "email": "user@example.com",
                    "username": "user",
                }
            ),
        ),
        patch(
            "ideago.api.routes.auth.ensure_profile_exists",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.auth.create_auth_session",
            new=AsyncMock(return_value="session-1"),
        ),
        patch("ideago.api.routes.auth._issue_auth_token", return_value="ideago-token"),
    ):
        client.cookies.set(OAUTH_STATE_COOKIE_NAME, _TEST_OAUTH_BINDING)
        response = client.get(
            "/api/v1/auth/linuxdo/callback?code=ok&state=good",
            follow_redirects=False,
        )

    assert response.status_code == 302
    location = response.headers["location"]
    assert location == "https://ideago.simonsun.cc/auth/callback"
    set_cookie = response.headers.get("set-cookie", "")
    assert "ideago_session=ideago-token" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie


def test_auth_me_accepts_backend_session_jwt() -> None:
    token = jwt.encode(
        {
            "sub": "f0f581f8-f6e4-47a9-9162-d53eabc8dd9a",
            "email": "linuxdo@example.com",
            "aud": "ideago-auth",
        },
        "session-secret-session-secret-012345",
        algorithm="HS256",
    )
    fake_settings = type(
        "Settings",
        (),
        {
            "auth_session_secret": "session-secret-session-secret-012345",
            "supabase_url": "",
            "supabase_anon_key": "",
        },
    )()
    with patch("ideago.auth.dependencies.get_settings", return_value=fake_settings):
        app = create_app()
        with TestClient(app, headers={"X-Requested-With": "IdeaGo"}) as test_client:
            response = test_client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "f0f581f8-f6e4-47a9-9162-d53eabc8dd9a"
    assert payload["email"] == "linuxdo@example.com"


def test_frontend_callback_url_prefers_configured_frontend_url() -> None:
    request = type("Req", (), {"base_url": "https://api.example.com/"})()
    fake_settings = type(
        "Settings", (), {"frontend_app_url": "https://app.example.com"}
    )()

    with patch("ideago.api.routes.auth.get_settings", return_value=fake_settings):
        assert (
            auth_route._frontend_callback_url(request)
            == "https://app.example.com/auth/callback"
        )


def test_frontend_callback_url_falls_back_to_request_base_url() -> None:
    request = type("Req", (), {"base_url": "https://api.example.com/"})()
    fake_settings = type("Settings", (), {"frontend_app_url": ""})()

    with patch("ideago.api.routes.auth.get_settings", return_value=fake_settings):
        assert (
            auth_route._frontend_callback_url(request)
            == "https://api.example.com/auth/callback"
        )


def test_is_safe_redirect_accepts_only_same_frontend_scheme_and_host() -> None:
    fake_settings = type(
        "Settings", (), {"frontend_app_url": "https://app.example.com"}
    )()

    with patch("ideago.api.routes.auth.get_settings", return_value=fake_settings):
        assert auth_route._is_safe_redirect("https://app.example.com/auth/callback")
        assert not auth_route._is_safe_redirect("http://app.example.com/auth/callback")
        assert not auth_route._is_safe_redirect("javascript:alert(1)")
        assert not auth_route._is_safe_redirect("https://evil.example.com/callback")


def test_build_and_parse_state_token_round_trip() -> None:
    fake_settings = type("Settings", (), {"auth_session_secret": "x" * 32})()

    with patch("ideago.api.routes.auth.get_settings", return_value=fake_settings):
        token, binding = auth_route._build_state_token(
            redirect_to="https://app.example.com/auth/callback"
        )
        payload = auth_route._parse_state_token(token)

    assert payload["redirect_to"] == "https://app.example.com/auth/callback"
    assert payload["aud"] == "ideago-linuxdo-state"
    assert payload["bh"] == auth_route._hash_state_binding(binding)


def test_build_state_token_requires_auth_session_secret() -> None:
    fake_settings = type("Settings", (), {"auth_session_secret": ""})()

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        pytest.raises(HTTPException) as exc,
    ):
        auth_route._build_state_token(
            redirect_to="https://app.example.com/auth/callback"
        )

    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_exchange_linuxdo_code_success_failure_and_missing_token() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "linuxdo_client_id": "client",
            "linuxdo_client_secret": "secret",
            "linuxdo_token_url": "https://connect.linux.do/token",
        },
    )()
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload={"access_token": "linuxdo-token"}),
            _AdminFakeResponse(400, payload={"error": "bad"}),
            _AdminFakeResponse(200, payload={"token_type": "bearer"}),
        ]
    )

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth.get_external_client",
            return_value=(fake_client),
        ),
    ):
        assert (
            await auth_route._exchange_linuxdo_code(
                code="ok",
                redirect_uri="https://api.example.com/callback",
            )
            == "linuxdo-token"
        )
        with pytest.raises(HTTPException) as bad_status:
            await auth_route._exchange_linuxdo_code(
                code="bad",
                redirect_uri="https://api.example.com/callback",
            )
        with pytest.raises(HTTPException) as missing_token:
            await auth_route._exchange_linuxdo_code(
                code="missing",
                redirect_uri="https://api.example.com/callback",
            )

    assert bad_status.value.status_code == 400
    assert missing_token.value.status_code == 400


@pytest.mark.asyncio
async def test_fetch_linuxdo_userinfo_success_and_errors() -> None:
    fake_settings = type(
        "Settings",
        (),
        {"linuxdo_userinfo_url": "https://connect.linux.do/api/user"},
    )()
    fake_client = AsyncMock()
    fake_client.get = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload={"id": 1, "email": "u@example.com"}),
            _AdminFakeResponse(400, payload={"error": "bad"}),
            _AdminFakeResponse(200, payload=["bad"]),
        ]
    )

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth.get_external_client",
            return_value=(fake_client),
        ),
    ):
        data = await auth_route._fetch_linuxdo_userinfo("ok")
        with pytest.raises(HTTPException) as bad_status:
            await auth_route._fetch_linuxdo_userinfo("bad")
        with pytest.raises(HTTPException) as bad_payload:
            await auth_route._fetch_linuxdo_userinfo("weird")

    assert data["id"] == 1
    assert bad_status.value.status_code == 400
    assert bad_payload.value.status_code == 400


def test_extract_linuxdo_identity_handles_missing_email_and_missing_id() -> None:
    linuxdo_id, email, display_name = auth_route._extract_linuxdo_identity(
        {"id": 123, "username": "alice"}
    )

    assert linuxdo_id == "123"
    assert email == "alice@linux.do"
    assert display_name == "alice"

    with pytest.raises(HTTPException) as exc:
        auth_route._extract_linuxdo_identity({"email": "x@example.com"})

    assert exc.value.status_code == 400


def test_build_internal_user_id_is_deterministic() -> None:
    assert auth_route._build_internal_user_id(
        "abc"
    ) == auth_route._build_internal_user_id("abc")


def test_issue_auth_token_success_and_missing_secret() -> None:
    good_settings = type(
        "Settings",
        (),
        {"auth_session_secret": "y" * 32, "auth_session_expire_hours": 24},
    )()
    bad_settings = type("Settings", (), {"auth_session_secret": ""})()

    with patch("ideago.api.routes.auth.get_settings", return_value=good_settings):
        token = auth_route._issue_auth_token(
            user_id="uid",
            email="u@example.com",
            provider="linuxdo",
        )
        decoded = jwt.decode(
            token,
            good_settings.auth_session_secret,
            algorithms=["HS256"],
            audience="ideago-auth",
        )

    assert decoded["sub"] == "uid"

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=bad_settings),
        pytest.raises(HTTPException) as exc,
    ):
        auth_route._issue_auth_token(
            user_id="uid", email="u@example.com", provider="linuxdo"
        )

    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_refresh_token_success_and_error_paths() -> None:
    fake_settings = type(
        "Settings",
        (),
        {"auth_session_secret": "z" * 32, "auth_session_expire_hours": 24},
    )()
    valid_token = jwt.encode(
        {
            "sub": "uid",
            "email": "u@example.com",
            "provider": "linuxdo",
            "sid": "session-1",
            "aud": "ideago-auth",
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
        },
        fake_settings.auth_session_secret,
        algorithm="HS256",
    )
    stale_token = jwt.encode(
        {
            "sub": "uid",
            "email": "u@example.com",
            "provider": "linuxdo",
            "sid": "session-1",
            "aud": "ideago-auth",
            "exp": int((datetime.now(UTC) - timedelta(days=10)).timestamp()),
        },
        fake_settings.auth_session_secret,
        algorithm="HS256",
    )
    good_request = type(
        "Req",
        (),
        {"headers": {"Authorization": f"Bearer {valid_token}"}, "cookies": {}},
    )()
    empty_request = type("Req", (), {"headers": {}, "cookies": {}})()
    stale_request = type(
        "Req",
        (),
        {"headers": {"Authorization": f"Bearer {stale_token}"}, "cookies": {}},
    )()
    invalid_request = type(
        "Req", (), {"headers": {"Authorization": "Bearer invalid"}, "cookies": {}}
    )()

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth.get_profile",
            new=AsyncMock(return_value={"id": "uid", "display_name": "Alice"}),
        ),
        patch(
            "ideago.api.routes.auth.is_auth_session_active",
            new=AsyncMock(return_value=True),
        ),
    ):
        refreshed_response = Response()
        refreshed = await auth_route.refresh_token(good_request, refreshed_response)
        with pytest.raises(HTTPException) as missing:
            await auth_route.refresh_token(empty_request, Response())
        with pytest.raises(HTTPException) as invalid:
            await auth_route.refresh_token(invalid_request, Response())
        with pytest.raises(HTTPException) as stale:
            await auth_route.refresh_token(stale_request, Response())

    assert "access_token" in refreshed
    assert "ideago_session=" in refreshed_response.headers.get("set-cookie", "")
    assert missing.value.status_code == 401
    assert invalid.value.status_code == 401
    assert stale.value.status_code == 401


@pytest.mark.asyncio
async def test_refresh_token_rejects_deleted_custom_session_user() -> None:
    fake_settings = type(
        "Settings",
        (),
        {"auth_session_secret": "z" * 32, "auth_session_expire_hours": 24},
    )()
    valid_token = jwt.encode(
        {
            "sub": "deleted-user",
            "email": "u@example.com",
            "provider": "linuxdo",
            "sid": "session-1",
            "aud": "ideago-auth",
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
        },
        fake_settings.auth_session_secret,
        algorithm="HS256",
    )
    request = type(
        "Req",
        (),
        {"headers": {"Authorization": f"Bearer {valid_token}"}, "cookies": {}},
    )()

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth.get_profile",
            new=AsyncMock(return_value={"error": "profile_not_found"}),
        ),
        patch(
            "ideago.api.routes.auth.is_auth_session_active",
            new=AsyncMock(return_value=True),
        ),
        pytest.raises(HTTPException) as exc,
    ):
        await auth_route.refresh_token(request, Response())

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_refresh_token_surfaces_profile_dependency_failures() -> None:
    fake_settings = type(
        "Settings",
        (),
        {"auth_session_secret": "z" * 32, "auth_session_expire_hours": 24},
    )()
    valid_token = jwt.encode(
        {
            "sub": "uid",
            "email": "u@example.com",
            "provider": "linuxdo",
            "sid": "session-1",
            "aud": "ideago-auth",
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
        },
        fake_settings.auth_session_secret,
        algorithm="HS256",
    )
    request = type(
        "Req",
        (),
        {"headers": {"Authorization": f"Bearer {valid_token}"}, "cookies": {}},
    )()

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.routes.auth.get_profile",
            new=AsyncMock(return_value={"error": "profile_fetch_failed"}),
        ),
        pytest.raises(auth_route.AppError) as exc,
    ):
        await auth_route.refresh_token(request, Response())

    assert exc.value.status_code == 503
    assert exc.value.detail == {
        "code": "DEPENDENCY_UNAVAILABLE",
        "message": "Profile service temporarily unavailable",
        "dependency": "supabase_profiles",
        "reason": "profile_fetch_failed",
    }


@pytest.mark.asyncio
async def test_auth_profile_and_delete_account_error_paths() -> None:
    user = auth_route.AuthUser(id="uid", email="u@example.com")
    request = type(
        "Req",
        (),
        {
            "client": type("Client", (), {"host": "127.0.0.1"})(),
            "headers": {},
            "cookies": {OAUTH_STATE_COOKIE_NAME: _TEST_OAUTH_BINDING},
        },
    )()
    app_metrics.reset()

    with (
        patch(
            "ideago.api.routes.auth.ensure_profile_exists",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.auth.get_profile",
            new=AsyncMock(return_value={"error": "profile_fetch_failed"}),
        ),
        pytest.raises(auth_route.AppError) as profile_exc,
    ):
        await auth_route.get_my_profile(user)

    with (
        patch(
            "ideago.api.routes.auth.delete_user_account",
            new=AsyncMock(
                return_value={
                    "error": "partial_failure",
                    "phase": "billing_cleanup",
                    "details": ["subscription_cancel_failed"],
                    "cleanup": {
                        "domain_data": "pending",
                        "billing": "failed",
                        "auth_identity": "pending",
                        "profile": "rolled_back",
                    },
                }
            ),
        ),
        patch("ideago.api.routes.auth.log_audit_event", new=AsyncMock()) as audit_log,
        pytest.raises(AppError) as delete_exc,
    ):
        await auth_route.delete_account(request, Response(), user)

    assert profile_exc.value.status_code == 503
    assert profile_exc.value.detail == {
        "code": "DEPENDENCY_UNAVAILABLE",
        "message": "Profile service temporarily unavailable",
        "dependency": "supabase_profiles",
        "reason": "profile_fetch_failed",
    }
    assert delete_exc.value.status_code == 500
    assert "billing_cleanup" in delete_exc.value.detail["message"]
    assert delete_exc.value.detail["phase"] == "billing_cleanup"
    # Internal table names / upstream codes are no longer echoed to the client;
    # they go to logs and audit, correlated by incident_id.
    assert "details" not in delete_exc.value.detail
    assert delete_exc.value.detail["incident_id"]
    assert delete_exc.value.detail["cleanup"] == {
        "domain_data": "pending",
        "billing": "failed",
        "auth_identity": "pending",
        "profile": "rolled_back",
    }
    assert audit_log.await_count == 1
    audit_metadata = audit_log.await_args.kwargs["metadata"]
    # The audit trail keeps the internals the client no longer receives, plus the
    # incident id that ties the two together.
    assert audit_metadata["incident_id"] == delete_exc.value.detail["incident_id"]
    assert {k: v for k, v in audit_metadata.items() if k != "incident_id"} == {
        "outcome": "failed",
        "phase": "billing_cleanup",
        "details": ["subscription_cancel_failed"],
        "cleanup": {
            "domain_data": "pending",
            "billing": "failed",
            "auth_identity": "pending",
            "profile": "rolled_back",
        },
    }
    metrics = app_metrics.snapshot()
    assert metrics["event_counts"]["account_delete_failed"] == 1
    assert metrics["event_reasons"]["account_delete_failed"] == {"billing_cleanup": 1}


@pytest.mark.asyncio
async def test_auth_callback_quota_and_profile_success_paths() -> None:
    request = type(
        "Req",
        (),
        {
            "base_url": "https://api.example.com/",
            "client": type("Client", (), {"host": "127.0.0.1"})(),
            "url_for": lambda self, name: (
                "https://api.example.com/api/v1/auth/linuxdo/callback"
            ),
            "headers": {},
            "cookies": {OAUTH_STATE_COOKIE_NAME: _TEST_OAUTH_BINDING},
        },
    )()
    fake_settings = type(
        "Settings",
        (),
        {
            "frontend_app_url": "https://app.example.com",
            "auth_session_secret": "state-secret-state-secret-state-secret",
        },
    )()

    with patch("ideago.api.routes.auth.get_settings", return_value=fake_settings):
        bad_state = await auth_route.linuxdo_callback(request, code="ok", state=None)
        # Real state here (not a stub), so present the binding it actually minted;
        # otherwise the callback correctly rejects it before the missing-code check.
        real_state, real_binding = auth_route._build_state_token(
            redirect_to="https://app.example.com/auth/callback"
        )
        request.cookies[OAUTH_STATE_COOKIE_NAME] = real_binding
        bad_code = await auth_route.linuxdo_callback(
            request,
            code=None,
            state=real_state,
            error=None,
            error_description=None,
        )
        request.cookies[OAUTH_STATE_COOKIE_NAME] = _TEST_OAUTH_BINDING

    assert "Missing+OAuth+state" in bad_state.headers["location"]
    assert "Missing+authorization+code" in bad_code.headers["location"]

    user = auth_route.AuthUser(id="uid", email="u@example.com")
    delete_response = Response()
    with (
        patch(
            "ideago.api.routes.auth.ensure_profile_exists",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.auth.get_quota_info",
            new=AsyncMock(return_value={"plan": "pro", "usage_count": 1}),
        ),
        patch(
            "ideago.api.routes.auth.get_profile",
            new=AsyncMock(return_value={"display_name": "Alice"}),
        ),
        patch(
            "ideago.api.routes.auth.update_profile",
            new=AsyncMock(return_value={"display_name": "Bob", "bio": "Hi"}),
        ),
        patch(
            "ideago.api.routes.auth.delete_user_account",
            new=AsyncMock(
                return_value={
                    "status": "deleted",
                    "cleanup": {
                        "domain_data": "deleted",
                        "billing": "skipped",
                        "auth_identity": "deleted",
                        "profile": "deleted",
                    },
                }
            ),
        ),
        patch("ideago.api.routes.auth.log_audit_event", new=AsyncMock()) as audit_log,
    ):
        quota = await auth_route.get_user_quota(user)
        profile = await auth_route.get_my_profile(user)
        updated = await auth_route.update_my_profile(
            auth_route.ProfileUpdatePayload(display_name=" Bob ", bio=" Hi "),
            user,
        )
        deleted = await auth_route.delete_account(request, delete_response, user)

    assert quota["plan"] == "pro"
    assert profile["display_name"] == "Alice"
    assert updated["display_name"] == "Bob"
    assert updated["bio"] == "Hi"
    assert deleted == {
        "status": "deleted",
        "cleanup": {
            "domain_data": "deleted",
            "billing": "skipped",
            "auth_identity": "deleted",
            "profile": "deleted",
        },
    }
    metadata = audit_log.await_args.kwargs["metadata"]
    assert "email" not in metadata
    assert metadata["cleanup"] == {
        "domain_data": "deleted",
        "billing": "skipped",
        "auth_identity": "deleted",
        "profile": "deleted",
    }
    set_cookie = delete_response.headers.get("set-cookie", "")
    assert "ideago_session=" in set_cookie
    assert "Max-Age=0" in set_cookie


def test_notification_sender_singleton_default() -> None:
    notification_service._sender = None
    first = notification_service.get_notification_sender()
    second = notification_service.get_notification_sender()
    assert isinstance(first, notification_service.LogNotificationSender)
    assert first is second


@pytest.mark.asyncio
async def test_stream_reconnect_replays_history_and_terminal_event() -> None:
    report_id = "report-reconnect"
    run_state = deps.get_or_create_report_run(report_id)
    await run_state.publish(
        PipelineEvent(
            type=EventType.INTENT_PARSED,
            stage="intent_parsing",
            message="Analyzing idea",
        )
    )

    first_stream = analyze_route._stream_events(report_id)
    first_event = await anext(first_stream)
    assert first_event["event"] == EventType.INTENT_PARSED.value
    await first_stream.aclose()

    await run_state.publish(
        PipelineEvent(
            type=EventType.SOURCE_COMPLETED,
            stage="github_search",
            message="Found 2 results from github",
            data={"platform": "github", "count": 2},
        )
    )
    await run_state.publish(
        PipelineEvent(
            type=EventType.REPORT_READY,
            stage="complete",
            message="Report ready",
        )
    )

    reconnect_stream = analyze_route._stream_events(report_id)
    replayed_events = [
        (await anext(reconnect_stream))["event"],
        (await anext(reconnect_stream))["event"],
        (await anext(reconnect_stream))["event"],
    ]
    assert replayed_events[-1] == EventType.REPORT_READY.value
    assert EventType.SOURCE_COMPLETED.value in replayed_events
    await reconnect_stream.aclose()


@pytest.mark.asyncio
async def test_stream_status_only_processing_keeps_ping_until_complete() -> None:
    report_id = "report-status-only-processing"
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_status = AsyncMock(
        side_effect=[
            {"status": "processing"},
            {"status": "processing"},
            {"status": "complete"},
            {"status": "complete"},
        ]
    )
    sleep_mock = AsyncMock(return_value=None)

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=mock_cache),
        patch("ideago.api.routes.analyze.asyncio.sleep", new=sleep_mock),
        patch(
            "ideago.api.routes.analyze.is_processing_report",
            new=AsyncMock(return_value=True),
        ),
    ):
        stream = analyze_route._stream_events(report_id)
        first = await anext(stream)
        second = await anext(stream)
        terminal = await anext(stream)
        await stream.aclose()

    assert first["event"] == "ping"
    assert second["event"] == "ping"
    assert terminal["event"] == EventType.REPORT_READY.value
    assert sleep_mock.await_count == 2


@pytest.mark.asyncio
async def test_stream_status_only_processing_emits_failed_terminal_event() -> None:
    report_id = "report-status-only-failed"
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_status = AsyncMock(
        side_effect=[
            {"status": "processing"},
            {
                "status": "failed",
                "error_code": "PIPELINE_FAILURE",
                "message": "Pipeline failed. Please retry.",
            },
            {
                "status": "failed",
                "error_code": "PIPELINE_FAILURE",
                "message": "Pipeline failed. Please retry.",
            },
        ]
    )
    sleep_mock = AsyncMock(return_value=None)

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=mock_cache),
        patch("ideago.api.routes.analyze.asyncio.sleep", new=sleep_mock),
        patch(
            "ideago.api.routes.analyze.is_processing_report",
            new=AsyncMock(return_value=True),
        ),
    ):
        stream = analyze_route._stream_events(report_id)
        first = await anext(stream)
        terminal = await anext(stream)
        await stream.aclose()

    assert first["event"] == "ping"
    assert terminal["event"] == EventType.ERROR.value
    assert sleep_mock.await_count == 1


@pytest.mark.asyncio
async def test_stream_status_only_processing_times_out_with_terminal_error() -> None:
    """Status-only streaming gives up after the wait ceiling, cheaply.

    The poll used to run at a fixed 2s interval, so a single viewer waiting out
    the 180s ceiling issued 90 PostgREST status reads. Backoff keeps the same
    ceiling for a fraction of the request volume; this test pins both the
    terminal behaviour and the cost.
    """
    report_id = "report-status-only-stale-processing"
    mock_cache = AsyncMock(spec=FileCache)
    mock_cache.get_status = AsyncMock(return_value={"status": "processing"})
    slept: list[float] = []

    async def _record_sleep(delay):
        slept.append(delay)

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=mock_cache),
        patch("ideago.api.routes.analyze.asyncio.sleep", new=_record_sleep),
        patch(
            "ideago.api.routes.analyze.is_processing_report",
            new=AsyncMock(return_value=True),
        ),
    ):
        stream = analyze_route._stream_events(report_id)
        events = [event async for event in stream]

    pings, terminal = events[:-1], events[-1]
    assert pings, "should ping while the report still looks like it is processing"
    assert all(item["event"] == "ping" for item in pings)
    assert terminal["event"] == EventType.ERROR.value
    payload = json.loads(terminal["data"])
    assert payload["data"]["error_code"] == "PIPELINE_PROCESSING_STALE"

    # Same ceiling, far fewer reads than the old fixed-interval loop.
    assert sum(slept) >= analyze_route._STATUS_ONLY_MAX_WAIT_SECONDS
    assert len(slept) < 30, f"backoff should keep polls well under 90, got {len(slept)}"
    assert slept[0] == analyze_route._STATUS_ONLY_INITIAL_DELAY_SECONDS
    assert max(slept) <= analyze_route._STATUS_ONLY_MAX_DELAY_SECONDS


@pytest.mark.asyncio
async def test_status_terminal_event_for_failed_status_includes_error_code(
    tmp_path,
) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "report-failed-status"
    await cache.put_status(report_id, "failed", "bad query")

    with patch("ideago.api.routes.analyze.get_cache", return_value=cache):
        event = await analyze_route._status_terminal_event(report_id)

    assert event is not None
    assert event.type == EventType.ERROR
    assert event.data.get("error_code") == "PIPELINE_FAILURE"


@pytest.mark.asyncio
async def test_cancel_analysis_cancels_task_and_marks_status(tmp_path) -> None:
    from ideago.auth.models import AuthUser

    query = "A cancellable startup research query"
    report_id = "report-cancel"
    user_id = "test-cancel-user"
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    query_hash = hashlib.sha256(query.encode()).hexdigest()[:16]
    deps._processing_dedup_registry.reservations[f"{user_id}:{query_hash}"] = report_id
    await cache.put_status(report_id, "processing", query, user_id=user_id)

    class SlowOrchestrator:
        async def run(self, *_args, **_kwargs) -> None:
            await asyncio.sleep(10)

    mock_user = AuthUser(id=user_id, email="cancel@test.com")
    release_processing = AsyncMock(return_value=None)

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_orchestrator",
            return_value=SlowOrchestrator(),
        ),
        patch(
            "ideago.api.routes.analyze.refund_quota_charge",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.analyze.release_processing_report",
            new=release_processing,
        ),
        patch("ideago.http.supabase.is_configured", return_value=False),
    ):
        task = asyncio.create_task(
            analyze_route._run_pipeline(query, report_id, user_id)
        )
        deps._pipeline_task_registry.register(report_id, task)

        result = await analyze_route.cancel_analysis(report_id, user=mock_user)
        assert result["status"] == "cancelled"

        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2)
        assert task.cancelled() or task.done()
        status = await cache.get_status(report_id)
        assert status is not None
        assert status["status"] == "cancelled"
        assert status["query"] == query
        assert status["error_code"] == "PIPELINE_CANCELLED"
        assert status["message"] == "Analysis cancelled by user"
        release_processing.assert_awaited_once_with(report_id)

        run_state = deps.get_report_run(report_id)
        assert run_state is not None
        assert any(e.type == EventType.CANCELLED for e in run_state.history)


@pytest.mark.asyncio
async def test_cancel_analysis_without_local_task_marks_shared_status(
    tmp_path,
) -> None:
    from ideago.auth.models import AuthUser

    report_id = "report-remote-cancel"
    user_id = "test-cancel-user"
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    await cache.put_status(report_id, "processing", "remote query", user_id=user_id)
    mock_user = AuthUser(id=user_id, email="cancel@test.com")
    release_processing = AsyncMock(return_value=None)

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_pipeline_task_for_report",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "ideago.api.routes.analyze.is_processing_report",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.analyze.refund_quota_charge",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.analyze.release_processing_report",
            new=release_processing,
        ),
        patch("ideago.api.routes.analyze.assert_report_owner", new=AsyncMock()),
    ):
        result = await analyze_route.cancel_analysis(report_id, user=mock_user)

    assert result["status"] == "cancelled"
    status = await cache.get_status(report_id)
    assert status is not None
    assert status["status"] == "cancelled"
    release_processing.assert_awaited_once_with(report_id)


@pytest.mark.asyncio
async def test_run_pipeline_does_not_overwrite_shared_cancellation(tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "report-keep-cancelled"
    await cache.put_status(
        report_id,
        "cancelled",
        "already cancelled",
        error_code="PIPELINE_CANCELLED",
        message="Analysis cancelled by user",
        user_id="u1",
    )

    class FastOrchestrator:
        async def run(self, *_args, **_kwargs):
            return type("Report", (), {"id": report_id})()

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_orchestrator",
            return_value=FastOrchestrator(),
        ),
        patch(
            "ideago.api.routes.analyze.release_processing_report",
            new=AsyncMock(return_value=None),
        ),
    ):
        await analyze_route._run_pipeline("already cancelled", report_id, "u1")

    status = await cache.get_status(report_id)
    assert status is not None
    assert status["status"] == "cancelled"


@pytest.mark.asyncio
async def test_run_pipeline_redacts_internal_error_details(tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "report-internal-error"

    class FailingOrchestrator:
        async def run(self, *_args, **_kwargs):
            raise RuntimeError("internal failure: token=abc123")

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_orchestrator",
            return_value=FailingOrchestrator(),
        ),
    ):
        await analyze_route._run_pipeline("A failing startup query", report_id)

    status = await cache.get_status(report_id)
    assert status is not None
    assert status["status"] == "failed"
    assert status["error_code"] == "PIPELINE_FAILURE"
    assert status["message"] == "Pipeline failed. Please retry."

    run_state = deps.get_report_run(report_id)
    assert run_state is not None
    error_events = [e for e in run_state.history if e.type == EventType.ERROR]
    assert error_events
    assert "token=abc123" not in error_events[-1].message
    assert error_events[-1].data["error_code"] == "PIPELINE_FAILURE"


@pytest.mark.asyncio
async def test_run_pipeline_completion_cancel_skip_and_notification_failure(
    tmp_path,
) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "report-complete"
    report = _make_test_report()

    class SuccessfulOrchestrator:
        async def run(self, *_args, **_kwargs):
            return report

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_orchestrator",
            return_value=SuccessfulOrchestrator(),
        ),
        patch(
            "ideago.api.routes.analyze.notify_report_ready",
            new=AsyncMock(side_effect=RuntimeError("mail failed")),
        ) as notify_ready,
        patch(
            "ideago.api.routes.analyze.release_processing_report",
            new=AsyncMock(return_value=None),
        ) as release_processing,
        patch(
            "ideago.api.routes.analyze.remove_pipeline_task",
            new=AsyncMock(return_value=None),
        ) as remove_task,
        patch("ideago.api.routes.analyze.cleanup_report_runs"),
    ):
        await analyze_route._run_pipeline(
            "good query",
            report_id,
            "user-1",
            user_email="user@example.com",
        )

    status = await cache.get_status(report_id)
    assert status is not None
    assert status["status"] == "complete"
    notify_ready.assert_awaited_once()
    release_processing.assert_awaited_once_with(report_id)
    remove_task.assert_awaited_once_with(report_id)

    cancelled_report_id = "report-cancelled-before-complete"
    cancelled_state = deps.get_or_create_report_run(cancelled_report_id)
    await cancelled_state.publish(
        PipelineEvent(
            type=EventType.CANCELLED,
            stage="pipeline",
            message="cancelled",
            data={"report_id": cancelled_report_id},
        )
    )
    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_orchestrator",
            return_value=SuccessfulOrchestrator(),
        ),
        patch(
            "ideago.api.routes.analyze.release_processing_report",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "ideago.api.routes.analyze.remove_pipeline_task",
            new=AsyncMock(return_value=None),
        ),
        patch("ideago.api.routes.analyze.cleanup_report_runs"),
    ):
        await analyze_route._run_pipeline(
            "good query",
            cancelled_report_id,
            "user-1",
        )

    cancelled_status = await cache.get_status(cancelled_report_id)
    assert cancelled_status is None


@pytest.mark.asyncio
async def test_mark_cancelled_status_terminal_event_and_owner_checks(tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "report-owner-check"
    await cache.put_status(report_id, "processing", "query", user_id="owner-1")

    with patch("ideago.api.routes.analyze.get_cache", return_value=cache):
        await analyze_route._mark_cancelled(report_id)
        cancelled = await cache.get_status(report_id)
        assert cancelled is not None
        assert cancelled["status"] == "cancelled"
        assert cancelled["query"] == "query"
        event = await analyze_route._status_terminal_event(report_id)
        assert event is not None
        assert event.type == EventType.CANCELLED

        await cache.put_status(
            "complete-report", "complete", "query", user_id="owner-1"
        )
        complete_event = await analyze_route._status_terminal_event("complete-report")
        assert complete_event is not None
        assert complete_event.type == EventType.REPORT_READY
        assert await analyze_route._status_terminal_event("missing-report") is None

        assert await report_access.resolve_report_owner(cache, report_id) == "owner-1"
        await report_access.assert_report_owner(cache, report_id, "owner-1")

        with pytest.raises(AppError) as wrong_owner:
            await report_access.assert_report_owner(cache, report_id, "owner-2")
        assert wrong_owner.value.status_code == 404

        with pytest.raises(AppError) as missing_owner:
            await report_access.assert_report_owner(cache, "missing-report", "owner-1")
        assert missing_owner.value.status_code == 404

        # No owner and an empty caller id must still fail closed.
        assert not await report_access.owns_report(cache, "missing-report", "")


@pytest.mark.asyncio
async def test_start_analysis_retries_when_dedup_hit_is_stale(tmp_path) -> None:
    user = analyze_route.AuthUser(id="user-1", email="user@example.com")
    request = analyze_route.AnalyzeRequest(query="build a useful app")
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    quota_low = type(
        "Quota",
        (),
        {"allowed": True, "plan_limit": 5, "plan": "daily", "usage_count": 1},
    )()
    fake_task = object()

    def fake_create_task(coro):
        coro.close()
        return fake_task

    with (
        patch(
            "ideago.api.routes.analyze.reserve_processing_report",
            new=AsyncMock(side_effect=["stale-report", None]),
        ) as reserve_mock,
        patch(
            "ideago.api.routes.analyze._confirm_existing_report_is_active",
            new=AsyncMock(return_value=False),
        ) as confirm_mock,
        patch(
            "ideago.api.routes.analyze.check_and_increment_quota",
            new=AsyncMock(return_value=quota_low),
        ),
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_or_create_report_run",
            return_value=deps.get_or_create_report_run("created-report"),
        ),
        patch(
            "ideago.api.routes.analyze.asyncio.create_task",
            side_effect=fake_create_task,
        ),
        patch(
            "ideago.api.routes.analyze.register_pipeline_task",
            new=AsyncMock(return_value=None),
        ) as register_task,
    ):
        created = await analyze_route.start_analysis(request, user)

    assert created.report_id != "stale-report"
    confirm_mock.assert_awaited_once_with("stale-report")
    assert reserve_mock.await_count == 2
    status = await cache.get_status(created.report_id)
    assert status is not None
    assert status["status"] == "processing"
    # user_id is now recorded so admission control can bound how many
    # analyses a single account holds at once.
    register_task.assert_awaited_once_with(
        created.report_id, fake_task, user_id="user-1"
    )


@pytest.mark.asyncio
async def test_cancel_analysis_else_branch_and_stream_progress_owner_check(
    tmp_path,
) -> None:
    user = analyze_route.AuthUser(id="owner-1", email="owner@example.com")
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "cancel-without-task"
    await cache.put_status(report_id, "processing", "query", user_id="owner-1")

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.get_pipeline_task_for_report",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "ideago.api.routes.analyze.is_processing_report",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.analyze.release_processing_report",
            new=AsyncMock(return_value=None),
        ) as release_processing,
        patch(
            "ideago.api.routes.analyze.refund_quota_charge",
            new=AsyncMock(return_value=True),
        ) as refund_quota,
    ):
        result = await analyze_route.cancel_analysis(report_id, user=user)

    assert result == {"status": "cancelled"}
    refund_quota.assert_awaited_once_with("owner-1")
    release_processing.assert_awaited_once_with(report_id)

    with patch("ideago.api.routes.analyze.assert_report_owner", new=AsyncMock()):
        response = await analyze_route.stream_progress(report_id, user=user)
    assert isinstance(response, analyze_route.EventSourceResponse)


def test_spa_fallback_serves_index_for_frontend_routes(tmp_path) -> None:
    """Direct deep links like /reports/:id should return index.html."""
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    index_path = dist_dir / "index.html"
    index_path.write_text("<html><body>SPA</body></html>", encoding="utf-8")

    with (
        patch.object(app_module, "_FRONTEND_DIST", dist_dir),
        patch.object(app_module, "_FRONTEND_INDEX", index_path),
    ):
        app = create_app()
        with TestClient(app) as local_client:
            response = local_client.get("/reports/136574fd-94c2-47f3-9b70-765b16104709")
            assert response.status_code == 200
            assert "SPA" in response.text


def test_app_middlewares_rate_limit_headers_and_spa_fallback_branches(tmp_path) -> None:
    auth_secret = "test-session-secret-0123456789abcdef"
    token = jwt.encode(
        {
            "sub": "rate-user",
            "email": "rate@example.com",
            "aud": "ideago-auth",
        },
        auth_secret,
        algorithm="HS256",
    )
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    index_path = dist_dir / "index.html"
    index_path.write_text("<html><body>SPA</body></html>", encoding="utf-8")
    asset_path = dist_dir / "logo.svg"
    asset_path.write_text("<svg></svg>", encoding="utf-8")

    prod_settings = type(
        "Settings",
        (),
        {
            "environment": "production",
            "auth_session_secret": auth_secret,
            "frontend_app_url": "https://app.example.com",
            "rate_limit_analyze_max": 1,
            "rate_limit_analyze_window_seconds": 60,
            "rate_limit_reports_max": 1,
            "rate_limit_reports_window_seconds": 60,
            "supabase_url": "",
            "supabase_anon_key": "",
            "supabase_service_role_key": "",
            "sentry_dsn": "",
            "get_cors_allow_origins": lambda self: ["https://app.example.com"],
        },
    )()
    local_cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)

    with (
        patch.object(app_module, "_FRONTEND_DIST", dist_dir),
        patch.object(app_module, "_FRONTEND_INDEX", index_path),
        patch("ideago.auth.dependencies.get_settings", return_value=prod_settings),
        _patch_settings("ideago.api.dependencies", prod_settings),
        patch("ideago.api.dependencies._cache", local_cache),
        patch("ideago.api.dependencies.get_cache", return_value=local_cache),
        patch("ideago.api.app.get_settings", return_value=prod_settings),
        patch("ideago.api.http_middleware.get_settings", return_value=prod_settings),
        patch("ideago.http.supabase.is_configured", return_value=False),
    ):
        app = create_app()
        with TestClient(app) as local_client:
            csrf = local_client.post(
                "/api/v1/analyze",
                json={"query": "A product idea worth testing"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert csrf.status_code == 403
            assert csrf.json()["error"]["code"] == "CSRF_MISSING_HEADER"
            assert csrf.headers["X-Trace-Id"]
            csrf_metrics = app_metrics.snapshot()
            assert csrf_metrics["request_count"] == 1
            assert csrf_metrics["status_codes"][403] == 1
            rate_limit_module._rate_limit_store.clear()
            app_metrics.reset()

            first = local_client.post(
                "/api/v1/analyze",
                json={"query": "A product idea worth testing"},
                headers={
                    "X-Requested-With": "IdeaGo",
                    "Authorization": f"Bearer {token}",
                    "X-Trace-Id": "trace-123",
                },
            )
            second = local_client.post(
                "/api/v1/analyze",
                json={"query": "Another product idea worth testing"},
                headers={
                    "X-Requested-With": "IdeaGo",
                    "Authorization": f"Bearer {token}",
                },
            )
            reports_first = local_client.get(
                "/api/v1/reports",
                headers={
                    "X-Requested-With": "IdeaGo",
                    "Authorization": f"Bearer {token}",
                },
            )
            reports_second = local_client.get(
                "/api/v1/reports",
                headers={
                    "X-Requested-With": "IdeaGo",
                    "Authorization": f"Bearer {token}",
                },
            )
            static_file = local_client.get("/logo.svg")
            docs_response = local_client.get("/docs")
            api_not_found = local_client.get("/api/unknown")
            suffix_not_found = local_client.get("/missing.js")
            rate_limit_module._rate_limit_store.clear()
            local_client.cookies.set("ideago_session", token)
            cross_site = local_client.post(
                "/api/v1/analyze",
                json={"query": "Cross-site cookie attack"},
                headers={
                    "X-Requested-With": "IdeaGo",
                    "Origin": "https://evil.example.com",
                },
            )
            local_client.cookies.delete("ideago_session")

    assert first.status_code == 200
    assert cross_site.status_code == 403
    assert cross_site.json()["error"]["code"] == "NOT_AUTHORIZED"
    assert first.headers["X-Trace-Id"] == "trace-123"
    assert first.headers["X-Content-Type-Options"] == "nosniff"
    assert first.headers["X-Frame-Options"] == "DENY"
    assert (
        "script-src 'self' https://challenges.cloudflare.com;"
        in first.headers["Content-Security-Policy"]
    )
    assert (
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com;"
        in first.headers["Content-Security-Policy"]
    )
    assert (
        "frame-src 'self' https://challenges.cloudflare.com;"
        in first.headers["Content-Security-Policy"]
    )
    assert (
        "font-src 'self' data: https://fonts.gstatic.com;"
        in first.headers["Content-Security-Policy"]
    )
    assert "Strict-Transport-Security" in first.headers
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert reports_first.status_code == 200
    assert reports_second.status_code == 429
    assert static_file.status_code == 200
    assert "<svg" in static_file.text
    # Interactive docs are closed in production, so /docs falls through to the
    # SPA and must carry the strict CSP rather than the relaxed docs one.
    assert docs_response.status_code == 200
    assert (
        "script-src 'self' https://challenges.cloudflare.com;"
        in docs_response.headers["Content-Security-Policy"]
    )
    assert (
        "'unsafe-inline' https:;"
        not in docs_response.headers["Content-Security-Policy"]
    )
    assert api_not_found.status_code == 404
    assert suffix_not_found.status_code == 404


def test_spa_fallback_serves_existing_static_file(tmp_path) -> None:
    """Files that exist in dist should be served directly."""
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    index_path = dist_dir / "index.html"
    index_path.write_text("<html><body>SPA</body></html>", encoding="utf-8")
    robots_path = dist_dir / "robots.txt"
    robots_path.write_text("User-agent: *\nDisallow:", encoding="utf-8")

    with (
        patch.object(app_module, "_FRONTEND_DIST", dist_dir),
        patch.object(app_module, "_FRONTEND_INDEX", index_path),
    ):
        app = create_app()
        with TestClient(app) as local_client:
            response = local_client.get("/robots.txt")
            assert response.status_code == 200
            assert "User-agent: *" in response.text


def test_trace_middleware_records_500_for_unhandled_exceptions() -> None:
    from fastapi import FastAPI

    from ideago.api.http_middleware import register_trace_id_middleware

    app_metrics.reset()
    app = FastAPI()
    register_trace_id_middleware(app)

    @app.get("/boom")
    async def boom() -> dict:
        raise RuntimeError("boom")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    metrics = app_metrics.snapshot()
    assert metrics["request_count"] == 1
    assert metrics["status_codes"][500] == 1


@pytest.mark.asyncio
async def test_periodic_cleanup_success_and_error_paths() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "rate_limit_analyze_window_seconds": 10,
            "rate_limit_reports_window_seconds": 20,
        },
    )()
    cache = AsyncMock()
    cache.cleanup_expired = AsyncMock(return_value=2)
    rate_limit_module._rate_limit_store["stale"] = [1.0]
    rate_limit_module._rate_limit_store["fresh"] = [99.0]

    with (
        patch("ideago.api.dependencies.get_cache", return_value=cache),
        patch("ideago.api.app.get_settings", return_value=fake_settings),
        patch("ideago.api.rate_limit.time.monotonic", return_value=100.0),
        patch(
            "ideago.api.app.asyncio.sleep",
            new=AsyncMock(side_effect=[None, asyncio.CancelledError()]),
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await app_module._periodic_cleanup()

    cache.cleanup_expired.assert_awaited_once()
    assert "stale" not in rate_limit_module._rate_limit_store
    assert "fresh" in rate_limit_module._rate_limit_store

    error_cache = AsyncMock()
    error_cache.cleanup_expired = AsyncMock(side_effect=RuntimeError("boom"))
    with (
        patch("ideago.api.dependencies.get_cache", return_value=error_cache),
        patch("ideago.api.app.get_settings", return_value=fake_settings),
        patch(
            "ideago.api.app.asyncio.sleep",
            new=AsyncMock(side_effect=[None, asyncio.CancelledError()]),
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await app_module._periodic_cleanup()


@pytest.mark.asyncio
async def test_lifespan_shutdown_closes_runtime_state_and_sources() -> None:
    rate_limit_module._rate_limit_store["busy"] = [time.monotonic()]
    fake_settings = Settings(
        _env_file=None,
        environment="development",
        auth_session_secret="test-session-secret-0123456789abcdef",
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
    )

    class _Cache:
        def __init__(self) -> None:
            self.close = AsyncMock()

    class _Source:
        def __init__(self, platform: str, fail: bool = False) -> None:
            self.platform = type("Platform", (), {"value": platform})()
            self.close = AsyncMock(side_effect=RuntimeError("boom") if fail else None)

    fake_cache = _Cache()
    ok_source = _Source("github")
    bad_source = _Source("reddit", fail=True)
    fake_orchestrator = type(
        "Orchestrator",
        (),
        {"get_all_sources": lambda self: [ok_source, bad_source]},
    )()

    async def fake_periodic_cleanup() -> None:
        await asyncio.sleep(3600)

    with (
        patch("ideago.api.app._periodic_cleanup", new=fake_periodic_cleanup),
        patch("ideago.api.app.get_settings", return_value=fake_settings),
        patch("ideago.api.app._init_sentry"),
        patch(
            "ideago.api.dependencies.shutdown_runtime_state",
            new=AsyncMock(return_value=None),
        ) as shutdown_state,
        patch(
            "ideago.http.clients.close_all_clients",
            new=AsyncMock(return_value=None),
        ) as close_clients,
        patch.object(deps, "_cache", fake_cache),
        patch.object(deps, "_orchestrator", fake_orchestrator),
    ):
        async with app_module._lifespan(create_app()):
            assert app_module._cleanup_task is not None

    shutdown_state.assert_awaited_once()
    close_clients.assert_awaited_once()
    ok_source.close.assert_awaited_once()
    bad_source.close.assert_awaited_once()
    assert rate_limit_module._rate_limit_store == {}


def test_sentry_and_exception_handlers_cover_remaining_branches(tmp_path) -> None:
    fake_sentry = type("SentryModule", (), {"init": Mock()})()
    sentry_settings = type(
        "Settings",
        (),
        {
            "sentry_dsn": "https://dsn.example.com/1",
            "sentry_traces_sample_rate": 0.5,
            "environment": "production",
        },
    )()

    with patch.dict("sys.modules", {"sentry_sdk": fake_sentry}):
        app_module._init_sentry(sentry_settings)
    fake_sentry.init.assert_called_once()

    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    index_path = dist_dir / "index.html"
    index_path.write_text("<html><body>SPA</body></html>", encoding="utf-8")
    fake_settings = Settings(
        _env_file=None,
        environment="development",
        auth_session_secret="test-session-secret-0123456789abcdef",
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
    )

    with (
        patch.object(app_module, "_FRONTEND_DIST", dist_dir),
        patch.object(app_module, "_FRONTEND_INDEX", index_path),
        patch("ideago.api.app.get_settings", return_value=fake_settings),
        patch("ideago.api.app._init_sentry"),
    ):
        app = create_app()

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [],
        "query_string": b"",
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 1234),
        "scheme": "http",
    }
    starlette_request = Request(scope)
    http_handler = app.exception_handlers[HTTPException]
    validation_handler = app.exception_handlers[RequestValidationError]

    app_error_response = asyncio.run(
        http_handler(starlette_request, AppError(404, ErrorCode.NOT_FOUND, "x"))
    )
    assert app_error_response.status_code == 404

    internal_error_response = asyncio.run(
        http_handler(starlette_request, HTTPException(status_code=418, detail={"x": 1}))
    )
    assert internal_error_response.status_code == 418
    assert json.loads(internal_error_response.body)["error"]["code"] == "INTERNAL_ERROR"

    dependency_response = asyncio.run(
        app.exception_handlers[DependencyUnavailableError](
            starlette_request,
            DependencyUnavailableError("rpc 500 body", dependency="supabase_quota"),
        )
    )
    assert dependency_response.status_code == 503
    dependency_error = json.loads(dependency_response.body)["error"]
    assert dependency_error["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "rpc 500 body" not in dependency_error["message"]

    class _EmptyValidationError:
        def errors(self) -> list[dict[str, object]]:
            return []

    validation_response = asyncio.run(
        validation_handler(starlette_request, _EmptyValidationError())
    )
    assert validation_response.status_code == 422
    assert "Request validation failed" in validation_response.body.decode()


def test_http_401_handler_downgrades_expected_unauthorized_logs(tmp_path) -> None:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    index_path = dist_dir / "index.html"
    index_path.write_text("<html><body>SPA</body></html>", encoding="utf-8")
    fake_settings = Settings(
        _env_file=None,
        environment="development",
        auth_session_secret="test-session-secret-0123456789abcdef",
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
    )

    with (
        patch.object(app_module, "_FRONTEND_DIST", dist_dir),
        patch.object(app_module, "_FRONTEND_INDEX", index_path),
        patch("ideago.api.app.get_settings", return_value=fake_settings),
        patch("ideago.api.app._init_sentry"),
        patch("ideago.api.app.log_error_event") as log_error_event_mock,
    ):
        app = create_app()
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/auth/me",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
        starlette_request = Request(scope)
        starlette_request.state.trace_id = "trace-401"
        http_handler = app.exception_handlers[HTTPException]

        response = asyncio.run(
            http_handler(
                starlette_request,
                HTTPException(status_code=401, detail="Not authenticated"),
            )
        )

        assert response.status_code == 401
        assert json.loads(response.body)["error"]["code"] == "NOT_AUTHORIZED"
        log_error_event_mock.assert_called_once()
        assert log_error_event_mock.call_args.kwargs["alert_level"].value == "warning"

    with TestClient(app) as local_client:
        api_fallback = local_client.get("/api/ghost")
        missing_asset = local_client.get("/missing.js")

    assert api_fallback.status_code == 404
    assert missing_asset.status_code == 404


def test_http_403_handler_downgrades_expected_forbidden_logs(tmp_path) -> None:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    index_path = dist_dir / "index.html"
    index_path.write_text("<html><body>SPA</body></html>", encoding="utf-8")
    fake_settings = Settings(
        _env_file=None,
        environment="development",
        auth_session_secret="test-session-secret-0123456789abcdef",
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
    )

    with (
        patch.object(app_module, "_FRONTEND_DIST", dist_dir),
        patch.object(app_module, "_FRONTEND_INDEX", index_path),
        patch("ideago.api.app.get_settings", return_value=fake_settings),
        patch("ideago.api.app._init_sentry"),
        patch("ideago.api.app.log_error_event") as log_error_event_mock,
    ):
        app = create_app()
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/reports/blocked",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
            "scheme": "http",
        }
        starlette_request = Request(scope)
        starlette_request.state.trace_id = "trace-403"
        http_handler = app.exception_handlers[HTTPException]

        response = asyncio.run(
            http_handler(
                starlette_request,
                HTTPException(status_code=403, detail="Forbidden"),
            )
        )

        assert response.status_code == 403
        assert json.loads(response.body)["error"]["code"] == "NOT_AUTHORIZED"
        log_error_event_mock.assert_called_once()
        assert log_error_event_mock.call_args.kwargs["alert_level"].value == "warning"


class _AdminFakeResponse:
    def __init__(self, status_code: int, *, payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers: dict[str, str] = {}

    def json(self):
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "boom",
                request=httpx.Request("GET", "https://example.com"),
                response=httpx.Response(self.status_code),
            )


class _AsyncClientContext:
    def __init__(self, client: object) -> None:
        self._client = client

    async def __aenter__(self) -> object:
        return self._client

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


def _build_supabase_jwks_token(
    *,
    subject: str = "supa-user",
    email: str = "supa@example.com",
    audience: str = "authenticated",
    issuer: str = "https://example.supabase.co/auth/v1",
    expires_at: datetime | None = None,
    kid: str = "kid-1",
) -> tuple[str, dict]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(
        jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key())
    )
    public_jwk["kid"] = kid
    expires = expires_at or (datetime.now(UTC) + timedelta(minutes=5))
    token = jwt.encode(
        {
            "sub": subject,
            "email": email,
            "aud": audience,
            "iss": issuer,
            "exp": expires,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": kid},
    )
    return token, public_jwk


def _make_supabase_auth_settings(**overrides: object) -> object:
    values = {
        "auth_session_secret": "",
        "supabase_url": "https://example.supabase.co",
        "supabase_anon_key": "anon",
        "supabase_jwt_audience": "authenticated",
        "supabase_jwks_cache_ttl_seconds": 300,
        "get_supabase_jwks_url": lambda self: (
            "https://example.supabase.co/auth/v1/.well-known/jwks.json"
        ),
        "get_supabase_jwt_issuer": lambda self: "https://example.supabase.co/auth/v1",
        "get_supabase_auth_user_url": lambda self: (
            "https://example.supabase.co/auth/v1/user"
        ),
    }
    values.update(overrides)
    return type("Settings", (), values)()


def test_verify_ideago_jwt_invalid_and_extract_helpers() -> None:
    expired = jwt.encode(
        {
            "sub": "user-123",
            "aud": "ideago-auth",
            "exp": datetime.now(UTC) - timedelta(minutes=1),
        },
        "test-secret-test-secret-0123456789",
        algorithm="HS256",
    )

    assert (
        auth_deps._verify_ideago_jwt("not-a-jwt", "test-secret-test-secret-0123456789")
        is None
    )
    assert (
        auth_deps._verify_ideago_jwt(expired, "test-secret-test-secret-0123456789")
        is None
    )
    assert auth_deps._extract_user_from_jwt_payload({}) is None
    assert auth_deps._extract_user_from_api_response({}) is None
    assert auth_deps._extract_user_from_ideago_payload({}) is None


@pytest.mark.asyncio
async def test_get_optional_user_via_remote_verification() -> None:
    token, _public_jwk = _build_supabase_jwks_token()
    request = type(
        "Req",
        (),
        {"headers": {"Authorization": f"Bearer {token}"}},
    )()
    fake_settings = _make_supabase_auth_settings()
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(side_effect=httpx.TimeoutException("timeout")),
        ),
        patch(
            "ideago.auth.dependencies._verify_supabase_token_remote",
            new=AsyncMock(return_value={"id": "uid-1", "email": "u@example.com"}),
        ),
    ):
        user = await auth_deps.get_optional_user(request)
    assert user is not None
    assert user.id == "uid-1"


@pytest.mark.asyncio
async def test_get_optional_user_rejects_deleted_custom_session_user() -> None:
    secret = "test-secret-test-secret-0123456789"
    token = jwt.encode(
        {
            "sub": "deleted-user",
            "email": "deleted@example.com",
            "provider": "linuxdo",
            "aud": "ideago-auth",
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )
    request = type(
        "Req",
        (),
        {
            "headers": {"Authorization": f"Bearer {token}"},
            "cookies": {},
        },
    )()
    fake_settings = _make_supabase_auth_settings(auth_session_secret=secret)

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch("ideago.http.supabase.is_configured", return_value=True),
        patch(
            "ideago.auth.supabase_admin.get_profile",
            new=AsyncMock(return_value={"error": "profile_not_found"}),
        ),
    ):
        assert await auth_deps.get_optional_user(request) is None


@pytest.mark.asyncio
async def test_get_optional_user_keeps_custom_session_on_transient_profile_error() -> (
    None
):
    secret = "test-secret-test-secret-0123456789"
    token = jwt.encode(
        {
            "sub": "active-user",
            "email": "active@example.com",
            "provider": "linuxdo",
            "sid": "session-1",
            "aud": "ideago-auth",
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )
    request = type(
        "Req",
        (),
        {
            "headers": {"Authorization": f"Bearer {token}"},
            "cookies": {},
        },
    )()
    fake_settings = _make_supabase_auth_settings(auth_session_secret=secret)

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch("ideago.http.supabase.is_configured", return_value=True),
        patch(
            "ideago.auth.supabase_admin.get_profile",
            new=AsyncMock(return_value={"error": "network_error"}),
        ),
        patch(
            "ideago.auth.dependencies.is_auth_session_active",
            new=AsyncMock(return_value=True),
        ),
    ):
        user = await auth_deps.get_optional_user(request)

    assert user is not None
    assert user.id == "active-user"


@pytest.mark.asyncio
async def test_get_optional_user_missing_or_empty_token_returns_none() -> None:
    fake_settings = _make_supabase_auth_settings(
        supabase_url="",
        supabase_anon_key="",
        get_supabase_jwks_url=lambda self: "",
        get_supabase_jwt_issuer=lambda self: "",
    )
    request_no_header = type("Req", (), {"headers": {}})()
    request_empty_token = type("Req", (), {"headers": {"Authorization": "Bearer "}})()

    with patch("ideago.auth.dependencies.get_settings", return_value=fake_settings):
        assert await auth_deps.get_optional_user(request_no_header) is None
        assert await auth_deps.get_optional_user(request_empty_token) is None


@pytest.mark.asyncio
async def test_get_optional_user_supabase_jwt_invalid_returns_none() -> None:
    fake_settings = _make_supabase_auth_settings()
    request = type(
        "Req",
        (),
        {"headers": {"Authorization": "Bearer invalid"}},
    )()

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(return_value={"keys": []}),
        ),
    ):
        assert await auth_deps.get_optional_user(request) is None


@pytest.mark.asyncio
async def test_get_optional_user_via_supabase_jwks() -> None:
    token, public_jwk = _build_supabase_jwks_token()
    request = type("Req", (), {"headers": {"Authorization": f"Bearer {token}"}})()
    fake_settings = _make_supabase_auth_settings()
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(return_value={"keys": [public_jwk]}),
        ),
    ):
        user = await auth_deps.get_optional_user(request)

    assert user is not None
    assert user.id == "supa-user"
    assert user.email == "supa@example.com"


@pytest.mark.asyncio
async def test_get_optional_user_via_supabase_jwks_skips_ideago_debug_noise() -> None:
    token, public_jwk = _build_supabase_jwks_token()
    request = type("Req", (), {"headers": {"Authorization": f"Bearer {token}"}})()
    fake_settings = _make_supabase_auth_settings(
        auth_session_secret="test-secret-test-secret-0123456789"
    )
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(return_value={"keys": [public_jwk]}),
        ),
        patch.object(auth_deps.logger, "debug") as debug_mock,
    ):
        user = await auth_deps.get_optional_user(request)

    assert user is not None
    assert user.id == "supa-user"
    debug_mock.assert_not_called()


@pytest.mark.asyncio
async def test_get_optional_user_supabase_jwt_expired_returns_none() -> None:
    token, public_jwk = _build_supabase_jwks_token(
        expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )
    request = type("Req", (), {"headers": {"Authorization": f"Bearer {token}"}})()
    fake_settings = _make_supabase_auth_settings()
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(return_value={"keys": [public_jwk]}),
        ),
    ):
        assert await auth_deps.get_optional_user(request) is None


@pytest.mark.asyncio
async def test_get_optional_user_supabase_jwt_invalid_audience_returns_none() -> None:
    token, public_jwk = _build_supabase_jwks_token(audience="other-audience")
    request = type("Req", (), {"headers": {"Authorization": f"Bearer {token}"}})()
    fake_settings = _make_supabase_auth_settings()
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(return_value={"keys": [public_jwk]}),
        ),
    ):
        assert await auth_deps.get_optional_user(request) is None


@pytest.mark.asyncio
async def test_get_optional_user_supabase_jwt_invalid_issuer_returns_none() -> None:
    token, public_jwk = _build_supabase_jwks_token(
        issuer="https://evil.example.com/auth/v1"
    )
    request = type("Req", (), {"headers": {"Authorization": f"Bearer {token}"}})()
    fake_settings = _make_supabase_auth_settings()
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(return_value={"keys": [public_jwk]}),
        ),
    ):
        assert await auth_deps.get_optional_user(request) is None


@pytest.mark.asyncio
async def test_get_optional_user_refreshes_jwks_on_missing_kid() -> None:
    token, public_jwk = _build_supabase_jwks_token(kid="new-kid")
    request = type("Req", (), {"headers": {"Authorization": f"Bearer {token}"}})()
    fake_settings = _make_supabase_auth_settings()
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(side_effect=[{"keys": []}, {"keys": [public_jwk]}]),
        ) as fetch_jwks,
    ):
        user = await auth_deps.get_optional_user(request)

    assert user is not None
    assert user.id == "supa-user"
    assert fetch_jwks.await_count == 2


@pytest.mark.asyncio
async def test_get_optional_user_remote_fallback_fails_when_jwks_unavailable() -> None:
    token, _public_jwk = _build_supabase_jwks_token()
    request = type("Req", (), {"headers": {"Authorization": f"Bearer {token}"}})()
    fake_settings = _make_supabase_auth_settings()
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(side_effect=httpx.TimeoutException("timeout")),
        ),
        patch(
            "ideago.auth.dependencies._verify_supabase_token_remote",
            new=AsyncMock(return_value=None),
        ),
    ):
        assert await auth_deps.get_optional_user(request) is None


@pytest.mark.asyncio
async def test_get_current_user_raises_when_missing() -> None:
    with pytest.raises(HTTPException) as exc:
        await auth_deps.get_current_user(None)
    assert exc.value.status_code == 401


def test_jwk_lookup_helpers() -> None:
    auth_deps._clear_jwks_cache()
    assert auth_deps._get_jwk_for_kid({"keys": "nope"}, "kid") is None
    assert auth_deps._get_jwk_for_kid({"keys": [{"kid": "match"}]}, "match") == {
        "kid": "match"
    }


@pytest.mark.asyncio
async def test_reset_auth_state_and_fetch_jwks_error_paths() -> None:
    fake_settings = _make_supabase_auth_settings()
    fake_client = AsyncMock()
    fake_client.get = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload={"keys": []}),
            _AdminFakeResponse(200, payload=[]),
        ]
    )
    auth_deps._jwks_cache = {"keys": [{"kid": "old"}]}
    auth_deps._jwks_cache_expires_at = 999.0

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch("ideago.auth.dependencies.get_supabase_client", return_value=fake_client),
    ):
        jwks = await auth_deps._fetch_jwks()
        with pytest.raises(RuntimeError):
            await auth_deps._fetch_jwks()

    assert jwks == {"keys": []}

    auth_deps.reset_auth_state()

    assert auth_deps._jwks_cache is None

    no_url_settings = _make_supabase_auth_settings(
        get_supabase_jwks_url=lambda self: ""
    )
    with (
        patch("ideago.auth.dependencies.get_settings", return_value=no_url_settings),
        pytest.raises(RuntimeError),
    ):
        await auth_deps._fetch_jwks()


@pytest.mark.asyncio
async def test_get_jwks_cache_and_signing_key_error_paths() -> None:
    fake_settings = _make_supabase_auth_settings(supabase_jwks_cache_ttl_seconds=0)
    token, public_jwk = _build_supabase_jwks_token()
    mismatch_jwk = dict(public_jwk, alg="RS512")

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_settings),
        patch(
            "ideago.auth.dependencies._fetch_jwks",
            new=AsyncMock(return_value={"keys": [public_jwk]}),
        ) as fetch_jwks,
    ):
        first = await auth_deps._get_jwks()
        second = await auth_deps._get_jwks()

    assert first == {"keys": [public_jwk]}
    assert second == {"keys": [public_jwk]}
    assert fetch_jwks.await_count == 2

    with pytest.raises(ValueError):
        await auth_deps._get_supabase_signing_key("not-a-jwt")

    bad_alg_token = jwt.encode(
        {
            "sub": "user",
            "aud": "authenticated",
            "iss": "https://example.supabase.co/auth/v1",
        },
        "secret-secret-secret-secret-012345",
        algorithm="HS256",
        headers={"kid": "kid-1"},
    )
    with pytest.raises(ValueError):
        await auth_deps._get_supabase_signing_key(bad_alg_token)

    missing_kid_token = jwt.encode(
        {
            "sub": "user",
            "aud": "authenticated",
            "iss": "https://example.supabase.co/auth/v1",
        },
        rsa.generate_private_key(public_exponent=65537, key_size=2048),
        algorithm="RS256",
    )
    with pytest.raises(ValueError):
        await auth_deps._get_supabase_signing_key(missing_kid_token)

    with (
        patch(
            "ideago.auth.dependencies._get_jwks",
            new=AsyncMock(return_value={"keys": [mismatch_jwk]}),
        ),
        pytest.raises(ValueError),
    ):
        await auth_deps._get_supabase_signing_key(token)


@pytest.mark.asyncio
async def test_verify_supabase_jwt_and_remote_error_paths() -> None:
    token, _public_jwk = _build_supabase_jwks_token()
    no_config_settings = _make_supabase_auth_settings(
        supabase_url="",
        get_supabase_jwt_issuer=lambda self: "",
    )

    with patch(
        "ideago.auth.dependencies.get_settings", return_value=no_config_settings
    ):
        result = await auth_deps._verify_supabase_jwt(token)
    assert result.payload is None
    assert result.should_fallback_remote is False

    configured_settings = _make_supabase_auth_settings()
    with (
        patch(
            "ideago.auth.dependencies.get_settings", return_value=configured_settings
        ),
        patch(
            "ideago.auth.dependencies._get_supabase_signing_key",
            new=AsyncMock(side_effect=httpx.ConnectError("boom")),
        ),
    ):
        result = await auth_deps._verify_supabase_jwt(token)
    assert result.should_fallback_remote is True

    fake_client = AsyncMock()
    fake_client.get = AsyncMock(
        side_effect=[
            _AdminFakeResponse(401, payload={"error": "bad"}),
            httpx.TimeoutException("timeout"),
            RuntimeError("boom"),
            _AdminFakeResponse(200, payload={"id": "uid-2", "email": "u2@example.com"}),
        ]
    )
    with (
        patch(
            "ideago.auth.dependencies.get_settings", return_value=configured_settings
        ),
        patch("ideago.auth.dependencies.get_supabase_client", return_value=fake_client),
    ):
        assert await auth_deps._verify_supabase_token_remote(token) is None
        assert await auth_deps._verify_supabase_token_remote(token) is None
        assert await auth_deps._verify_supabase_token_remote(token) is None
        assert await auth_deps._verify_supabase_token_remote(token) == {
            "id": "uid-2",
            "email": "u2@example.com",
        }


@pytest.mark.asyncio
async def test_admin_role_resolution_and_require_admin() -> None:
    # The sync/async thread bridge this test also covered was removed along with
    # extract_token_subject, its only caller.
    user = auth_deps.AuthUser(id="user-1", email="u@example.com", role="user")
    admin_user = auth_deps.AuthUser(id="admin-1", email="a@example.com", role="admin")

    # A role claimed on the user (e.g. from a token) grants nothing by itself.
    with patch(
        "ideago.auth.supabase_admin.get_profile",
        new=AsyncMock(return_value={"role": "user"}),
    ):
        demoted = await auth_deps._resolve_admin_role(admin_user)
    assert demoted.role == "user"

    with patch(
        "ideago.auth.supabase_admin.get_profile",
        new=AsyncMock(return_value={"role": "admin"}),
    ):
        elevated = await auth_deps._resolve_admin_role(user)
    assert elevated.role == "admin"

    # An outage is a 503 (ADR-007), not a silent demotion to 403.
    with (
        patch(
            "ideago.auth.supabase_admin.get_profile",
            new=AsyncMock(return_value={"error": "network_error"}),
        ),
        pytest.raises(DependencyUnavailableError),
    ):
        await auth_deps._resolve_admin_role(user)

    with pytest.raises(HTTPException) as exc:
        await auth_deps.require_admin(user)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_health_route_internal_checks_and_main_entrypoint(tmp_path) -> None:
    health_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
            "stripe_secret_key": "sk_test",
        },
    )()
    no_supabase = type(
        "Settings",
        (),
        {
            "supabase_url": "",
            "supabase_service_role_key": "",
            "stripe_secret_key": "",
        },
    )()
    ok_client = AsyncMock()
    ok_client.get = AsyncMock(return_value=_AdminFakeResponse(200))
    bad_client = AsyncMock()
    bad_client.get = AsyncMock(return_value=_AdminFakeResponse(503))
    unauthorized_client = AsyncMock()
    unauthorized_client.get = AsyncMock(return_value=_AdminFakeResponse(401))

    with _patch_settings("ideago.api.routes.health", no_supabase):
        assert await health_route._check_supabase() == "not_configured"
        assert await health_route._check_stripe() == "not_configured"

    health_route._clear_probe_cache()
    with (
        _patch_settings("ideago.api.routes.health", health_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            return_value=ok_client,
        ),
    ):
        assert await health_route._check_supabase() == "ok"
        assert await health_route._check_stripe() == "ok"

    health_route._clear_probe_cache()
    with (
        _patch_settings("ideago.api.routes.health", health_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            return_value=bad_client,
        ),
    ):
        assert await health_route._check_supabase() == "error:503"

    health_route._clear_probe_cache()
    with (
        _patch_settings("ideago.api.routes.health", health_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            return_value=unauthorized_client,
        ),
    ):
        assert await health_route._check_supabase() == "error:401"

    health_route._clear_probe_cache()
    with (
        _patch_settings("ideago.api.routes.health", health_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            side_effect=RuntimeError("boom"),
        ),
    ):
        assert await health_route._check_supabase() == "unreachable:RuntimeError"

    probe = AsyncMock(return_value="error:503")
    with patch("ideago.api.routes.health._check_supabase", new=probe):
        # Liveness only: an unhealthy dependency must not be probed here, and
        # must not turn the public endpoint into a degraded response.
        assert await health_route.health_check() == {"status": "ok"}
        assert probe.await_count == 0

    fake_orchestrator = type(
        "Orchestrator",
        (),
        {"get_source_availability": lambda self: {"github": True}},
    )()
    with (
        patch(
            "ideago.api.routes.health.get_orchestrator", return_value=fake_orchestrator
        ),
        patch(
            "ideago.api.routes.health._check_supabase", new=AsyncMock(return_value="ok")
        ),
        patch(
            "ideago.api.routes.health._check_stripe", new=AsyncMock(return_value="ok")
        ),
    ):
        assert await health_route.detailed_health_check() == {
            "status": "ok",
            "sources": {"github": True},
            "dependencies": {"supabase": "ok", "stripe": "ok"},
        }

    with (
        patch(
            "ideago.api.routes.health.get_orchestrator",
            side_effect=RuntimeError("boom"),
        ),
        patch(
            "ideago.api.routes.health._check_supabase",
            new=AsyncMock(return_value="error:500"),
        ),
        patch(
            "ideago.api.routes.health._check_stripe",
            new=AsyncMock(return_value="not_configured"),
        ),
    ):
        degraded = await health_route.detailed_health_check()
    assert degraded["status"] == "degraded"
    assert degraded["sources"] == {}

    main_settings = Settings(
        _env_file=None,
        host="127.0.0.1",
        port=9000,
        trust_proxy_headers=True,
        forwarded_allow_ips="10.0.0.2, 10.0.0.3",
    )
    with (
        patch("ideago.config.settings.get_settings", return_value=main_settings),
        patch("ideago.api.app.create_app", return_value="app"),
        patch("ideago.observability.log_config.setup_logging") as setup_logging,
        patch("uvicorn.run") as uvicorn_run,
    ):
        runpy.run_module("ideago.__main__", run_name="__main__")
    # LOG_LEVEL / LOG_FILE only take effect if the entrypoint applies them.
    setup_logging.assert_called_once_with(main_settings)
    # Proxy headers must be passed through: without them uvicorn discards
    # X-Forwarded-* from a non-loopback proxy and every client IP resolves to
    # the proxy, silently poisoning audit logs and Turnstile risk scoring.
    uvicorn_run.assert_called_once_with(
        "app",
        host="127.0.0.1",
        port=9000,
        proxy_headers=True,
        forwarded_allow_ips=["10.0.0.2", "10.0.0.3"],
    )


@pytest.mark.asyncio
async def test_api_dependencies_runtime_state_and_dedup_helpers(tmp_path) -> None:
    run = deps.ReportRunState(max_history=1)
    queue = run.subscribe()
    first_event = PipelineEvent(
        type=EventType.INTENT_STARTED,
        stage="intent",
        message="started",
        data={"step": 1},
    )
    ready_event = PipelineEvent(
        type=EventType.REPORT_READY,
        stage="done",
        message="ready",
        data={"id": "r1"},
    )
    await run.publish(first_event)
    assert await queue.get() == first_event
    await run.publish(ready_event)
    assert run.is_terminal is True
    assert len(run.history_snapshot()) == 1
    run.unsubscribe(queue)

    deps._report_run_registry.runs.clear()
    stale = deps.ReportRunState()
    stale.is_terminal = True
    stale.updated_at = time.monotonic() - 1000
    deps._report_run_registry.runs["stale"] = stale
    deps.cleanup_report_runs()
    assert "stale" not in deps._report_run_registry.runs

    created = deps.get_or_create_report_run("fresh")
    assert deps.get_or_create_report_run("fresh") is created
    assert deps.get_report_run("fresh") is created

    file_settings = Settings(
        _env_file=None,
        environment="development",
        cache_dir=str(tmp_path / "cache"),
        supabase_url="",
        supabase_service_role_key="",
    )
    deps._cache = None
    with _patch_settings("ideago.api.dependencies", file_settings):
        cache = deps.get_cache()
    assert isinstance(cache, FileCache)

    deps._cache = None
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            supabase_url="",
            supabase_service_role_key="",
        )
    prod_like_settings = type(
        "Settings",
        (),
        {
            "environment": "production",
            "supabase_url": "",
            "supabase_service_role_key": "",
            "anonymous_cache_ttl_hours": 24,
            "cache_dir": str(tmp_path / "unused"),
            "file_cache_max_entries": 100,
        },
    )()
    with (
        _patch_settings("ideago.api.dependencies", prod_like_settings),
        pytest.raises(RuntimeError),
    ):
        deps.get_cache()

    fake_repo = object()
    deps._cache = None
    sb_settings = Settings(
        _env_file=None,
        environment="production",
        auth_session_secret="test-session-secret-0123456789abcdef",
        frontend_app_url="https://app.example.com",
        supabase_url="https://example.supabase.co",
        supabase_service_role_key="srk",
    )
    with (
        _patch_settings("ideago.api.dependencies", sb_settings),
        patch(
            "ideago.cache.supabase_cache.SupabaseReportRepository",
            return_value=fake_repo,
        ),
    ):
        assert deps.get_cache() is fake_repo

    fake_client = AsyncMock()
    fake_client.post = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload="existing-report"),
            _AdminFakeResponse(500, payload={}),
            RuntimeError("boom"),
            _AdminFakeResponse(200, payload=True),
            _AdminFakeResponse(200, payload=False),
            RuntimeError("boom"),
            _AdminFakeResponse(204, payload={}),
            RuntimeError("boom"),
        ]
    )
    dedup_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    with (
        _patch_settings("ideago.api.dependencies", dedup_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
    ):
        assert await deps._pg_reserve("k", "r1", "u1") == "existing-report"
        with pytest.raises(DependencyUnavailableError, match="dedup"):
            await deps._pg_reserve("k", "r1", "u1")
        with pytest.raises(DependencyUnavailableError, match="dedup"):
            await deps._pg_reserve("k", "r1", "u1")
        assert await deps._pg_is_processing("r1") is True
        assert await deps._pg_is_processing("r1") is False
        assert await deps._pg_is_processing("r1") is False
        await deps._pg_release("r1")
        await deps._pg_release("r1")

    deps._processing_dedup_registry.reservations.clear()
    with patch("ideago.http.supabase.is_configured", return_value=False):
        assert (
            await deps.reserve_processing_report("hash", "report-1", user_id="u1")
            is None
        )
        assert (
            await deps.reserve_processing_report("hash", "report-2", user_id="u1")
            == "report-1"
        )
        assert await deps.is_processing_report("report-1") is True
        await deps.release_processing_report("report-1")
        assert await deps.is_processing_report("report-1") is False

    deps._processing_dedup_registry.reservations.clear()
    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        patch("ideago.api.dependencies._pg_reserve", new=AsyncMock(return_value=None)),
        patch("ideago.api.dependencies._pg_release", new=AsyncMock(return_value=None)),
        patch(
            "ideago.api.dependencies._pg_is_processing",
            new=AsyncMock(return_value=True),
        ),
    ):
        assert (
            await deps.reserve_processing_report("hash", "report-3", user_id="u2")
            is None
        )
        assert deps._processing_dedup_registry.snapshot() == {"u2:hash": "report-3"}
        assert await deps.is_processing_report("report-x") is True
        await deps.release_processing_report("report-3")
        assert deps._processing_dedup_registry.snapshot() == {}

    deps._processing_dedup_registry.reservations.clear()
    failing_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "service-role",
        },
    )()
    failing_client = type(
        "Client",
        (),
        {
            "post": AsyncMock(
                return_value=type(
                    "Resp",
                    (),
                    {
                        "status_code": 503,
                        "json": lambda self: {"error": "unavailable"},
                    },
                )()
            )
        },
    )()
    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.api.dependencies", failing_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=failing_client),
    ):
        with pytest.raises(DependencyUnavailableError, match="dedup"):
            await deps.reserve_processing_report("hash", "report-4", user_id="u3")
        assert deps._processing_dedup_registry.snapshot() == {}

    task = asyncio.create_task(asyncio.sleep(0))
    await deps.register_pipeline_task("report-task", task)
    assert await deps.get_pipeline_task_for_report("report-task") is task
    assert await deps.remove_pipeline_task("report-task") is task
    deps._pipeline_task_registry.register("report-task-2", task)
    assert deps.is_report_id_processing("missing") is False
    await task
    deps._cache = None


def test_api_app_rate_limit_and_sentry_helpers() -> None:
    rate_limit_module._rate_limit_store.clear()
    rate_limit_module._rate_limit_store["stale"] = [time.monotonic() - 1000]
    rate_limit_module._rate_limit_store["fresh"] = [time.monotonic()]
    rate_settings = type(
        "Settings",
        (),
        {
            "rate_limit_analyze_window_seconds": 10,
            "rate_limit_reports_window_seconds": 20,
        },
    )()

    with patch("ideago.api.app.get_settings", return_value=rate_settings):
        evicted = app_module._evict_stale_rate_limit_keys()
    assert evicted == 1
    assert "stale" not in rate_limit_module._rate_limit_store

    sentry_settings = type(
        "Settings",
        (),
        {
            "sentry_dsn": "https://example@sentry.io/1",
            "sentry_traces_sample_rate": 0.5,
            "environment": "production",
        },
    )()
    with patch("sentry_sdk.init") as sentry_init:
        app_module._init_sentry(sentry_settings)
    sentry_init.assert_called_once()

    no_sentry = type("Settings", (), {"sentry_dsn": ""})()
    with patch("sentry_sdk.init") as sentry_init:
        app_module._init_sentry(no_sentry)
    sentry_init.assert_not_called()
    create_settings = Settings(
        _env_file=None,
        environment="development",
        auth_session_secret="test-session-secret-0123456789abcdef",
        frontend_app_url="https://app.example.com",
        cors_allow_origins="*",
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
    )
    with (
        patch("ideago.api.app.get_settings", return_value=create_settings),
        patch("ideago.api.app._init_sentry"),
    ):
        app = create_app()
    assert app is not None

    prod_bad_cors = Settings(
        _env_file=None,
        environment="production",
        auth_session_secret="test-session-secret-0123456789abcdef",
        frontend_app_url="https://app.example.com",
        cors_allow_origins="*",
        supabase_url="https://example.supabase.co",
        supabase_service_role_key="srk",
    )
    with (
        patch("ideago.api.app.get_settings", return_value=prod_bad_cors),
        patch("ideago.api.app._init_sentry"),
        pytest.raises(RuntimeError),
    ):
        create_app()


def test_rate_limit_key_ignores_untrusted_session_header() -> None:
    request = type(
        "Request",
        (),
        {
            "client": type("Client", (), {"host": "203.0.113.10"})(),
            "headers": {"X-Session-Id": "attacker-controlled"},
        },
    )()

    assert rate_limit_module._resolve_rate_key(request, "") == "203.0.113.10"


@pytest.mark.asyncio
async def test_supabase_admin_quota_and_profile_fallback_paths() -> None:
    with patch("ideago.http.supabase.is_configured", return_value=False):
        quota = await supabase_admin.check_and_increment_quota("uid")
        info = await supabase_admin.get_quota_info("uid")
        profile = await supabase_admin.get_profile("uid")
        updated = await supabase_admin.update_profile("uid", display_name="n", bio="b")

    assert quota.allowed is True
    assert info["plan"] == "daily"
    assert info["plan_limit"] == 5
    assert profile["display_name"] == ""
    assert updated["display_name"] == "n"


@pytest.mark.asyncio
async def test_supabase_admin_quota_success_and_errors() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(
        side_effect=[
            _AdminFakeResponse(
                200,
                payload={
                    "allowed": True,
                    "usage_count": 1,
                    "plan_limit": 5,
                    "plan": "daily",
                },
            ),
            _AdminFakeResponse(500, text="boom"),
            RuntimeError("network"),
        ]
    )

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
    ):
        ok = await supabase_admin.check_and_increment_quota("uid")
        for _ in range(2):
            with pytest.raises(DependencyUnavailableError) as failure:
                await supabase_admin.check_and_increment_quota("uid")
            assert failure.value.dependency == "supabase_quota"

    assert ok.allowed is True and ok.plan_limit == 5


@pytest.mark.asyncio
async def test_supabase_admin_refund_quota_uses_only_the_atomic_rpc() -> None:
    """The read-modify-write fallback was removed: it lost concurrent refunds.

    Two simultaneous refunds both read usage_count=5 and both wrote 4, so one
    refund silently disappeared. A failed refund is now reported (and recorded
    for reconciliation) instead of being patched over with a racy write.
    """
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    rpc_client = AsyncMock()
    rpc_client.post = AsyncMock(
        return_value=_AdminFakeResponse(200, payload={"ok": True})
    )

    fallback_client = AsyncMock()
    fallback_client.post = AsyncMock(
        return_value=_AdminFakeResponse(500, text="rpc boom")
    )
    fallback_client.patch = AsyncMock(return_value=_AdminFakeResponse(204))

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=rpc_client),
    ):
        rpc_ok = await supabase_admin.refund_quota_charge("uid")

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fallback_client),
        patch(
            "ideago.auth.supabase_admin.get_profile",
            new=AsyncMock(return_value={"usage_count": 2}),
        ) as profile_mock,
    ):
        rpc_failed = await supabase_admin.refund_quota_charge("uid")

    assert rpc_ok is True
    rpc_client.post.assert_awaited_once()
    assert rpc_failed is False, "a failed refund must be reported, not faked"
    fallback_client.patch.assert_not_awaited()
    profile_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_supabase_admin_profile_and_quota_info_paths() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(
        side_effect=[
            _AdminFakeResponse(
                200,
                payload={
                    "usage_count": 3,
                    "plan_limit": 5,
                    "plan": "daily",
                    "reset_at": "2026-03-24T00:00:00+00:00",
                },
            ),
            _AdminFakeResponse(204),
            _AdminFakeResponse(500, text="fail"),
        ]
    )
    fake_client.get = AsyncMock(
        side_effect=[
            _AdminFakeResponse(
                200,
                payload=[
                    {
                        "display_name": "Alice",
                        "avatar_url": "",
                        "bio": "",
                        "created_at": "2026-01-01",
                    }
                ],
            ),
            _AdminFakeResponse(500, text="fail"),
            _AdminFakeResponse(
                200,
                payload=[
                    {
                        "display_name": "Alice",
                        "avatar_url": "",
                        "bio": "",
                        "created_at": "2026-01-01",
                    }
                ],
            ),
            _AdminFakeResponse(500, text="fail"),
        ]
    )
    fake_client.patch = AsyncMock(
        side_effect=[
            _AdminFakeResponse(
                200,
                payload=[
                    {
                        "display_name": "Bob",
                        "avatar_url": "",
                        "bio": "Hi",
                        "created_at": "2026-01-01",
                    }
                ],
            ),
            _AdminFakeResponse(500, text="fail"),
        ]
    )

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
    ):
        quota = await supabase_admin.get_quota_info("uid")
        upsert_ok = await supabase_admin.ensure_profile_exists(
            "uid", display_name="Alice"
        )
        upsert_fail = await supabase_admin.ensure_profile_exists(
            "uid", display_name="Alice"
        )
        profile_ok = await supabase_admin.get_profile("uid")
        profile_fail = await supabase_admin.get_profile("uid")
        updated_ok = await supabase_admin.update_profile(
            "uid", display_name="Bob", bio="Hi"
        )
        updated_fail = await supabase_admin.update_profile(
            "uid", display_name="Bob", bio="Hi"
        )

    assert quota["usage_count"] == 3
    assert quota["plan_limit"] == 5
    assert quota["plan"] == "daily"
    assert quota["reset_at"] == "2026-03-24T00:00:00+00:00"
    assert upsert_ok is True and upsert_fail is False
    assert profile_ok["display_name"] == "Alice"
    assert profile_fail["error"] == "profile_fetch_failed"
    assert updated_ok["display_name"] == "Bob"
    assert updated_fail["error"] == "profile_update_failed"


@pytest.mark.asyncio
async def test_supabase_admin_ensure_profile_exists_does_not_overwrite_existing_profile() -> (
    None
):
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    fake_client = AsyncMock()
    fake_client.get = AsyncMock(return_value=_AdminFakeResponse(200, payload=[]))
    fake_client.post = AsyncMock(return_value=_AdminFakeResponse(201))

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
    ):
        ok = await supabase_admin.ensure_profile_exists("uid")

    assert ok is True
    _, kwargs = fake_client.post.call_args
    assert kwargs["headers"]["Prefer"] == "resolution=ignore-duplicates,return=minimal"


@pytest.mark.asyncio
async def test_supabase_admin_list_profiles_quota_update_and_delete_user_data() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    fake_client = AsyncMock()
    fake_client.get = AsyncMock(
        side_effect=[
            _AdminFakeResponse(
                200,
                payload=[{"id": "u1", "plan": "free", "plan_limit_override": 8}],
            ),
            _AdminFakeResponse(500, text="fail"),
            RuntimeError("network"),
            RuntimeError("network"),
        ]
    )
    fake_client.patch = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload=[{"id": "u1", "plan_limit_override": 20}]),
            _AdminFakeResponse(500, text="fail"),
            RuntimeError("network"),
        ]
    )
    fake_client.delete = AsyncMock(
        side_effect=[
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
            _AdminFakeResponse(500, text="fail"),
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
        ]
    )

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
    ):
        listed = await supabase_admin.list_profiles(limit=10, offset=5)
        updated = await supabase_admin.set_user_quota("u1", plan_limit=20)
        no_payload = await supabase_admin.set_user_quota("u1")
        deleted = await account_deletion.delete_user_data("u1")
        partial = await account_deletion.delete_user_data("u2")

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
        pytest.raises(DependencyUnavailableError),
    ):
        await supabase_admin.list_profiles()

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
        pytest.raises(DependencyUnavailableError),
    ):
        await supabase_admin.list_profiles()

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
        pytest.raises(DependencyUnavailableError),
    ):
        await supabase_admin.set_user_quota("u1", plan_limit=10)

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
        pytest.raises(DependencyUnavailableError),
    ):
        await supabase_admin.set_user_quota("u1", plan_limit=5)

    assert listed == (
        [
            {
                "id": "u1",
                "plan": "free",
                "deletion_pending": False,
                "deleted_at": None,
                "plan_limit": 8,
            }
        ],
        0,
    )
    assert updated["id"] == "u1"
    assert updated["plan_limit"] == 20
    assert "plan_limit_override" not in updated
    assert no_payload["error"] == "nothing_to_update"
    assert deleted == {"deleted": True}
    assert partial["error"] == "partial_failure"
    assert partial["details"] == ["report_status: 500"]


@pytest.mark.asyncio
async def test_supabase_admin_list_profiles_escapes_literal_search_term() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    fake_client = AsyncMock()
    response = _AdminFakeResponse(200, payload=[])
    response.headers["content-range"] = "0-0/0"
    fake_client.get = AsyncMock(return_value=response)

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
    ):
        listed = await supabase_admin.list_profiles(q=r"100%_growth*(us)")

    assert listed == ([], 0)
    assert fake_client.get.await_args.kwargs["params"]["or"] == (
        r"(display_name.ilike.*100\%\_growth\*\(us\)*,id.ilike.*100\%\_growth\*\(us\)*)"
    )


@pytest.mark.asyncio
async def test_supabase_admin_delete_user_data_not_configured() -> None:
    with patch("ideago.http.supabase.is_configured", return_value=False):
        result = await account_deletion.delete_user_data("uid")
    assert result["error"] == "supabase_not_configured"


@pytest.mark.asyncio
async def test_run_state_callback_and_stream_event_edge_paths(tmp_path) -> None:
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    callback = analyze_route._RunStateCallback("callback-report")
    progress_event = PipelineEvent(
        type=EventType.SOURCE_STARTED,
        stage="search",
        message="Searching",
        data={"step": 1},
    )

    await callback.on_event(progress_event)
    callback_state = deps.get_report_run("callback-report")
    assert callback_state is not None
    assert callback_state.history[-1].type == EventType.SOURCE_STARTED

    await cache.put_status(
        "failed-report",
        "failed",
        "query",
        error_code="PIPELINE_FAILURE",
        message="failed",
        user_id="owner-1",
    )
    await cache.put_status(
        "processing-report", "processing", "query", user_id="owner-1"
    )

    with patch("ideago.api.routes.analyze.get_cache", return_value=cache):
        failed_events = [
            event async for event in analyze_route._stream_events("failed-report")
        ]
        assert failed_events[0]["event"] == EventType.ERROR.value

        with (
            patch.object(analyze_route, "_STATUS_ONLY_MAX_WAIT_SECONDS", 2.0),
            patch(
                "ideago.api.routes.analyze.asyncio.sleep",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "ideago.api.routes.analyze.is_processing_report",
                new=AsyncMock(return_value=True),
            ),
        ):
            stale_events = [
                event
                async for event in analyze_route._stream_events("processing-report")
            ]

    assert stale_events[0]["event"] == "ping"
    assert stale_events[1]["event"] == EventType.ERROR.value
    assert "PIPELINE_PROCESSING_STALE" in stale_events[1]["data"]


@pytest.mark.asyncio
async def test_stream_events_live_queue_and_cancel_not_found_branch() -> None:
    live_report_id = "live-stream-report"
    run_state = deps.get_or_create_report_run(live_report_id)
    await run_state.publish(
        PipelineEvent(
            type=EventType.SOURCE_STARTED,
            stage="search",
            message="history",
            data={"report_id": live_report_id},
        )
    )

    original_wait_for = asyncio.wait_for
    timeout_state = {"count": 0}

    async def fake_wait_for(awaitable, timeout):  # type: ignore[no-untyped-def]
        if timeout_state["count"] == 0:
            timeout_state["count"] += 1
            awaitable.close()
            raise TimeoutError
        return await original_wait_for(awaitable, timeout)

    with (
        patch("ideago.api.routes.analyze.asyncio.wait_for", side_effect=fake_wait_for),
        patch("ideago.api.routes.analyze.cleanup_report_runs") as cleanup_runs,
    ):
        generator = analyze_route._stream_events(live_report_id)
        history_item = await anext(generator)
        ping_item = await anext(generator)
        await run_state.publish(
            PipelineEvent(
                type=EventType.CANCELLED,
                stage="pipeline",
                message="done",
                data={"report_id": live_report_id},
            )
        )
        terminal_item = await anext(generator)
        with pytest.raises(StopAsyncIteration):
            await anext(generator)

    assert history_item["event"] == EventType.SOURCE_STARTED.value
    assert ping_item["event"] == "ping"
    assert terminal_item["event"] == EventType.CANCELLED.value
    cleanup_runs.assert_called()

    user = analyze_route.AuthUser(id="owner-1", email="owner@example.com")
    with (
        patch("ideago.api.routes.analyze.assert_report_owner", new=AsyncMock()),
        patch(
            "ideago.api.routes.analyze.get_pipeline_task_for_report",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "ideago.api.routes.analyze.is_processing_report",
            new=AsyncMock(return_value=False),
        ),
        pytest.raises(AppError) as not_found,
    ):
        await analyze_route.cancel_analysis("missing-report", user=user)

    assert not_found.value.status_code == 404


@pytest.mark.asyncio
async def test_supabase_admin_remaining_edge_paths() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(
        side_effect=[
            _AdminFakeResponse(500, text="rpc fail"),
            RuntimeError("quota network"),
            RuntimeError("profile upsert"),
        ]
    )
    fake_client.get = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload=[]),
            _AdminFakeResponse(200, payload={"not": "a-list"}),
        ]
    )
    fake_client.patch = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload=[]),
            _AdminFakeResponse(200, payload=[]),
        ]
    )
    fake_client.delete = AsyncMock(
        side_effect=[
            RuntimeError("reports boom"),
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
            RuntimeError("profiles boom"),
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
            _AdminFakeResponse(204),
            _AdminFakeResponse(500, text="profiles fail"),
        ]
    )

    with patch("ideago.http.supabase.is_configured", return_value=False):
        not_configured = await supabase_admin.set_user_quota("u1", plan_limit=1)
    assert not_configured["error"] == "supabase_not_configured"

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
    ):
        for _ in range(2):
            with pytest.raises(DependencyUnavailableError):
                await supabase_admin.get_quota_info("uid")
        upsert_network_fail = await supabase_admin.ensure_profile_exists("uid")
        profile_missing = await supabase_admin.get_profile("uid")
        update_missing = await supabase_admin.update_profile(
            "uid", display_name="n", bio="b"
        )
        quota_user_missing = await supabase_admin.set_user_quota("uid", usage_count=3)
        partial_exception = await account_deletion.delete_user_data("uid-ex")
        partial_status = await account_deletion.delete_user_data("uid-status")

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake_client),
        pytest.raises(DependencyUnavailableError),
    ):
        await supabase_admin.list_profiles()

    assert upsert_network_fail is False
    assert profile_missing["error"] == "profile_not_found"
    assert update_missing["error"] == "profile_not_found"
    assert quota_user_missing["error"] == "user_not_found"
    assert partial_exception["details"] == ["reports: exception"]
    assert partial_status["details"] == ["reports: exception"]


@pytest.mark.asyncio
async def test_supabase_admin_delete_user_account_orchestrates_all_cleanup_phases() -> (
    None
):
    with (
        patch(
            "ideago.auth.supabase_admin.mark_profile_deletion_pending",
            new=AsyncMock(return_value={"status": "marked"}),
        ) as mark_profile,
        patch(
            "ideago.auth.account_deletion.delete_user_data",
            new=AsyncMock(return_value={"deleted": True}),
        ) as delete_user_data,
        patch(
            "ideago.auth.account_deletion.delete_billing_customer_data",
            new=AsyncMock(return_value={"status": "deleted"}),
        ) as delete_billing,
        patch(
            "ideago.auth.account_deletion.delete_auth_identity",
            new=AsyncMock(return_value={"status": "deleted"}),
        ) as delete_identity,
        patch(
            "ideago.auth.supabase_admin.delete_profile_record",
            new=AsyncMock(return_value={"status": "deleted"}),
        ) as delete_profile,
    ):
        result = await account_deletion.delete_user_account("uid")

    mark_profile.assert_awaited_once_with("uid")
    delete_user_data.assert_awaited_once_with("uid")
    delete_billing.assert_awaited_once_with("uid")
    delete_identity.assert_awaited_once_with("uid")
    delete_profile.assert_awaited_once_with("uid")
    assert result == {
        "status": "deleted",
        "cleanup": {
            "domain_data": "deleted",
            "billing": "deleted",
            "auth_identity": "deleted",
            "profile": "deleted",
        },
    }


@pytest.mark.asyncio
async def test_supabase_admin_delete_user_account_cleans_billing_before_domain_data() -> (
    None
):
    calls: list[str] = []

    async def delete_billing(user_id: str) -> dict:
        calls.append(f"billing:{user_id}")
        return {"status": "deleted"}

    async def delete_domain_data(user_id: str) -> dict:
        calls.append(f"domain:{user_id}")
        return {"deleted": True}

    async def delete_identity(user_id: str) -> dict:
        calls.append(f"auth:{user_id}")
        return {"status": "deleted"}

    with (
        patch(
            "ideago.auth.supabase_admin.mark_profile_deletion_pending",
            new=AsyncMock(return_value={"status": "marked"}),
        ),
        patch(
            "ideago.auth.account_deletion.delete_user_data",
            new=delete_domain_data,
        ),
        patch(
            "ideago.auth.account_deletion.delete_billing_customer_data",
            new=delete_billing,
        ),
        patch(
            "ideago.auth.account_deletion.delete_auth_identity",
            new=delete_identity,
        ),
        patch(
            "ideago.auth.supabase_admin.delete_profile_record",
            new=AsyncMock(return_value={"status": "deleted"}),
        ),
    ):
        result = await account_deletion.delete_user_account("uid")

    assert result["status"] == "deleted"
    assert calls == ["billing:uid", "domain:uid", "auth:uid"]


def test_combined_migration_places_reports_indexes_after_reports_table_definition() -> (
    None
):
    combined_sql = Path("supabase/migrations/000_all_migrations.sql").read_text(
        encoding="utf-8"
    )

    reports_table_offset = combined_sql.index(
        "create table if not exists public.reports"
    )
    search_index_offset = combined_sql.index("-- 014_reports_search_indexes.sql")

    assert search_index_offset > reports_table_offset


@pytest.mark.asyncio
async def test_supabase_admin_delete_user_account_returns_failing_phase() -> None:
    with (
        patch(
            "ideago.auth.supabase_admin.mark_profile_deletion_pending",
            new=AsyncMock(return_value={"status": "marked"}),
        ),
        patch(
            "ideago.auth.account_deletion.delete_user_data",
            new=AsyncMock(return_value={"deleted": True}),
        ),
        patch(
            "ideago.auth.account_deletion.delete_billing_customer_data",
            new=AsyncMock(
                return_value={
                    "error": "billing_cleanup_failed",
                    "details": ["subscription_cancel_failed"],
                }
            ),
        ),
        patch(
            "ideago.auth.account_deletion.delete_auth_identity",
            new=AsyncMock(return_value={"status": "deleted"}),
        ),
        patch(
            "ideago.auth.supabase_admin.restore_profile_after_failed_deletion",
            new=AsyncMock(return_value={"status": "restored"}),
        ) as restore_profile,
    ):
        result = await account_deletion.delete_user_account("uid")

    assert result == {
        "error": "partial_failure",
        "phase": "billing_cleanup",
        "details": ["subscription_cancel_failed"],
        "cleanup": {
            "domain_data": "pending",
            "billing": "failed",
            "auth_identity": "pending",
            "profile": "rolled_back",
        },
    }
    restore_profile.assert_awaited_once_with("uid")


@pytest.mark.asyncio
async def test_delete_billing_customer_data_surfaces_profile_lookup_failure() -> None:
    class _FailedResponse:
        status_code = 500
        text = "boom"

        def json(self) -> list[dict[str, str]]:
            return []

    class _Client:
        async def get(self, *args, **kwargs) -> _FailedResponse:
            return _FailedResponse()

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        patch("ideago.http.supabase.get_supabase_client", return_value=_Client()),
    ):
        result = await account_deletion.delete_billing_customer_data("uid")

    assert result == {
        "error": "billing_lookup_failed",
        "details": ["billing_profile_lookup: 500"],
    }


@pytest.mark.asyncio
async def test_auth_route_remaining_error_branches() -> None:
    request = type(
        "Req",
        (),
        {
            "base_url": "https://api.example.com/",
            "client": type("Client", (), {"host": "127.0.0.1"})(),
            "url_for": lambda self, name: (
                "https://api.example.com/api/v1/auth/linuxdo/callback"
            ),
            "headers": {},
            "cookies": {OAUTH_STATE_COOKIE_NAME: _TEST_OAUTH_BINDING},
        },
    )()

    assert auth_route._is_safe_redirect("https:///callback") is False

    no_secret_settings = type(
        "Settings",
        (),
        {
            "frontend_app_url": "https://app.example.com",
            "auth_session_secret": "",
            "linuxdo_client_id": "",
            "linuxdo_client_secret": "",
            "auth_session_expire_hours": 12,
        },
    )()
    with patch("ideago.api.routes.auth.get_settings", return_value=no_secret_settings):
        with pytest.raises(HTTPException) as parse_secret_missing:
            auth_route._parse_state_token("bad")
        with pytest.raises(HTTPException) as exchange_not_configured:
            await auth_route._exchange_linuxdo_code(
                code="x",
                redirect_uri="https://api.example.com/callback",
            )
        with pytest.raises(HTTPException) as linuxdo_start_not_configured:
            await auth_route.linuxdo_start(
                request, Response(), auth_route.LinuxDoStartRequest(redirect_to=None)
            )
        with pytest.raises(HTTPException) as refresh_not_configured:
            await auth_route.refresh_token(request, Response())

    assert parse_secret_missing.value.status_code == 503
    assert exchange_not_configured.value.status_code == 503
    assert linuxdo_start_not_configured.value.status_code == 503
    assert refresh_not_configured.value.status_code == 503

    good_settings = type(
        "Settings",
        (),
        {
            "frontend_app_url": "https://app.example.com",
            "auth_session_secret": "state-secret-state-secret-state-secret",
            "linuxdo_client_id": "ld-client",
            "linuxdo_client_secret": "ld-secret",
            "linuxdo_scope": "openid profile email",
            "linuxdo_authorize_url": "https://connect.linux.do/oauth2/authorize",
            "auth_session_expire_hours": 12,
            "turnstile_secret_key": "turnstile-secret",
        },
    )()
    with patch("ideago.api.routes.auth.get_settings", return_value=good_settings):
        with pytest.raises(HTTPException) as invalid_state:
            auth_route._parse_state_token("not-a-jwt")
        with pytest.raises(HTTPException) as invalid_redirect:
            await auth_route.linuxdo_start(
                request,
                Response(),
                auth_route.LinuxDoStartRequest(
                    redirect_to="ftp://evil.example.com", captcha_token="ok"
                ),
            )
    assert invalid_state.value.status_code == 400
    assert invalid_redirect.value.status_code == 400

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        pytest.raises(HTTPException) as missing_captcha,
    ):
        await auth_route.linuxdo_start(
            request,
            Response(),
            auth_route.LinuxDoStartRequest(
                redirect_to="https://app.example.com/auth/callback",
                captcha_token=None,
            ),
        )
    assert missing_captcha.value.status_code == 400

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        patch(
            "ideago.api.routes.auth._verify_turnstile_token",
            new=AsyncMock(return_value=False),
        ),
        pytest.raises(HTTPException) as invalid_captcha,
    ):
        await auth_route.linuxdo_start(
            request,
            Response(),
            auth_route.LinuxDoStartRequest(
                redirect_to="https://app.example.com/auth/callback",
                captcha_token="bad-token",
            ),
        )
    assert invalid_captcha.value.status_code == 401

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        patch(
            "ideago.api.routes.auth._verify_turnstile_token",
            new=AsyncMock(return_value=True),
        ),
    ):
        redirect_response = await auth_route.linuxdo_start(
            request,
            Response(),
            auth_route.LinuxDoStartRequest(
                redirect_to="https://app.example.com/auth/callback",
                captcha_token="good-token",
            ),
        )
    assert redirect_response.status_code == 302
    assert redirect_response.headers["location"].startswith(
        "https://connect.linux.do/oauth2/authorize?"
    )

    state = "signed-state-token"
    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        patch(
            "ideago.api.routes.auth._parse_state_token",
            side_effect=HTTPException(status_code=400, detail="bad state"),
        ),
    ):
        bad_state_redirect = await auth_route.linuxdo_callback(
            request, code="ok", state=state
        )
    assert "bad+state" in bad_state_redirect.headers["location"]

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        patch(
            "ideago.api.routes.auth._parse_state_token",
            return_value={
                "bh": auth_route._hash_state_binding(_TEST_OAUTH_BINDING),
                "redirect_to": "https://evil.example.com/callback",
            },
        ),
    ):
        provider_error_redirect = await auth_route.linuxdo_callback(
            request,
            code="ok",
            state=state,
            error="access_denied",
            error_description="provider denied",
        )
    assert provider_error_redirect.headers["location"].startswith(
        "https://app.example.com/auth/callback?"
    )

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        patch(
            "ideago.api.routes.auth._parse_state_token",
            return_value={
                "bh": auth_route._hash_state_binding(_TEST_OAUTH_BINDING),
                "redirect_to": "http://app.example.com/auth/callback",
            },
        ),
    ):
        downgraded_redirect = await auth_route.linuxdo_callback(
            request,
            code="ok",
            state=state,
            error="access_denied",
            error_description="provider denied",
        )
    assert downgraded_redirect.headers["location"].startswith(
        "https://app.example.com/auth/callback?"
    )

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        patch(
            "ideago.api.routes.auth._parse_state_token",
            return_value={
                "bh": auth_route._hash_state_binding(_TEST_OAUTH_BINDING),
                "redirect_to": "https://app.example.com/auth/callback?provider=linuxdo&returnTo=%2Freports%2Fr-1",
            },
        ),
        patch(
            "ideago.api.routes.auth._exchange_linuxdo_code",
            new=AsyncMock(side_effect=HTTPException(status_code=400, detail="boom")),
        ),
    ):
        exchange_error = await auth_route.linuxdo_callback(
            request, code="ok", state=state, error=None, error_description=None
        )
    exchange_error_url = urlparse(exchange_error.headers["location"])
    exchange_error_query = parse_qs(exchange_error_url.query)
    assert exchange_error_url.scheme == "https"
    assert exchange_error_url.netloc == "app.example.com"
    assert exchange_error_url.path == "/auth/callback"
    assert exchange_error_query["provider"] == ["linuxdo"]
    assert exchange_error_query["returnTo"] == ["/reports/r-1"]
    assert exchange_error_query["error"] == ["linuxdo_auth"]
    assert exchange_error_query["error_description"] == ["boom"]

    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        patch(
            "ideago.api.routes.auth._parse_state_token",
            return_value={
                "bh": auth_route._hash_state_binding(_TEST_OAUTH_BINDING),
                "redirect_to": "https://app.example.com/auth/callback",
            },
        ),
        patch(
            "ideago.api.routes.auth._exchange_linuxdo_code",
            new=AsyncMock(side_effect=RuntimeError("unexpected")),
        ),
        patch("ideago.api.routes.auth.logger.exception") as log_exception,
    ):
        unexpected_error = await auth_route.linuxdo_callback(
            request, code="ok", state=state, error=None, error_description=None
        )
    assert "Authentication+failed" in unexpected_error.headers["location"]
    log_exception.assert_called_once_with("LinuxDo OAuth callback failed")

    bad_payload = jwt.encode(
        {"email": "u@example.com", "aud": "ideago-auth"},
        good_settings.auth_session_secret,
        algorithm="HS256",
    )
    bad_refresh_request = type(
        "Req",
        (),
        {"headers": {"Authorization": f"Bearer {bad_payload}"}, "cookies": {}},
    )()
    with (
        patch("ideago.api.routes.auth.get_settings", return_value=good_settings),
        pytest.raises(HTTPException) as invalid_payload,
    ):
        await auth_route.refresh_token(bad_refresh_request, Response())
    assert invalid_payload.value.status_code == 401

    user = auth_route.AuthUser(id="uid", email="u@example.com")
    with (
        patch(
            "ideago.api.routes.auth.ensure_profile_exists",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "ideago.api.routes.auth.get_profile",
            new=AsyncMock(return_value={"display_name": "Alice"}),
        ),
        patch(
            "ideago.api.routes.auth.update_profile",
            new=AsyncMock(return_value={"error": "profile_update_failed"}),
        ),
        pytest.raises(AppError) as profile_update_error,
    ):
        await auth_route.update_my_profile(
            auth_route.ProfileUpdatePayload(display_name="n", bio="b"),
            user,
        )
    assert profile_update_error.value.status_code == 503


@pytest.mark.asyncio
async def test_billing_validate_redirect_and_service_paths() -> None:
    good_settings = type(
        "Settings",
        (),
        {
            "frontend_app_url": "https://app.example.com",
            "stripe_secret_key": "sk_test_x",
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
            "stripe_webhook_secret": "whsec",
        },
    )()
    bad_settings = type(
        "Settings",
        (),
        {
            "frontend_app_url": "",
            "stripe_secret_key": "",
            "supabase_url": "",
            "supabase_service_role_key": "",
            "stripe_webhook_secret": "whsec",
        },
    )()
    fake_http_client = AsyncMock()
    fake_http_client.get = AsyncMock(
        side_effect=[
            _AdminFakeResponse(200, payload=[{"stripe_customer_id": "cus_existing"}]),
            _AdminFakeResponse(200, payload=[{}]),
        ]
    )
    fake_http_client.patch = AsyncMock(
        side_effect=[_AdminFakeResponse(204), _AdminFakeResponse(500, text="fail")]
    )

    class _Customer:
        id = "cus_new"

    class _Session:
        def __init__(self, url: str | None) -> None:
            self.url = url

    fake_event = type(
        "Event",
        (),
        {
            "id": "evt_1",
            "type": "checkout.session.completed",
            "data": type(
                "Data",
                (),
                {"object": {"customer": "cus_1", "subscription": "sub_1"}},
            )(),
        },
    )()

    with (
        patch("ideago.api.routes.billing.get_settings", return_value=bad_settings),
        pytest.raises(AppError),
    ):
        billing_route._validate_redirect_url("https://app.example.com/ok", "return_url")

    with patch("ideago.api.routes.billing.get_settings", return_value=good_settings):
        billing_route._validate_redirect_url("https://app.example.com/ok", "return_url")
        with pytest.raises(AppError):
            billing_route._validate_redirect_url(
                "ftp://app.example.com/ok", "return_url"
            )
        with pytest.raises(AppError):
            billing_route._validate_redirect_url(
                "http://app.example.com/ok", "return_url"
            )
        with pytest.raises(AppError):
            billing_route._validate_redirect_url(
                "https://evil.example.com/ok", "return_url"
            )

    with (
        _patch_settings("ideago.billing.stripe_service", good_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            return_value=fake_http_client,
        ),
        patch(
            "ideago.billing.stripe_service.stripe.Customer.create",
            return_value=_Customer(),
        ),
        patch(
            "ideago.billing.stripe_service.stripe.checkout.Session.create",
            return_value=_Session("https://checkout.example.com"),
        ),
        patch(
            "ideago.billing.stripe_service.stripe.billing_portal.Session.create",
            return_value=_Session("https://portal.example.com"),
        ),
        patch(
            "ideago.billing.stripe_service.stripe.Webhook.construct_event",
            return_value=fake_event,
        ),
    ):
        assert stripe_service._configure() is True
        assert stripe_service.is_configured() is True
        assert (
            await stripe_service.get_or_create_customer("uid", "u@example.com")
            == "cus_existing"
        )
        assert (
            await stripe_service.get_or_create_customer("uid", "u@example.com")
            == "cus_new"
        )
        assert (
            await stripe_service.create_checkout_session(
                customer_id="cus_new",
                price_id="price_1",
                success_url="https://app.example.com/success",
                cancel_url="https://app.example.com/cancel",
            )
            == "https://checkout.example.com"
        )
        assert (
            await stripe_service.create_portal_session(
                customer_id="cus_new",
                return_url="https://app.example.com/profile",
            )
            == "https://portal.example.com"
        )
        assert stripe_service.construct_webhook_event(b"{}", "sig").id == "evt_1"

    with _patch_settings("ideago.billing.stripe_service", bad_settings):
        assert stripe_service._configure() is False
        assert stripe_service.is_configured() is False
        with pytest.raises(RuntimeError):
            await stripe_service.get_or_create_customer("uid", "u@example.com")


@pytest.mark.asyncio
async def test_billing_and_reports_remaining_success_and_error_branches(
    tmp_path,
) -> None:
    user = billing_route.AuthUser(id="uid", email="u@example.com")

    with pytest.raises(AppError) as checkout_unavailable:
        await billing_route.create_checkout(
            billing_route.CheckoutRequest(
                success_url="https://app.example.com/success",
                cancel_url="https://app.example.com/cancel",
            ),
            user,
        )

    with (
        patch("ideago.api.routes.billing.is_configured", return_value=False),
        pytest.raises(AppError) as webhook_not_configured,
    ):
        await billing_route.stripe_webhook(
            type(
                "Req",
                (),
                {"headers": {}, "body": AsyncMock(return_value=b"{}")},
            )()
        )

    with pytest.raises(AppError) as portal_unavailable:
        await billing_route.create_portal(
            billing_route.PortalRequest(return_url="https://app.example.com/profile"),
            user,
        )

    assert checkout_unavailable.value.status_code == 404
    assert checkout_unavailable.value.code == ErrorCode.NOT_FOUND
    assert portal_unavailable.value.status_code == 404
    assert portal_unavailable.value.code == ErrorCode.NOT_FOUND
    assert webhook_not_configured.value.status_code == 503

    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report = _make_test_report()
    await cache.put(report, user_id="uid")
    await cache.put_status(
        "processing-from-status", "processing", "query", user_id="uid"
    )
    report_user = auth_route.AuthUser(id="uid", email="u@example.com")

    assert reports_route._parse_status_updated_at(None) is None
    assert reports_route._parse_status_updated_at("not-a-date") is None

    with patch("ideago.api.routes.reports.get_cache", return_value=cache):
        processing_response = await reports_route.get_report(
            "processing-from-status",
            user=report_user,
        )
        deleted = await reports_route.delete_report(
            _audit_request(), report.id, user=report_user
        )

    assert processing_response.status_code == 202
    assert deleted == {"status": "deleted"}

    with (
        patch("ideago.api.routes.reports.get_cache", return_value=cache),
        pytest.raises(AppError) as export_missing,
    ):
        await reports_route.export_report("missing-report", user=report_user)

    rich_report = _make_test_report()
    rich_report.go_no_go = "Go build it"
    rich_report.market_summary = "Big market"
    rich_report.differentiation_angles = ["Faster onboarding"]
    rich_report.competitors[0].features = ["AI"]
    rich_report.competitors[0].pricing = "$10"
    rich_report.competitors[0].strengths = ["Speed"]
    rich_report.competitors[0].weaknesses = ["Breadth"]
    markdown = reports_route._report_to_markdown(rich_report)
    minimal_report = _make_test_report()
    minimal_report.market_summary = ""
    minimal_report.pain_signals = []
    minimal_report.commercial_signals = []
    minimal_report.whitespace_opportunities = []
    minimal_report.competitors = []
    minimal_report.differentiation_angles = []
    minimal_markdown = reports_route._report_to_markdown(minimal_report)

    assert export_missing.value.status_code == 404
    assert "Recommendation" in markdown
    assert "Why Now" in markdown
    assert "Pain Signals" in markdown
    assert "Commercial Signals" in markdown
    assert "Whitespace Opportunities" in markdown
    assert "Features" in markdown
    assert "Pricing" in markdown
    assert "Strengths" in markdown
    assert "Weaknesses" in markdown
    assert "Differentiation Angles" in markdown
    assert "Evidence" in markdown
    assert "Confidence" in markdown
    assert "Evidence And Confidence" not in markdown
    assert markdown.index("## Recommendation") < markdown.index("## Why Now")
    assert markdown.index("## Why Now") < markdown.index("## Pain Signals")
    assert markdown.index("## Pain Signals") < markdown.index("## Commercial Signals")
    assert markdown.index("## Commercial Signals") < markdown.index(
        "## Whitespace Opportunities"
    )
    assert markdown.index("## Whitespace Opportunities") < markdown.index(
        "## Competitors"
    )
    assert markdown.index("## Competitors") < markdown.index("## Evidence")
    assert markdown.index("## Evidence") < markdown.index("## Confidence")
    assert markdown.index("## Confidence") < markdown.index("## Data Sources")
    assert markdown.index("## Confidence") < markdown.index("## Report Metadata")
    assert markdown.index("## Data Sources") < markdown.index("## Report Metadata")
    assert "## Why Now" not in minimal_markdown
    assert "## Pain Signals" not in minimal_markdown
    assert "## Commercial Signals" not in minimal_markdown
    assert "## Whitespace Opportunities" not in minimal_markdown
    assert "## Competitors" not in minimal_markdown
    assert minimal_markdown.index("## Recommendation") < minimal_markdown.index(
        "## Evidence"
    )
    assert minimal_markdown.index("## Evidence") < minimal_markdown.index(
        "## Confidence"
    )
    assert minimal_markdown.index("## Confidence") < minimal_markdown.index(
        "## Data Sources"
    )
    assert minimal_markdown.index("## Data Sources") < minimal_markdown.index(
        "## Report Metadata"
    )


def test_report_detail_v2_field_order_contract() -> None:
    assert tuple(ReportDetailV2.model_fields.keys()) == REPORT_DETAIL_V2_FIELD_ORDER


@pytest.mark.asyncio
async def test_billing_user_routes_are_temporarily_unavailable() -> None:
    user = billing_route.AuthUser(id="uid", email="u@example.com")

    with pytest.raises(AppError) as checkout_error:
        await billing_route.create_checkout(
            billing_route.CheckoutRequest(
                success_url="https://app.example.com/success",
                cancel_url="https://app.example.com/cancel",
            ),
            user,
        )

    with pytest.raises(AppError) as portal_error:
        await billing_route.create_portal(
            billing_route.PortalRequest(return_url="https://app.example.com/profile"),
            user,
        )

    with pytest.raises(AppError) as status_error:
        await billing_route.get_subscription_status(user)

    assert checkout_error.value.status_code == 404
    assert checkout_error.value.code == ErrorCode.NOT_FOUND
    assert portal_error.value.status_code == 404
    assert portal_error.value.code == ErrorCode.NOT_FOUND
    assert status_error.value.status_code == 404
    assert status_error.value.code == ErrorCode.NOT_FOUND


@pytest.mark.asyncio
async def test_billing_claim_event_handle_webhook_and_routes() -> None:
    fake_settings = type(
        "Settings",
        (),
        {
            "frontend_app_url": "https://app.example.com",
            "stripe_pro_price_id": "price_1",
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
            "stripe_webhook_secret": "whsec",
            "stripe_secret_key": "sk_test_x",
        },
    )()
    claim_client = AsyncMock()
    claim_client.post = AsyncMock(
        side_effect=[
            _AdminFakeResponse(201, payload=[{"event_id": "evt_1"}]),
            _AdminFakeResponse(409, payload=[]),
            RuntimeError("network"),
        ]
    )
    webhook_client = AsyncMock()
    webhook_client.patch = AsyncMock(return_value=_AdminFakeResponse(204))
    # One Supabase pool serves both the idempotency ledger and profile updates.
    webhook_client.post = claim_client.post
    request = type(
        "Req",
        (),
        {
            "headers": {"stripe-signature": "sig"},
            "body": AsyncMock(return_value=b"{}"),
        },
    )()
    user = billing_route.AuthUser(id="uid", email="u@example.com")
    completed_event = type(
        "Event",
        (),
        {
            "id": "evt_1",
            "type": "checkout.session.completed",
            "data": type(
                "Data",
                (),
                {"object": {"customer": "cus_1", "subscription": "sub_1"}},
            )(),
        },
    )()
    deleted_event = type(
        "Event",
        (),
        {
            "id": "evt_2",
            "type": "customer.subscription.deleted",
            "data": type(
                "Data",
                (),
                {"object": {"customer": "cus_1", "status": "canceled"}},
            )(),
        },
    )()
    unknown_event = type(
        "Event",
        (),
        {
            "id": "evt_3",
            "type": "other.event",
            "data": type("Data", (), {"object": {}})(),
        },
    )()

    with (
        _patch_settings("ideago.billing.stripe_service", fake_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            return_value=webhook_client,
        ),
    ):
        assert (
            await stripe_service._try_claim_event("evt_1", "checkout.session.completed")
            is True
        )
        assert (
            await stripe_service._try_claim_event("evt_1", "checkout.session.completed")
            is False
        )
        assert await stripe_service._try_claim_event("evt_2", "other.event") is True
        await stripe_service.handle_webhook_event(completed_event)
        await stripe_service.handle_webhook_event(deleted_event)
        await stripe_service.handle_webhook_event(unknown_event)

    with (
        patch("ideago.api.routes.billing.is_configured", return_value=False),
        pytest.raises(AppError) as not_configured,
    ):
        await billing_route.create_checkout(
            billing_route.CheckoutRequest(
                success_url="https://app.example.com/success",
                cancel_url="https://app.example.com/cancel",
            ),
            user,
        )

    with pytest.raises(AppError) as checkout_unavailable:
        await billing_route.create_checkout(
            billing_route.CheckoutRequest(
                success_url="https://app.example.com/success",
                cancel_url="https://app.example.com/cancel",
            ),
            user,
        )

    with pytest.raises(AppError) as status_unavailable:
        await billing_route.get_subscription_status(user)

    with pytest.raises(AppError) as portal_unavailable:
        await billing_route.create_portal(
            billing_route.PortalRequest(return_url="https://app.example.com/profile"),
            user,
        )

    with (
        patch("ideago.api.routes.billing.is_configured", return_value=True),
        patch(
            "ideago.api.routes.billing.construct_webhook_event",
            side_effect=RuntimeError("bad sig"),
        ),
        pytest.raises(AppError) as invalid_sig,
    ):
        await billing_route.stripe_webhook(request)

    with (
        patch("ideago.api.routes.billing.is_configured", return_value=True),
        patch(
            "ideago.api.routes.billing.construct_webhook_event",
            return_value=completed_event,
        ),
        patch(
            "ideago.api.routes.billing.handle_webhook_event",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ),
        pytest.raises(AppError) as webhook_error,
    ):
        await billing_route.stripe_webhook(request)

    with (
        patch("ideago.api.routes.billing.is_configured", return_value=True),
        patch(
            "ideago.api.routes.billing.construct_webhook_event",
            return_value=completed_event,
        ),
        patch(
            "ideago.api.routes.billing.handle_webhook_event",
            new=AsyncMock(return_value=None),
        ),
    ):
        ok = await billing_route.stripe_webhook(request)

    assert not_configured.value.status_code == 404
    assert checkout_unavailable.value.status_code == 404
    assert status_unavailable.value.status_code == 404
    assert portal_unavailable.value.status_code == 404
    assert invalid_sig.value.status_code == 400
    assert webhook_error.value.status_code == 500
    assert ok == {"received": True}


@pytest.mark.asyncio
async def test_admin_routes_and_notifications() -> None:
    admin_user = admin_route.AuthUser(
        id="admin-id", email="admin@example.com", role="admin"
    )
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://example.supabase.co",
            "supabase_service_role_key": "srk",
        },
    )()
    plan_client = AsyncMock()
    plan_client.post = AsyncMock(
        return_value=_AdminFakeResponse(
            200,
            payload={
                "total_users": 10,
                "total_reports": 8,
                "active_processing": 2,
                "plan_breakdown": {"free": 1, "pro": 1},
            },
        )
    )
    admin_route._clear_admin_stats_cache()

    with (
        patch(
            "ideago.api.routes.admin.list_profiles",
            new=AsyncMock(return_value=([{"id": "u1"}], 1)),
        ),
        patch(
            "ideago.api.routes.admin.set_user_quota",
            new=AsyncMock(return_value={"id": "u1", "plan_limit": 20}),
        ),
        patch("ideago.api.routes.admin.log_audit_event", new=AsyncMock()),
        _patch_settings("ideago.api.routes.admin", fake_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            return_value=(plan_client),
        ),
        patch(
            "ideago.api.routes.admin.app_metrics.snapshot", return_value={"requests": 1}
        ),
        patch(
            "ideago.api.routes.health.detailed_health_check",
            new=AsyncMock(return_value={"status": "ok"}),
        ),
    ):
        users = await admin_route.admin_list_users(
            limit=10, offset=5, _admin=admin_user
        )
        updated = await admin_route.admin_set_quota(
            "u1",
            admin_route.QuotaAdjustment(plan_limit=20),
            _admin=admin_user,
        )
        stats = await admin_route.admin_system_stats(_admin=admin_user)
        cached_stats = await admin_route.admin_system_stats(_admin=admin_user)
        metrics = await admin_route.admin_metrics(_admin=admin_user)
        health = await admin_route.admin_health(_admin=admin_user)

    with (
        patch(
            "ideago.api.routes.admin.set_user_quota",
            new=AsyncMock(return_value={"error": "update_failed"}),
        ),
        pytest.raises(AppError) as quota_exc,
    ):
        await admin_route.admin_set_quota(
            "u1",
            admin_route.QuotaAdjustment(plan_limit=10),
            _admin=admin_user,
        )

    with (
        patch(
            "ideago.api.routes.admin.list_profiles",
            new=AsyncMock(side_effect=DependencyUnavailableError("profiles_down")),
        ),
        pytest.raises(DependencyUnavailableError),
    ):
        await admin_route.admin_list_users(limit=10, offset=0, _admin=admin_user)

    with (
        patch(
            "ideago.api.routes.admin.set_user_quota",
            new=AsyncMock(side_effect=DependencyUnavailableError("quota_down")),
        ),
        pytest.raises(DependencyUnavailableError),
    ):
        await admin_route.admin_set_quota(
            "u1",
            admin_route.QuotaAdjustment(plan_limit=10),
            _admin=admin_user,
        )

    degraded_plan_client = AsyncMock()
    degraded_plan_client.post = AsyncMock(
        return_value=_AdminFakeResponse(500, text="fail")
    )
    admin_route._clear_admin_stats_cache()
    with (
        _patch_settings("ideago.api.routes.admin", fake_settings),
        patch(
            "ideago.http.supabase.get_supabase_client",
            return_value=(degraded_plan_client),
        ),
    ):
        degraded_stats = await admin_route.admin_system_stats(_admin=admin_user)

    sent_messages: list[dict[str, str]] = []

    class _Sender:
        async def send(self, **kwargs: str) -> bool:
            sent_messages.append(kwargs)
            return kwargs["to"] == "u@example.com"

    with patch(
        "ideago.notifications.service.get_notification_sender", return_value=_Sender()
    ):
        assert (
            await notification_service.notify_quota_warning("u@example.com", 4, 5)
            is True
        )
        assert "4 of 5 analyses today" in sent_messages[0]["body_text"]
        assert (
            await notification_service.notify_report_ready(
                "u@example.com", "report-1", "A very long query"
            )
            is True
        )

    sender = notification_service.LogNotificationSender()
    assert (
        await sender.send(
            to="u@example.com",
            subject="hello",
            body_text="body",
        )
        is True
    )
    assert users == {
        "items": [{"id": "u1"}],
        "total": 1,
        "has_next": False,
        "limit": 10,
        "offset": 5,
    }
    assert updated["plan_limit"] == 20
    assert stats.total_users == 10
    assert stats.total_reports == 8
    assert stats.active_processing == 2
    assert stats.plan_breakdown == {"free": 1, "pro": 1}
    assert cached_stats == stats
    assert plan_client.post.await_count == 1
    assert metrics == {"requests": 1}
    assert health == {"status": "ok"}
    assert quota_exc.value.status_code == 400
    assert degraded_stats.total_users is None
    assert degraded_stats.total_reports is None
    assert degraded_stats.active_processing is None
    assert degraded_stats.plan_breakdown == {}


# ── Multi-user isolation tests ────────────────────────────────────────


def test_user_b_cannot_view_user_a_report(tmp_path) -> None:
    """User B gets a fail-closed not found when accessing user A's report."""
    report = _make_test_report()
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    asyncio.run(cache.put(report, user_id="user-a-id"))

    auth_secret = "test-session-secret-0123456789abcdef"
    fake_auth = type(
        "Settings",
        (),
        {
            "auth_session_secret": auth_secret,
            "supabase_url": "",
            "supabase_anon_key": "",
        },
    )()
    token_b = jwt.encode(
        {"sub": "user-b-id", "email": "b@test.com", "aud": "ideago-auth"},
        auth_secret,
        algorithm="HS256",
    )
    app = create_app()

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_auth),
        patch("ideago.api.dependencies._cache", cache),
        patch("ideago.api.dependencies.get_cache", return_value=cache),
        TestClient(
            app,
            headers={
                "X-Requested-With": "IdeaGo",
                "Authorization": f"Bearer {token_b}",
            },
        ) as client_b,
    ):
        response = client_b.get(f"/api/v1/reports/{report.id}")
    assert response.status_code == 404


def test_user_b_cannot_delete_user_a_report(tmp_path) -> None:
    """User B gets a fail-closed not found when deleting user A's report."""
    report = _make_test_report()
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    asyncio.run(cache.put(report, user_id="user-a-id"))

    auth_secret = "test-session-secret-0123456789abcdef"
    fake_auth = type(
        "Settings",
        (),
        {
            "auth_session_secret": auth_secret,
            "supabase_url": "",
            "supabase_anon_key": "",
        },
    )()
    token_b = jwt.encode(
        {"sub": "user-b-id", "email": "b@test.com", "aud": "ideago-auth"},
        auth_secret,
        algorithm="HS256",
    )
    app = create_app()

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_auth),
        patch("ideago.api.dependencies._cache", cache),
        patch("ideago.api.dependencies.get_cache", return_value=cache),
        TestClient(
            app,
            headers={
                "X-Requested-With": "IdeaGo",
                "Authorization": f"Bearer {token_b}",
            },
        ) as client_b,
    ):
        response = client_b.delete(f"/api/v1/reports/{report.id}")
    assert response.status_code == 404


def test_user_b_cannot_export_user_a_report(tmp_path) -> None:
    """User B gets a fail-closed not found when exporting user A's report."""
    report = _make_test_report()
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    asyncio.run(cache.put(report, user_id="user-a-id"))

    auth_secret = "test-session-secret-0123456789abcdef"
    fake_auth = type(
        "Settings",
        (),
        {
            "auth_session_secret": auth_secret,
            "supabase_url": "",
            "supabase_anon_key": "",
        },
    )()
    token_b = jwt.encode(
        {"sub": "user-b-id", "email": "b@test.com", "aud": "ideago-auth"},
        auth_secret,
        algorithm="HS256",
    )
    app = create_app()

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_auth),
        patch("ideago.api.dependencies._cache", cache),
        patch("ideago.api.dependencies.get_cache", return_value=cache),
        TestClient(
            app,
            headers={
                "X-Requested-With": "IdeaGo",
                "Authorization": f"Bearer {token_b}",
            },
        ) as client_b,
    ):
        response = client_b.get(f"/api/v1/reports/{report.id}/export")
    assert response.status_code == 404


def test_owner_check_falls_back_to_status_user_id(tmp_path) -> None:
    """When report.user_id is empty, owner check uses status.user_id."""
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_id = "processing-report-x"
    asyncio.run(
        cache.put_status(
            report_id,
            "processing",
            "test query",
            user_id="user-a-id",
        )
    )

    auth_secret = "test-session-secret-0123456789abcdef"
    fake_auth = type(
        "Settings",
        (),
        {
            "auth_session_secret": auth_secret,
            "supabase_url": "",
            "supabase_anon_key": "",
        },
    )()
    token_b = jwt.encode(
        {"sub": "user-b-id", "email": "b@test.com", "aud": "ideago-auth"},
        auth_secret,
        algorithm="HS256",
    )
    app = create_app()

    with (
        patch("ideago.auth.dependencies.get_settings", return_value=fake_auth),
        patch("ideago.api.routes.reports.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.reports.is_report_id_processing",
            return_value=False,
        ),
        TestClient(
            app,
            headers={
                "X-Requested-With": "IdeaGo",
                "Authorization": f"Bearer {token_b}",
            },
        ) as client_b,
    ):
        response = client_b.get(f"/api/v1/reports/{report_id}/status")
    assert response.status_code == 200
    assert response.json()["status"] == "not_found"


def test_same_query_different_users_separate_pipelines(tmp_path) -> None:
    """Two users with the same query get separate report IDs (dedup is per-user)."""
    auth_secret = "test-session-secret-0123456789abcdef"
    fake_auth = Settings(
        _env_file=None,
        environment="development",
        auth_session_secret=auth_secret,
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
    )

    async def fake_run(_q: str, _r: str, _u: str = "", **_kw: object) -> None:
        await asyncio.sleep(1)

    query = "I want to build a todo app"
    report_ids = []

    for uid, email in [("user-a", "a@test.com"), ("user-b", "b@test.com")]:
        token = jwt.encode(
            {"sub": uid, "email": email, "aud": "ideago-auth"},
            auth_secret,
            algorithm="HS256",
        )
        with (
            patch("ideago.auth.dependencies.get_settings", return_value=fake_auth),
            _patch_settings("ideago.api.dependencies", fake_auth),
            patch("ideago.api.app.get_settings", return_value=fake_auth),
            patch("ideago.http.supabase.is_configured", return_value=False),
            patch("ideago.api.routes.analyze._run_pipeline", new=fake_run),
        ):
            app = create_app()
            with TestClient(
                app,
                headers={
                    "X-Requested-With": "IdeaGo",
                    "Authorization": f"Bearer {token}",
                },
            ) as c:
                resp = c.post("/api/v1/analyze", json={"query": query})
                assert resp.status_code == 200
                report_ids.append(resp.json()["report_id"])

    assert len(set(report_ids)) == 2, "Different users should get different report IDs"


def test_cache_isolation_between_users(tmp_path) -> None:
    """Cache get() with user_id only returns reports owned by that user."""
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report_a = _make_test_report()
    asyncio.run(cache.put(report_a, user_id="user-a"))

    result_a = asyncio.run(cache.get("test_cache_key", user_id="user-a"))
    assert result_a is not None
    assert result_a.id == report_a.id

    result_b = asyncio.run(cache.get("test_cache_key", user_id="user-b"))
    assert result_b is None, "User B should not see user A's cached report"


def test_file_cache_put_status_stores_user_id(tmp_path) -> None:
    """FileCache.put_status must persist user_id in the status JSON file."""
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    asyncio.run(
        cache.put_status(
            "report-xyz",
            "processing",
            "test query",
            user_id="uid-123",
        )
    )
    status = asyncio.run(cache.get_status("report-xyz"))
    assert status is not None
    assert status["user_id"] == "uid-123"


def test_open_redirect_blocked_when_frontend_url_empty() -> None:
    """_is_safe_redirect must reject any URL when frontend_app_url is empty."""
    from ideago.api.routes.auth import _is_safe_redirect

    fake_settings = type("Settings", (), {"frontend_app_url": ""})()
    with patch("ideago.api.routes.auth.get_settings", return_value=fake_settings):
        assert not _is_safe_redirect("https://evil.com/steal")
        assert not _is_safe_redirect("https://ideago.simonsun.cc/callback")


def test_quota_fails_closed_on_rpc_error() -> None:
    """An RPC error means quota is unknown: fail closed as dependency-unavailable."""
    fake_settings = type(
        "Settings",
        (),
        {
            "supabase_url": "https://test.supabase.co",
            "supabase_service_role_key": "key",
        },
    )()

    class _FakeClient:
        async def post(self, *_a, **_kw):
            return httpx.Response(500, text="Internal Server Error")

    with (
        patch("ideago.http.supabase.is_configured", return_value=True),
        _patch_settings("ideago.auth.supabase_admin", fake_settings),
        patch("ideago.http.supabase.get_supabase_client", return_value=_FakeClient()),
        pytest.raises(DependencyUnavailableError),
    ):
        asyncio.run(supabase_admin.check_and_increment_quota("uid"))


def test_unhandled_errors_reach_sentry_only_when_initialized() -> None:
    from ideago.api import exception_handlers

    boom = RuntimeError("boom")
    with (
        patch.object(
            exception_handlers.sentry_sdk, "is_initialized", return_value=False
        ),
        patch.object(exception_handlers.sentry_sdk, "capture_exception") as capture,
    ):
        exception_handlers._capture_unhandled(boom, trace_id="t1", path="/x")
    capture.assert_not_called()

    with (
        patch.object(
            exception_handlers.sentry_sdk, "is_initialized", return_value=True
        ),
        patch.object(exception_handlers.sentry_sdk, "capture_exception") as capture,
    ):
        exception_handlers._capture_unhandled(boom, trace_id="t1", path="/x")
    capture.assert_called_once_with(boom)
