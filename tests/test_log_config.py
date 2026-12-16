"""Tests for logger utility module."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from loguru import logger

from ideago.config.settings import Settings
from ideago.observability.log_config import (
    emit_observability_event,
    get_logger,
    setup_logging,
)
from ideago.observability.metrics import _Metrics


def test_setup_logging_applies_level_and_file(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "app.log"
    settings = Settings(
        _env_file=None,
        log_level="warning",
        log_file=str(log_file),
    )
    try:
        setup_logging(settings)
        get_logger("test").info("below-threshold")
        get_logger("test").warning("above-threshold")
        logger.complete()
        written = log_file.read_text()
    finally:
        logger.remove()
        logger.add(sys.stderr)
    assert "above-threshold" in written
    assert "below-threshold" not in written


def test_setup_logging_keeps_stderr_when_log_dir_is_unwritable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    settings = Settings(
        _env_file=None, log_level="error", log_file=str(blocker / "app.log")
    )
    try:
        setup_logging(settings)
        handlers = logger._core.handlers  # type: ignore[attr-defined]
        assert len(handlers) == 1
        assert "logging to stderr only" in capsys.readouterr().err
    finally:
        logger.remove()
        logger.add(sys.stderr)


def test_emit_observability_event_emits_structured_payload() -> None:
    logger = MagicMock()
    payload = {
        "query_family_coverage": {"pain_discovery": 2},
        "degraded_ratio": 0.5,
    }

    emit_observability_event(logger, "retrieval_orchestration_summary", payload)

    logger.info.assert_called_once_with(
        "observability_event={} payload={}",
        "retrieval_orchestration_summary",
        payload,
    )


def test_metrics_record_snapshot_and_reset() -> None:
    metrics = _Metrics()
    metrics.record("/api/v1/health", 200, 10.5)
    metrics.record("/api/v1/analyze", 500, 30.0)

    snapshot = metrics.snapshot()
    assert snapshot["request_count"] == 2
    assert snapshot["error_count"] == 1
    assert snapshot["avg_latency_ms"] == 20.25
    assert snapshot["max_latency_ms"] == 30.0
    assert snapshot["status_codes"] == {200: 1, 500: 1}
    assert snapshot["top_paths"]["/api/v1/health"] == 1

    metrics.reset()
    reset_snapshot = metrics.snapshot()
    assert reset_snapshot["request_count"] == 0
    assert reset_snapshot["error_count"] == 0
    assert reset_snapshot["avg_latency_ms"] == 0
