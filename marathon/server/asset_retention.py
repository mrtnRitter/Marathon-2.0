"""Calculate fixed retention deadlines for completed assets."""

from calendar import monthrange
from datetime import datetime, timedelta, timezone
from typing import Literal


def retention_deadline(
    finished_at: datetime,
    mode: Literal["default", "days", "unlimited"],
    days: int | None = None,
) -> datetime | None:
    """Return a UTC retention deadline, or ``None`` for unlimited retention."""
    if finished_at.tzinfo is None or finished_at.utcoffset() is None:
        raise ValueError("finished_at must be timezone-aware")
    if mode not in ("default", "days", "unlimited"):
        raise ValueError("mode must be 'default', 'days', or 'unlimited'")
    if mode != "days" and days is not None:
        raise ValueError("days is only valid when mode is 'days'")
    if mode == "days" and (
        isinstance(days, bool) or not isinstance(days, int) or days <= 0
    ):
        raise ValueError("days must be a positive integer when mode is 'days'")

    finished_utc = finished_at.astimezone(timezone.utc)
    if mode == "unlimited":
        return None
    if mode == "days":
        return finished_utc + timedelta(days=days)

    target_year, month_index = divmod(
        finished_utc.year * 12 + finished_utc.month - 1 + 3, 12
    )
    target_month = month_index + 1
    target_day = min(finished_utc.day, monthrange(target_year, target_month)[1])
    return finished_utc.replace(year=target_year, month=target_month, day=target_day)
