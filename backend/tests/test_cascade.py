"""The deterministic Article 296 cascade is the authoritative classifier.

`ARCHITECTURE.md` §2 and §4-3: the cascade decides the employee's tier and the
Random Forest is a *surrogate* that explains it. These tests pin the rule itself
and the wiring that makes the stored verdict come from the rule.
"""
from __future__ import annotations

import numpy as np

from backend.domain import CRITICAL_GAP_FLOOR
from backend.ml.cascade import (
    CRITICAL_GAP,
    MEETS_EXPECTATIONS,
    NEEDS_IMPROVEMENT,
    classify_competency_scores,
)
from backend.ml.catalog import COMPETENCIES
from backend.ml.predictor import predict_employee_risk


def _scores(**overrides: float) -> dict[str, float]:
    """A passing row (all 90) with individual competencies overridden."""
    base = {name: 90.0 for name in COMPETENCIES}
    base.update(overrides)
    return base


def test_meets_expectations_when_every_competency_is_at_the_standard():
    assert classify_competency_scores(_scores()) == MEETS_EXPECTATIONS


def test_critical_gap_when_the_mean_is_below_50():
    assert classify_competency_scores({name: 48.0 for name in COMPETENCIES}) == CRITICAL_GAP


def test_critical_gap_when_quality_or_task_is_below_40():
    assert classify_competency_scores(_scores(quality_of_work=38.0)) == CRITICAL_GAP
    assert classify_competency_scores(_scores(task_completion=38.0)) == CRITICAL_GAP


def test_needs_improvement_when_the_mean_is_below_70():
    assert classify_competency_scores({name: 68.0 for name in COMPETENCIES}) == NEEDS_IMPROVEMENT


def test_needs_improvement_when_a_competency_falls_below_the_gap_floor():
    """The floor is the shared CRITICAL_GAP_FLOOR, not a second literal."""
    assert (
        classify_competency_scores(
            _scores(initiative_and_adaptability=CRITICAL_GAP_FLOOR - 2.0)
        )
        == NEEDS_IMPROVEMENT
    )
    # Exactly at the floor is not below it.
    assert (
        classify_competency_scores(
            _scores(initiative_and_adaptability=CRITICAL_GAP_FLOOR)
        )
        == MEETS_EXPECTATIONS
    )


def test_the_rule_is_deterministic():
    scores = _scores(task_completion=62.0)
    assert len({classify_competency_scores(scores) for _ in range(50)}) == 1


def test_the_spread_condition_is_unreachable_under_the_rubric():
    """Documents a real property of the cascade, so nobody "fixes" it blindly.

    The spread branch is only consulted when the minimum is already at or above
    the gap floor, so every value lies in ``[60, 100]``. With five values the
    population standard deviation cannot exceed ``(100 - 60) / 2 = 20`` — and
    with five discrete samples it tops out just below it. So ``spread > 1.0``
    never fires. The condition is kept because the manuscript states it.
    """
    rng = np.random.default_rng(1)
    widest = max(
        float(np.std(rng.uniform(CRITICAL_GAP_FLOOR, 100.0, len(COMPETENCIES))))
        for _ in range(20_000)
    )
    assert widest <= 20.0, (
        "a row in [gap floor, 100] now exceeds a 20-point spread, so the cascade's "
        "spread branch is reachable after all — revisit this assumption"
    )


def test_predictor_takes_the_tier_from_the_rule_not_the_model():
    """The stored verdict must not hinge on a learned guess.

    These rows sit near a cascade boundary, which is where a surrogate is most
    likely to disagree with the rule it was trained to reproduce.
    """
    rows = [
        {name: 88.0 for name in COMPETENCIES},
        # mean 80, min exactly at the floor, wide but sub-20 spread
        dict(zip(COMPETENCIES, [60.0, 100.0, 100.0, 70.0, 70.0], strict=True)),
        dict(zip(COMPETENCIES, [72.0, 72.0, 72.0, 72.0, 72.0], strict=True)),
        dict(zip(COMPETENCIES, [60.0, 60.0, 60.0, 60.0, 60.0], strict=True)),
        dict(zip(COMPETENCIES, [52.0, 96.0, 96.0, 96.0, 96.0], strict=True)),
    ]
    for scores in rows:
        expected = classify_competency_scores(scores)
        assert predict_employee_risk(scores)["predicted_tier"] == expected, (
            f"predict_employee_risk disagreed with the cascade for {scores}"
        )
