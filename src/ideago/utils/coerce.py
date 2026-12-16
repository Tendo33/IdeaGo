"""Lenient conversion of untrusted JSON values from upstream APIs.

Upstream payloads (GitHub, Product Hunt, Reddit, App Store, Hacker News, our
own raw_data) are loosely typed. These helpers never raise: a value that is not
a usable number/string/date becomes the "missing" result. Booleans are not
numbers here, even though ``bool`` subclasses ``int``.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

_ISO_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def optional_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        number = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def optional_int(value: object) -> int | None:
    """Integers as-is; floats and numeric strings (``"12"``, ``"12.7"``) truncated."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    number = optional_float(value)
    return int(number) if number is not None else None


def to_float(value: object) -> float:
    number = optional_float(value)
    return number if number is not None else 0.0


def to_int(value: object) -> int:
    number = optional_int(value)
    return number if number is not None else 0


def to_str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def positive_int(value: object) -> int | None:
    """``optional_int`` restricted to ``> 0`` (caps, budgets)."""
    number = optional_int(value)
    return number if number is not None and number > 0 else None


def non_negative_int(value: object) -> int | None:
    """``optional_int`` restricted to ``>= 0`` (counts)."""
    number = optional_int(value)
    return number if number is not None and number >= 0 else None


def non_negative_float(value: object) -> float | None:
    """``optional_float`` restricted to ``>= 0`` (weights, thresholds)."""
    number = optional_float(value)
    return number if number is not None and number >= 0 else None


def parse_utc_datetime(value: object) -> datetime | None:
    """Parse an ISO-8601 string (``Z`` allowed); naive values are taken as UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def to_utc_iso(value: object) -> str | None:
    """ISO-8601 string -> ``YYYY-MM-DDTHH:MM:SSZ`` in UTC."""
    parsed = parse_utc_datetime(value)
    return parsed.strftime(_ISO_UTC_FORMAT) if parsed else None


def to_local_iso_date(value: object) -> str | None:
    """ISO-8601 string -> ``YYYY-MM-DD`` as written, without shifting to UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.date().isoformat()


def unix_to_utc_iso(value: object) -> str | None:
    """Unix seconds (number or numeric string) -> ``YYYY-MM-DDTHH:MM:SSZ``."""
    timestamp = optional_float(value)
    if timestamp is None:
        return None
    try:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime(
            _ISO_UTC_FORMAT
        )
    except (OverflowError, OSError, ValueError):
        return None
