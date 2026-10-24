"""Guardrail: the trained model can be produced from a clean checkout.

``backend/ml/models/rf_model.joblib`` is gitignored (``.gitignore:10``), so a fresh
clone — and therefore any production build — does **not** contain it. The build is
responsible for generating it. When that step was missing, every endpoint that
classifies or explains (risk-explanation, monthly-rollup, regularization) answered
``503 {"detail": "AI risk model is unavailable..."}`` in production while the whole
suite still passed locally, because the developer's working copy had the artifact.

These tests assert the two halves of that contract:

* training from the source alone yields a model that loads, predicts and explains, and
* the container build actually runs that training step.
"""
from __future__ import annotations

from pathlib import Path

import joblib

from backend.ml import train as train_module
from backend.ml.catalog import COMPETENCIES
from backend.ml.train import (
    CRITICAL_GAP,
    MEETS_EXPECTATIONS,
    NEEDS_IMPROVEMENT,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = REPO_ROOT / "Dockerfile"
TRAIN_COMMAND = "python -m backend.ml.train"


def test_training_produces_a_loadable_model(tmp_path, monkeypatch):
    """From the source alone, training writes a model that can classify and explain.

    The artifact paths are redirected to ``tmp_path`` so the test never disturbs
    the developer's working copy.
    """
    model_path = tmp_path / "rf_model.joblib"
    metrics_path = tmp_path / "metrics.json"
    monkeypatch.setattr(train_module, "MODEL_PATH", model_path)
    monkeypatch.setattr(train_module, "METRICS_PATH", metrics_path)

    model, metrics = train_module.train_model()

    assert model_path.exists(), (
        "training did not write the model artifact; a production build would have "
        "no model and every classification request would 503"
    )
    assert metrics_path.exists(), "training did not write the metrics artifact"

    loaded = joblib.load(model_path)
    assert set(loaded.classes_) == {
        CRITICAL_GAP,
        NEEDS_IMPROVEMENT,
        MEETS_EXPECTATIONS,
    }, "the persisted model does not carry the three statutory tiers"

    # Every competency below the gap floor must classify as a gap row, and the
    # feature count must match the canonical competency order.    assert loaded.n_features_in_ == len(COMPETENCIES)
    assert str(loaded.predict([[50.0] * len(COMPETENCIES)])[0]) == NEEDS_IMPROVEMENT
    assert str(loaded.predict([[30.0] * len(COMPETENCIES)])[0]) == CRITICAL_GAP
    assert str(loaded.predict([[90.0] * len(COMPETENCIES)])[0]) == MEETS_EXPECTATIONS

    assert metrics["split"]["train"] > 0, "training reported an empty split"


def test_container_build_runs_the_training_step():
    """The image must generate the gitignored model, or Cloud Run ships broken."""
    assert DOCKERFILE.exists(), "Dockerfile is missing; the container build is undefined"

    # Match an actual RUN instruction, not a mention of the command in a comment.
    run_lines = [
        line.strip()
        for line in DOCKERFILE.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("RUN ") and TRAIN_COMMAND in line
    ]
    assert run_lines, (
        "The Dockerfile must run `" + TRAIN_COMMAND + "` as a RUN step: the model is "
        "gitignored, so without it the image has no model and the AI pipeline 503s."
    )
