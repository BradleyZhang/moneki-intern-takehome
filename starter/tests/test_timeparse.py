from datetime import date

import pytest

from kbqa.timeparse import parse_time


TODAY = date(2026, 9, 1)


@pytest.mark.parametrize("query", ["2026-1", "2026-01", "2026.1", "2026/1"])
def test_numeric_year_month_keeps_full_window_and_uses_month_start(query):
    spec = parse_time(f"{query}的退款政策", TODAY)

    assert spec.explicit
    assert spec.year == 2026
    assert spec.windows == [("2026-01-01", "2026-01-31")]
    assert spec.as_of == date(2026, 1, 1)


@pytest.mark.parametrize(
    ("query", "window"),
    [
        ("2025年10月", ("2025-10-01", "2025-10-31")),
        ("2026年10月的退款政策", ("2026-10-01", "2026-10-31")),
        ("2026.10的退款政策", ("2026-10-01", "2026-10-31")),
        ("上个月", ("2026-08-01", "2026-08-31")),
    ],
)
def test_month_only_uses_first_day(query, window):
    spec = parse_time(query, TODAY)

    assert spec.windows == [window]
    assert spec.as_of == date.fromisoformat(window[0])


@pytest.mark.parametrize(
    ("query", "day"),
    [
        ("2026.1.1", 1),
        ("2026/1/1", 1),
        ("2026-1-1", 1),
        ("2026.1.15", 15),
        ("2026年1月15日", 15),
        ("2026-01-15", 15),
        ("2026/1/15", 15),
    ],
)
def test_explicit_day_takes_precedence_over_month(query, day):
    spec = parse_time(query, TODAY)

    expected = date(2026, 1, day)
    assert spec.windows == [(expected.isoformat(), expected.isoformat())]
    assert spec.as_of == expected


@pytest.mark.parametrize("query", ["2026-00", "2026-13", "2026/123", "P2026-1"])
def test_invalid_month_and_identifier_are_not_dates(query):
    assert parse_time(query, TODAY).windows == []
