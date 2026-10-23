"""Training catalog access and the canonical competency ordering."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Single source for the five statutory competencies: model attribute -> label.
COMPETENCY_LABELS: dict[str, str] = {
    "task_completion": "Task Completion",
    "attendance_and_punctuality": "Attendance & Punctuality",
    "communication_and_teamwork": "Communication & Teamwork",
    "initiative_and_adaptability": "Initiative & Adaptability",
    "quality_of_work": "Quality of Work",
}
COMPETENCIES: tuple[str, ...] = tuple(COMPETENCY_LABELS)

# MonthlySummary stores the five competencies under shortened column names. This is
# the single mapping between those columns and the canonical competency keys, used
# wherever a monthly aggregate is read back (ARCHITECTURE.md §2).
MONTHLY_SUMMARY_FIELD: dict[str, str] = {
    "task_completion": "avg_task_completion",
    "attendance_and_punctuality": "avg_attendance",
    "communication_and_teamwork": "avg_communication",
    "initiative_and_adaptability": "avg_initiative",
    "quality_of_work": "avg_quality",
}

CATALOG_PATH: Path = Path(__file__).resolve().parent / "training_catalog.json"


def get_catalog() -> list[dict[str, Any]]:
    """Load and return every catalog entry, preserving file order.

    Raises:
        FileNotFoundError: If the bundled catalog file is missing.
        ValueError: If the catalog file does not contain a JSON array.
    """
    if not CATALOG_PATH.exists():
        raise FileNotFoundError(f"Training catalog not found at {CATALOG_PATH}")
    with CATALOG_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError("Training catalog must be a JSON array of course objects")
    return data


def recommend_courses(competency: str) -> list[dict[str, Any]]:
    """Return all catalog courses for the given competency."""
    return [course for course in get_catalog() if course.get("competency") == competency]


__all__ = [
    "COMPETENCIES",
    "CATALOG_PATH",
    "MONTHLY_SUMMARY_FIELD",
    "get_catalog",
    "recommend_courses",
]
