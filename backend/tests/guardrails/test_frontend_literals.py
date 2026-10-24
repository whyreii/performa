"""Guardrail: no hardcoded statutory values left in the frontend (invariant §1.10).

Numbers and status shown in the UI must come from ``config/domain.js`` or the
API, never from literals in a page. These specific values were removed and must
not return.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SRC = REPO_ROOT / "frontend" / "src"
FORBIDDEN = (
    "System Active",
    "target 4.0",
    "Minimum 4.0 average",
    "4.0 / 5.0",
    "weight: '20%'",
    "target: '4.0'",
)


def _source_files():
    for path in SRC.rglob("*"):
        if path.suffix in {".js", ".jsx"} and not path.name.endswith(".test.jsx"):
            yield path


def test_no_hardcoded_statutory_literals():
    hits: list[str] = []
    for path in _source_files():
        text = path.read_text(encoding="utf-8")
        for token in FORBIDDEN:
            if token in text:
                hits.append(f"{path.relative_to(REPO_ROOT)}: {token!r}")
    assert not hits, (
        "Hardcoded statutory literals must come from config/domain.js or the API:\n"
        + "\n".join(hits)
    )


# Bar widths used to be `(score / 5) * 100`. On the 0-100 scale that is 20x too
# wide, so the fill escapes its track and draws over the neighbouring column.
_FIVE_POINT_BAR = re.compile(r"/\s*5\)\s*\*\s*100")


def test_no_1_to_5_scale_bar_arithmetic():
    hits: list[str] = []
    for path in _source_files():
        for match in _FIVE_POINT_BAR.finditer(path.read_text(encoding="utf-8")):
            hits.append(f"{path.relative_to(REPO_ROOT)}: {match.group(0)!r}")
    assert not hits, (
        "Scores are 0-100 (ARCHITECTURE.md §2), so a bar width is the score "
        "itself. Dividing by 5 overflows the track:\n" + "\n".join(hits)
    )
