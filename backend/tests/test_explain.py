"""Tests for exact Shapley explanations and permutation importance.

These exercise ``backend/ml/explain.py`` directly (no DB or HTTP needed). They
require a trained model, which CI generates via ``python -m backend.ml.train``
and which exists locally at ``backend/ml/models/rf_model.joblib``.
"""
from __future__ import annotations

import numpy as np
import pytest

from backend.ml.catalog import COMPETENCIES
from backend.ml.explain import (
    explain_prediction,
    permutation_importances,
    risk_polarity,
    shapley_values,
)
from backend.ml.predictor import _load_model, predict_employee_risk

SCORES = {
    "task_completion": 42,
    "attendance_and_punctuality": 96,
    "communication_and_teamwork": 80,
    "initiative_and_adaptability": 78,
    "quality_of_work": 44,
}


def test_shapley_efficiency_axiom():
    """The Shapley values must sum to f(x) - E[f] (the efficiency axiom)."""
    result = shapley_values(SCORES)
    model = _load_model()
    classes = [str(label) for label in model.classes_]
    target_index = classes.index(result["target_class"])

    x = np.asarray([[SCORES[name] for name in COMPETENCIES]], dtype=float)
    f_x = float(model.predict_proba(x)[0][target_index])

    total = sum(result["shap_values"].values())
    assert abs(total - (f_x - result["base_value"])) < 1e-3


def test_shapley_is_deterministic():
    assert shapley_values(SCORES) == shapley_values(SCORES)


def test_shapley_values_cover_all_competencies():
    result = shapley_values(SCORES)
    assert set(result["shap_values"]) == set(COMPETENCIES)
    assert result["target_class"] in [str(label) for label in _load_model().classes_]


def test_permutation_importances_shape():
    importances = permutation_importances()
    assert set(importances) == set(COMPETENCIES)
    assert all(value >= 0.0 for value in importances.values())
    assert abs(sum(importances.values()) - 1.0) < 1e-3


def test_explain_prediction_matches_predicted_tier():
    explanation = explain_prediction(SCORES)
    predicted_tier = predict_employee_risk(SCORES)["predicted_tier"]
    assert explanation["shap_target_class"] == predicted_tier
    assert set(explanation["shap_values"]) == set(COMPETENCIES)
    assert set(explanation["permutation_importances"]) == set(COMPETENCIES)
    assert isinstance(explanation["shap_base_value"], float)
    assert "Exact Shapley" in explanation["explanation_method"]


def test_risk_polarity_maps_gap_tiers_to_risk():
    assert risk_polarity("Critical Gap") == "risk"
    assert risk_polarity("Needs Improvement") == "risk"
    assert risk_polarity("Meets Expectations") == "safe"


def test_explain_prediction_reports_consistent_polarity():
    explanation = explain_prediction(SCORES)
    assert explanation["shap_risk_polarity"] == risk_polarity(explanation["shap_target_class"])


def test_high_scores_are_safe_polarity():
    strong = {name: 100.0 for name in COMPETENCIES}
    explanation = explain_prediction(strong)
    assert explanation["shap_target_class"] == "Meets Expectations"
    assert explanation["shap_risk_polarity"] == "safe"


def test_missing_competency_rejected():
    incomplete = dict(SCORES)
    incomplete.pop("quality_of_work")
    with pytest.raises(ValueError):
        shapley_values(incomplete)


def test_out_of_range_score_rejected():
    invalid = dict(SCORES)
    invalid["quality_of_work"] = 101.0
    with pytest.raises(ValueError):
        shapley_values(invalid)


def _reference_shapley(scores: dict, target_class: str) -> dict[str, float]:
    """Independent exact Shapley via averaging over all n! permutations.

    A different algorithm from the coalition-weight formula in ``explain.py``; used
    to cross-check the implementation.
    """
    import itertools

    from backend.ml.explain import N_FEATURES, _background, _load_model, _validate_scores

    values = _validate_scores(scores)
    x = np.asarray(values, dtype=float)
    model = _load_model()
    classes = [str(label) for label in model.classes_]
    target_index = classes.index(target_class)
    background = _background()

    def v(coalition: tuple[int, ...]) -> float:
        masked = background.copy()
        for index in coalition:
            masked[:, index] = x[index]
        return float(np.mean(model.predict_proba(masked)[:, target_index]))

    phi = np.zeros(N_FEATURES)
    permutations = list(itertools.permutations(range(N_FEATURES)))
    for permutation in permutations:
        prefix: tuple[int, ...] = ()
        previous = v(prefix)
        for index in permutation:
            prefix = prefix + (index,)
            current = v(prefix)
            phi[index] += current - previous
            previous = current
    phi /= len(permutations)
    return {name: round(float(value), 4) for name, value in zip(COMPETENCIES, phi)}


def test_shapley_matches_permutation_reference():
    """The coalition-weight implementation equals a permutation-averaged reference."""
    result = shapley_values(SCORES)
    reference = _reference_shapley(SCORES, result["target_class"])
    for name in COMPETENCIES:
        assert abs(reference[name] - result["shap_values"][name]) < 1e-4


@pytest.mark.parametrize(
    "scores",
    [
        SCORES,
        {name: 60.0 for name in COMPETENCIES},
        {name: 100.0 for name in COMPETENCIES},
        {name: 20.0 for name in COMPETENCIES},
    ],
)
def test_shapley_efficiency_holds_for_every_class(scores):
    """Sum of Shapley values = f(x) - E[f] for the predicted and every other class."""
    model = _load_model()
    classes = [str(label) for label in model.classes_]
    x = np.asarray([[scores[name] for name in COMPETENCIES]], dtype=float)
    for target_class in classes:
        result = shapley_values(scores, target_class=target_class)
        target_index = classes.index(target_class)
        f_x = float(model.predict_proba(x)[0][target_index])
        total = sum(result["shap_values"].values())
        assert abs(total - (f_x - result["base_value"])) < 1e-3
