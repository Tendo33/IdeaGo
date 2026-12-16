"""The one set of lenient converters for upstream JSON values."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from ideago.utils.coerce import (
    non_negative_float,
    non_negative_int,
    optional_float,
    optional_int,
    parse_utc_datetime,
    positive_int,
    to_float,
    to_int,
    to_local_iso_date,
    to_str,
    to_utc_iso,
    unix_to_utc_iso,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (7, 7),
        (7.9, 7),
        ("12", 12),
        (" 12 ", 12),
        ("12.7", 12),
        ("", None),
        ("abc", None),
        (True, None),
        (None, None),
        (float("inf"), None),
        (float("nan"), None),
        ([1], None),
    ],
)
def test_optional_int(value: object, expected: int | None) -> None:
    assert optional_int(value) == expected
    assert to_int(value) == (expected if expected is not None else 0)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(2, 2.0), (2.5, 2.5), ("2.5", 2.5), (False, None), ("x", None), (None, None)],
)
def test_optional_float(value: object, expected: float | None) -> None:
    assert optional_float(value) == expected
    assert to_float(value) == (expected if expected is not None else 0.0)


def test_to_str() -> None:
    assert to_str("  a  ") == "a"
    assert to_str(3) == ""
    assert to_str(None) == ""


def test_parse_utc_datetime() -> None:
    utc = timezone.utc
    assert parse_utc_datetime("2024-01-02T03:04:05Z") == datetime(
        2024, 1, 2, 3, 4, 5, tzinfo=utc
    )
    assert parse_utc_datetime("2024-01-02T03:04:05") == datetime(
        2024, 1, 2, 3, 4, 5, tzinfo=utc
    )
    assert parse_utc_datetime("2024-01-02T03:04:05-05:00") == datetime(
        2024, 1, 2, 8, 4, 5, tzinfo=utc
    )
    assert parse_utc_datetime("not a date") is None
    assert parse_utc_datetime("") is None
    assert parse_utc_datetime(1700000000) is None


def test_to_utc_iso() -> None:
    assert to_utc_iso("2024-01-02T03:04:05+02:00") == "2024-01-02T01:04:05Z"
    assert to_utc_iso(None) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "1970-01-01T00:00:00Z"),
        (1700000000.9, "2023-11-14T22:13:20Z"),
        ("1700000000", "2023-11-14T22:13:20Z"),
        (True, None),
        ("soon", None),
        (1e20, None),
        (None, None),
    ],
)
def test_unix_to_utc_iso(value: object, expected: str | None) -> None:
    assert unix_to_utc_iso(value) == expected


def test_to_local_iso_date_keeps_the_written_calendar_day() -> None:
    assert to_local_iso_date("2024-01-01T23:00:00-05:00") == "2024-01-01"
    assert to_local_iso_date("2024-01-01T23:00:00Z") == "2024-01-01"
    assert to_local_iso_date("garbage") is None


@pytest.mark.parametrize(
    ("value", "positive", "non_negative"),
    [
        (3, 3, 3),
        ("3.7", 3, 3),
        (0, None, 0),
        (-1, None, None),
        (True, None, None),
        ("bad", None, None),
    ],
)
def test_bounded_ints(
    value: object, positive: int | None, non_negative: int | None
) -> None:
    assert positive_int(value) == positive
    assert non_negative_int(value) == non_negative


def test_non_negative_float() -> None:
    assert non_negative_float("0.5") == 0.5
    assert non_negative_float(0) == 0.0
    assert non_negative_float(-0.1) is None
    assert non_negative_float(float("inf")) is None
    assert non_negative_float(False) is None
