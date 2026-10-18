"""Guardrail: the statutory Article 296 numbers are declared once.

Milestone days (150 / 165 / 178), the 180-day term, and the 3.0 gap floor must
not reappear as literals in business code — they are referenced from
``backend/domain.py`` so the value lives in one place (AGENTS.md §1.2,
ARCHITECTURE.md §6a).
"""
from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
ALLOWED = {BACKEND / "domain.py"}
GUARDED_INTS = {150, 165, 178, 180}
# The gap floor is a float, so it needs its own set: it was a bare 3.0 in four
# places (the gap flag, the custom-KPI mapping, the cascade and the Gemini band)
# before it moved to domain.CRITICAL_GAP_FLOOR.
GUARDED_FLOATS = {3.0}
SKIP_PARTS = {"tests", "migrations", "__pycache__"}


def _business_files():
    for path in BACKEND.rglob("*.py"):
        if path in ALLOWED:
            continue
        if any(part in SKIP_PARTS for part in path.relative_to(BACKEND).parts):
            continue
        yield path


def test_statutory_numbers_are_declared_once():
    offenders: list[str] = []
    for path in _business_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or isinstance(node.value, bool):
                continue
            value = node.value
            if isinstance(value, int) and value in GUARDED_INTS:
                offenders.append(f"{path.relative_to(BACKEND)}:{node.lineno} literal {value}")
            elif isinstance(value, float) and value in GUARDED_FLOATS:
                offenders.append(f"{path.relative_to(BACKEND)}:{node.lineno} literal {value}")
    assert not offenders, (
        "Statutory Article 296 numbers must come from backend/domain.py:\n"
        + "\n".join(sorted(offenders))
    )
