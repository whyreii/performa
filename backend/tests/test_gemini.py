"""Gemini integration unit tests (no network).

Cover the parse/fallback behaviour and, specifically, that a failing or slow
*primary* model still lets the *fallback* model be tried — the bug that silently
produced empty rationales.
"""
from __future__ import annotations

import asyncio

import pytest

from backend import gemini


def test_parse_response_maps_rationales_by_catalog_id():
    text = '{"summary": "A. B.", "rationales": {"TC-101": "Because.", "ZZ-9": "x"}}'
    courses = [{"catalog_id": "TC-101"}, {"catalog_id": "TC-102"}]
    summary, rationales = gemini._parse_response(text, courses)
    assert summary == "A. B."
    # Only the requested catalog ids are kept; a missing one is empty.
    assert rationales == {"TC-101": "Because.", "TC-102": ""}


def test_parse_response_non_json_uses_raw_text_as_summary():
    summary, rationales = gemini._parse_response(
        "Plain sentence.", [{"catalog_id": "TC-101"}]
    )
    assert summary == "Plain sentence."
    assert rationales == {"TC-101": ""}


def test_parse_response_empty_text_uses_fallback_summary():
    summary, rationales = gemini._parse_response("", [{"catalog_id": "TC-101"}])
    assert summary == gemini.FALLBACK_SUMMARY
    assert rationales == {"TC-101": ""}


def test_is_transient_classifies_statuses():
    assert gemini._is_transient(asyncio.TimeoutError())
    assert gemini._is_transient(RuntimeError("503 UNAVAILABLE"))
    assert gemini._is_transient(RuntimeError("429 rate limited"))
    assert not gemini._is_transient(RuntimeError("404 NOT_FOUND"))
    assert not gemini._is_transient(RuntimeError("401 unauthorized"))
    assert not gemini._is_transient(RuntimeError("boom"))


@pytest.mark.asyncio
async def test_request_text_falls_back_on_permanent_primary_error(monkeypatch):
    calls = []

    async def fake(client, model, prompt, timeout):
        calls.append(model)
        if model == gemini.PRIMARY_MODEL:
            raise RuntimeError("404 NOT_FOUND")  # permanent -> no retry
        return "ok"

    monkeypatch.setattr(gemini, "_call_model", fake)
    assert await gemini._request_text(object(), "prompt") == "ok"
    assert calls == [gemini.PRIMARY_MODEL, gemini.FALLBACK_MODEL]


@pytest.mark.asyncio
async def test_request_text_retries_transient_then_falls_back(monkeypatch):
    monkeypatch.setattr(gemini, "RETRY_BACKOFF_SECONDS", 0.0)
    calls = []

    async def fake(client, model, prompt, timeout):
        calls.append(model)
        if model == gemini.PRIMARY_MODEL:
            raise RuntimeError("503 UNAVAILABLE")  # transient -> retried
        return "recovered"

    monkeypatch.setattr(gemini, "_call_model", fake)
    assert await gemini._request_text(object(), "prompt") == "recovered"
    # Primary tried twice (retry), then the fallback once.
    assert calls == [gemini.PRIMARY_MODEL, gemini.PRIMARY_MODEL, gemini.FALLBACK_MODEL]


@pytest.mark.asyncio
async def test_request_text_retries_a_transient_error_within_one_model(monkeypatch):
    monkeypatch.setattr(gemini, "RETRY_BACKOFF_SECONDS", 0.0)
    calls = []

    async def fake(client, model, prompt, timeout):
        calls.append(model)
        if len(calls) == 1:
            raise RuntimeError("504 DEADLINE_EXCEEDED")
        return "ok"

    monkeypatch.setattr(gemini, "_call_model", fake)
    assert await gemini._request_text(object(), "prompt") == "ok"
    assert calls == [gemini.PRIMARY_MODEL, gemini.PRIMARY_MODEL]


@pytest.mark.asyncio
async def test_request_text_raises_only_when_both_fail(monkeypatch):
    monkeypatch.setattr(gemini, "RETRY_BACKOFF_SECONDS", 0.0)

    async def fake(client, model, prompt, timeout):
        raise RuntimeError("503 UNAVAILABLE")

    monkeypatch.setattr(gemini, "_call_model", fake)
    with pytest.raises(RuntimeError):
        await gemini._request_text(object(), "prompt")


