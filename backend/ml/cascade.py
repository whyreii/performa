"""The deterministic Article 296 competency cascade.

This is the **authoritative** classifier (`ARCHITECTURE.md` §2, §4-3): a fixed
priority cascade over the five competency averages with no learned component, so
the same scores always produce the same tier. That determinism is the legal
property Article 296 regularization relies on.

The Random Forest is a *surrogate* trained on this rule's labels. It exists so
that exact Shapley and permutation explanations can be computed over it — it
never decides the stored classification. `backend/ml/train.py` labels its
training rows with this same function, so the labels and the runtime verdict
cannot drift apart.
"""
from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from ..domain import CRITICAL_GAP_FLOOR
from .catalog import COMPETENCIES

CRITICAL_GAP = "Critical Gap"
NEEDS_IMPROVEMENT = "Needs Improvement"
MEETS_EXPECTATIONS = "Meets Expectations"

# The cascade's own steps, in priority order, on the 0-100 scale. The score floor is
# the shared gap boundary (``backend.domain.CRITICAL_GAP_FLOOR``), not a second
# literal.
_CRITICAL_MEAN = 50.0
_CRITICAL_QUALITY_OR_TASK = 40.0
_NEEDS_IMPROVEMENT_MEAN = 70.0
_NEEDS_IMPROVEMENT_SPREAD = 20.0


def classify_competency_scores(scores: Mapping[str, float]) -> str:
    """Return the Article 296 tier for one employee's competency averages.

    Highest severity wins:

    * ``Critical Gap`` — the mean is below 50, or quality of work or task
      completion is below 40.
    * ``Needs Improvement`` — the mean is below 70, any competency is below the
      gap floor (60), or the five scores spread wider than 20.
    * ``Meets Expectations`` — otherwise.

    Args:
        scores: All five competency keys (``COMPETENCIES``) mapped to averages.

    Raises:
        KeyError: If a competency is missing.
    """
    values = [float(scores[name]) for name in COMPETENCIES]
    mean = float(np.mean(values))
    spread = float(np.std(values))

    if mean < _CRITICAL_MEAN or min(
        float(scores["quality_of_work"]), float(scores["task_completion"])
    ) < _CRITICAL_QUALITY_OR_TASK:
        return CRITICAL_GAP
    if (
        mean < _NEEDS_IMPROVEMENT_MEAN
        or min(values) < CRITICAL_GAP_FLOOR
        or spread > _NEEDS_IMPROVEMENT_SPREAD
    ):
        return NEEDS_IMPROVEMENT
    return MEETS_EXPECTATIONS


__all__ = [
    "CRITICAL_GAP",
    "MEETS_EXPECTATIONS",
    "NEEDS_IMPROVEMENT",
    "classify_competency_scores",
]
