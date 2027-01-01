from datetime import datetime, timedelta, timezone

import pytest

from marathon.server.asset_retention import retention_deadline


@pytest.mark.parametrize(
    ("finished_at", "expected"),
    [
        (
            datetime(2026, 1, 31, 12, 30, tzinfo=timezone.utc),
            datetime(2026, 4, 30, 12, 30, tzinfo=timezone.utc),
        ),
        (
            datetime(2027, 11, 30, 12, 30, tzinfo=timezone.utc),
            datetime(2028, 2, 29, 12, 30, tzinfo=timezone.utc),
        ),
        (
            datetime(2026, 12, 31, 23, 59, 59, 123456, tzinfo=timezone.utc),
            datetime(2027, 3, 31, 23, 59, 59, 123456, tzinfo=timezone.utc),
        ),
    ],
)
def test_default_retention_adds_three_calendar_months(finished_at, expected):
    assert retention_deadline(finished_at, "default") == expected


def test_non_utc_finished_at_is_converted_before_calendar_calculation():
    finished_at = datetime(
        2026, 2, 1, 0, 30, tzinfo=timezone(timedelta(hours=2))
    )

    assert retention_deadline(finished_at, "default") == datetime(
        2026, 4, 30, 22, 30, tzinfo=timezone.utc
    )


def test_days_adds_positive_24_hour_blocks_in_utc():
    finished_at = datetime(2026, 3, 28, 12, 30, tzinfo=timezone.utc)

    assert retention_deadline(finished_at, "days", days=2) == finished_at + timedelta(
        hours=48
    )


def test_unlimited_retention_has_no_deadline():
    assert retention_deadline(datetime(2026, 1, 1, tzinfo=timezone.utc), "unlimited") is None


@pytest.mark.parametrize(
    ("finished_at", "mode", "days"),
    [
        (datetime(2026, 1, 1), "default", None),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "unknown", None),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "days", None),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "days", 0),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "days", -1),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "days", True),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "days", 1.5),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "default", 1),
        (datetime(2026, 1, 1, tzinfo=timezone.utc), "unlimited", 1),
    ],
)
def test_invalid_retention_arguments_raise_value_error(finished_at, mode, days):
    with pytest.raises(ValueError):
        retention_deadline(finished_at, mode, days=days)
