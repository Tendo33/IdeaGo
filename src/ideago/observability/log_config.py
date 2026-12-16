"""Process-wide loguru configuration.

``setup_logging`` runs once, from the process entrypoint (``ideago.__main__``),
and applies ``LOG_LEVEL`` / ``LOG_FILE`` from settings. Modules obtain loggers
with ``get_logger(__name__)``; importing this module has no side effects.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from loguru import logger

if TYPE_CHECKING:
    from ideago.config.settings import Settings

_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
    "<level>{message}</level>"
)


def setup_logging(settings: Settings) -> None:
    """Replace loguru's default sink with stderr plus the configured log file.

    Production disables ``backtrace``/``diagnose`` so exception logs never dump
    local variable values (tokens, user data) into log storage.
    """
    verbose = settings.environment != "production"
    logger.remove()
    sink_options: dict[str, Any] = {
        "level": settings.log_level.upper(),
        "format": _FORMAT,
        "backtrace": verbose,
        "diagnose": verbose,
    }
    logger.add(sys.stderr, **sink_options)
    if settings.log_file.strip():
        log_path = settings.get_log_file_path()
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            logger.add(
                log_path,
                rotation="10 MB",
                retention="1 week",
                compression="gz",
                **sink_options,
            )
        except OSError as exc:
            # Read-only or foreign-owned filesystems must not stop startup.
            # Write directly so LOG_LEVEL cannot hide the degraded logging.
            print(
                f"Log file {log_path} unavailable, logging to stderr only: {exc}",
                file=sys.stderr,
            )


def get_logger(name: str | None = None) -> Any:
    """Return the shared loguru logger, bound to ``name`` when given."""
    if name:
        return logger.bind(name=name)
    return logger


def emit_observability_event(
    logger_instance: Any,
    event_name: str,
    payload: dict[str, Any] | None = None,
    *,
    level: str = "info",
) -> None:
    """Emit a bounded structured observability event.

    Keeps event logs consistent across pipeline modules: one event name and
    one payload object per emission.
    """
    normalized_event = event_name.strip()
    if not normalized_event:
        return
    normalized_payload = payload if isinstance(payload, dict) else {}

    method = getattr(logger_instance, level.lower(), None)
    if not callable(method):
        method = getattr(logger_instance, "info", None)
    if not callable(method):
        return
    method(
        "observability_event={} payload={}",
        normalized_event,
        normalized_payload,
    )
