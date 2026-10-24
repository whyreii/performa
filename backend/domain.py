"""Statutory domain constants and day math for Article 296 of the Labor Code.

Single source of truth for the values fixed in ``ARCHITECTURE.md`` §2/§6a: the
180-day probation term, the Day 150 / 165 / 178 milestones, the 30-day probation
month, and the 80/100 regularizing standard. Routers and the timeline helpers import
from here; they must not re-declare these as literals or re-implement the day
arithmetic (enforced by ``tests/guardrails/test_no_magic_numbers.py``).
"""
from __future__ import annotations

from datetime import date, timedelta

PROBATION_TERM_DAYS = 180
MILESTONE_REVIEW_DAY = 150
MILESTONE_NOTICE_DAY = 165
MILESTONE_CRITICAL_DAY = 178
MILESTONE_DAYS: tuple[int, int, int] = (
    MILESTONE_REVIEW_DAY,
    MILESTONE_NOTICE_DAY,
    MILESTONE_CRITICAL_DAY,
)
REGULARIZATION_HORIZON_DAYS = MILESTONE_REVIEW_DAY
PROBATION_MONTH_DAYS = 30
TARGET_SCORE = 80.0
# Article 296 rubric floor: a competency scoring below this is a performance gap.
# ARCHITECTURE.md §4-5 fixes the same boundary for the gap flag and the training
# cascade, so it is declared here once. The frontend mirrors it as
# ``config/domain.CRITICAL_GAP_FLOOR``. Scores are whole 0-100 values.
CRITICAL_GAP_FLOOR = 60.0


def days_elapsed(start_date: date, as_of: date) -> int:
    """Article 296 day count: the start date is Day 0."""
    return (as_of - start_date).days


def day_180_date(start_date: date) -> date:
    """The statutory cap date (still a valid probation day)."""
    return start_date + timedelta(days=PROBATION_TERM_DAYS)


# The manuscript places the regularization recommendation at the middle of the
# fifth month, so the decision reads the first five monthly summaries. Derived from
# the milestone constants so the two can never drift apart.
REGULARIZATION_REVIEW_MONTHS = REGULARIZATION_HORIZON_DAYS // PROBATION_MONTH_DAYS


def milestone_dates(start_date: date) -> dict[str, date]:
    """Return the Day 150 / 165 / 178 milestone dates for an employee."""
    return {
        "day_150": start_date + timedelta(days=MILESTONE_REVIEW_DAY),
        "day_165": start_date + timedelta(days=MILESTONE_NOTICE_DAY),
        "day_178": start_date + timedelta(days=MILESTONE_CRITICAL_DAY),
    }


def month_window(start_date: date, month_number: int) -> tuple[date, date]:
    """The non-overlapping 30-day window ``[start, end]`` for a probation month."""
    start = start_date + timedelta(days=(month_number - 1) * PROBATION_MONTH_DAYS)
    end = start_date + timedelta(days=month_number * PROBATION_MONTH_DAYS - 1)
    return start, end


def month_number_for(start_date: date, evaluation_date: date) -> int:
    """The 1-based probation month that ``evaluation_date`` falls into."""
    return max(1, (evaluation_date - start_date).days // PROBATION_MONTH_DAYS + 1)


__all__ = [
    "PROBATION_TERM_DAYS",
    "MILESTONE_REVIEW_DAY",
    "MILESTONE_NOTICE_DAY",
    "MILESTONE_CRITICAL_DAY",
    "MILESTONE_DAYS",
    "REGULARIZATION_HORIZON_DAYS",
    "PROBATION_MONTH_DAYS",
    "TARGET_SCORE",
    "CRITICAL_GAP_FLOOR",
    "days_elapsed",
    "day_180_date",
    "REGULARIZATION_REVIEW_MONTHS",
    "milestone_dates",
    "month_window",
    "month_number_for",
]