def test_build_prompt_requests_gender_neutral_language():
    """The prompt must forbid inferring gender and must not ask for numeric figures."""
    prompt = gemini._build_prompt(
        employee_name="Ana",
        month_number=2,
        status_classification="Needs Improvement",
        competency_scores={"task_completion": 2.5},
        recommended_courses=[
            {
                "catalog_id": "TC-101",
                "competency": "task_completion",
                "intervention_title": "X",
                "description": "y",
            }
        ],
    )
    assert "gender" in prompt.lower()
    assert "they/their" in prompt
    assert "Do not restate numeric scores" in prompt


def test_build_prompt_states_the_real_period_not_a_month():
    """The regularization path averages the whole probation, so a hardcoded
    'Month: 5' made the model describe six months of data as one month."""
    prompt = gemini._build_prompt(
        employee_name="Ana",
        month_number=6,
        status_classification="Needs Improvement",
        competency_scores={"task_completion": 2.8},
        recommended_courses=[],
        period_label="2026-04-22 to 2026-10-18 (12 weekly ratings)",
    )
    assert "Period: 2026-04-22 to 2026-10-18 (12 weekly ratings)" in prompt
    assert "Month: 6" not in prompt


def test_rule_based_summary_uses_the_period_when_given():
    summary, _ = gemini.build_rule_based_rationales(
        "Ana",
        6,
        {"task_completion": 2.8},
        [],
        period_label="2026-04-22 to 2026-10-18 (12 weekly ratings)",
    )
    assert "over 2026-04-22 to 2026-10-18" in summary
    assert "month 6" not in summary


def test_rule_based_summary_still_speaks_of_a_month_for_a_rollup():
    summary, _ = gemini.build_rule_based_rationales(
        "Ana", 6, {"task_completion": 2.8}, []
    )
    assert "in month 6" in summary


@pytest.mark.asyncio
async def test_generate_without_client_falls_back_to_a_rule_based_summary(monkeypatch):
    """No client (missing key or SDK) still produces a usable, labelled summary."""
    monkeypatch.setattr(gemini, "_get_client", lambda: None)
    courses = [{"catalog_id": "TC-101", "competency": "task_completion"}]
    scores = {
        "task_completion": 2.5,
        "quality_of_work": 3.0,
        "attendance_and_punctuality": 4.2,
        "communication_and_teamwork": 3.8,
        "initiative_and_adaptability": 3.6,
    }

    summary, rationales, source = await gemini.generate_performance_rationales(
        employee_name="Ana",
        month_number=2,
        status_classification="Needs Improvement",
        competency_scores=scores,
        recommended_courses=courses,
    )

    assert source == gemini.RULE_BASED_SOURCE
    assert summary != gemini.FALLBACK_SUMMARY
    assert "Ana" in summary
    assert "month 2" in summary
    assert "below the" in summary  # 3.42 average is under the 4.0 standard
    assert "Task Completion" in summary  # the weakest competency is named
    assert rationales["TC-101"]
    assert "Task Completion" in rationales["TC-101"]


def test_rule_based_summary_is_deterministic_and_states_the_scores():
    scores = {
        "task_completion": 4.5,
        "quality_of_work": 4.4,
        "attendance_and_punctuality": 4.6,
        "communication_and_teamwork": 4.1,
        "initiative_and_adaptability": 4.3,
    }
    courses = [{"catalog_id": "TC-101", "competency": "communication_and_teamwork"}]

    first = gemini.build_rule_based_rationales("Ana", 3, scores, courses)
    second = gemini.build_rule_based_rationales("Ana", 3, scores, courses)

    assert first == second, "the fallback must be deterministic"
    summary, rationales = first
    assert "meeting the" in summary
    assert "Communication & Teamwork" in summary  # weakest at 4.10
    assert "4.10" in rationales["TC-101"]


@pytest.mark.asyncio
async def test_a_model_answer_is_labelled_as_gemini(monkeypatch):
    monkeypatch.setattr(gemini, "_get_client", lambda: object())

    async def fake_request(client, prompt):
        return '{"summary": "A. B.", "rationales": {"TC-101": "Because."}}'

    monkeypatch.setattr(gemini, "_request_text", fake_request)

    summary, rationales, source = await gemini.generate_performance_rationales(
        employee_name="Ana",
        month_number=1,
        status_classification="Meets Expectations",
        competency_scores={"task_completion": 4.5},
        recommended_courses=[{"catalog_id": "TC-101"}],
    )

    assert source == gemini.GEMINI_SOURCE
    assert summary == "A. B."
    assert rationales == {"TC-101": "Because."}
