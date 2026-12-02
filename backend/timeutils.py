"""Timezone helpers for the statutory Asia/Manila (Article 296) timeline."""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone, tzinfo

logger = logging.getLogger(__name__)


def manila_tz() -> tzinfo:
    """Return the Asia/Manila timezone, falling back to a fixed UTC+8 offset."""
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Manila")
    except Exception:
        return timezone(timedelta(hours=8))


MANILA_TZ = manila_tz()


def manila_today() -> date:
    """Current calendar date in the statutory (Asia/Manila) timezone.

    Honors the ``PERFORMA_TODAY`` environment override (``YYYY-MM-DD``) so the
    statutory timeline can be simulated deterministically in development and
    tests (e.g. ``PERFORMA_TODAY=2026-06-15``). Falls back to the real Manila
    date when unset or when the value is not a valid ISO date.
    """
    override = os.getenv("PERFORMA_TODAY")
    if override:
        try:
            return date.fromisoformat(override.strip())
        except ValueError:
            logger.warning(
                "Ignoring invalid PERFORMA_TODAY=%r (expected YYYY-MM-DD); using real date.",
                override,
            )
    return datetime.now(MANILA_TZ).date()


def to_manila(value: datetime) -> datetime:
    """Attach UTC when naive (SQLite drops tzinfo) and convert to Asia/Manila."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(MANILA_TZ)


def manila_day_start_utc(day: date) -> datetime:
    """The UTC instant at which ``day`` begins in Asia/Manila.

    Use for inclusive date-range filters on a UTC-stored timestamp: a row
    belongs to ``day`` when ``created_at >= manila_day_start_utc(day)`` and
    ``created_at < manila_day_start_utc(day + 1)``. Aware so PostgreSQL
    compares correctly; SQLite stores the same UTC wall-clock value (it drops
    tzinfo), so the comparison stays consistent there too.
    """
    start = datetime(day.year, day.month, day.day, tzinfo=MANILA_TZ)
    return start.astimezone(timezone.utc)


__all__ = [
    "MANILA_TZ",
    "manila_day_start_utc",
    "manila_tz",
    "manila_today",
    "to_manila",
]
