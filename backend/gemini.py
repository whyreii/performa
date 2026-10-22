"""Google Gemini integration for performance summaries and intervention rationales.

Generates exactly two AI artifacts, per ARCHITECTURE.md:

* a two-sentence monthly performance summary, and
* a one-sentence rationale per recommended catalog intervention.

The integration is deliberately resilient: a missing API key, a timeout, or
any API/SDK error degrades to an empty-rationale fallback so the pipeline still
persists catalog interventions.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Optional

from .config import get_settings
from .domain import CRITICAL_GAP_FLOOR, TARGET_SCORE
from .ml.catalog import COMPETENCY_LABELS

try:  # The SDK is optional at import time so the API can still boot without it.
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover - exercised only when the SDK is absent
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
PRIMARY_MODEL = "gemini-3.6-flash"
FALLBACK_MODEL = "gemini-3.1-flash-lite"
TEMPERATURE = 0.0
# Timeouts and retries. Each model call gets its own budget; a bounded total caps
# the worst case (previously 2 x 25s), and transient errors (429/5xx/timeout) are
# retried once — the API's own message says demand spikes "are usually temporary".
PER_ATTEMPT_TIMEOUT_SECONDS = 12.0
TOTAL_TIMEOUT_SECONDS = 30.0
MAX_ATTEMPTS_PER_MODEL = 2
RETRY_BACKOFF_SECONDS = 0.5

FALLBACK_SUMMARY = "Performance summary unavailable."

_client: Any = None
_client_key: Optional[str] = None


def is_configured() -> bool:
    """Whether a Gemini API key is available to this process.

    Exposes only a boolean — never the key. Used by the health probe so a missing
    key is visible from outside instead of silently falling back.
    """
    return bool(os.getenv("GEMINI_API_KEY") or get_settings().gemini_api_key)


def _get_client() -> Any:
    """Lazily construct the Gemini client, or ``None`` if unavailable.

    The API key is read at call time (not import time) so runtime configuration
    changes are honoured.
    """
    global _client, _client_key
    if genai is None:
        logger.warning("google-genai SDK is not installed; returning fallback rationales.")
        return None
    api_key = os.getenv("GEMINI_API_KEY") or get_settings().gemini_api_key
    if not api_key:
        logger.warning("GEMINI_API_KEY is not configured; returning fallback rationales.")
        return None
    if _client is None or _client_key != api_key:
        _client = genai.Client(api_key=api_key)
        _client_key = api_key
    return _client


def _course_id(course: dict[str, Any]) -> str:
    """Resolve the catalog identifier across supported catalog schemas."""
    return str(course.get("catalog_id") or course.get("course_id") or "")


def _course_title(course: dict[str, Any]) -> str:
    return str(course.get("intervention_title") or course.get("title") or "")


def _custom_kpi_band(score: float) -> str:
    value = float(score)
    if value < CRITICAL_GAP_FLOOR:
        return "below 3.0 gap threshold — requires the mapped training intervention"
    if value < TARGET_SCORE:
        return "3.0–3.99 developing"
    return "4.0+ meets expectations"


def _build_prompt(
    employee_name: str,
    month_number: int,
    status_classification: str,
    competency_scores: dict[str, float],
    recommended_courses: list[dict[str, Any]],
    custom_kpi_scores: Optional[dict[str, float]] = None,
    custom_course_names: Optional[dict[str, str]] = None,
) -> str:
    scores_text = "\n".join(
        f"- {name}: {float(value):.2f}/5.0" for name, value in competency_scores.items()
    )
    course_kpi_map = custom_course_names or {}
    course_lines = []
    for course in recommended_courses:
        cid = _course_id(course)
        raised_by = course_kpi_map.get(cid)
        trigger = (
            f'raised_by_custom_kpi="{raised_by}"'
            if raised_by
            else f"competency={course.get('competency')}"
        )
        course_lines.append(
            f"- catalog_id={cid}; {trigger}; "
            f"title={_course_title(course)}; description={course.get('description', '')}"
        )
    courses_text = "\n".join(course_lines) if course_lines else "- (none)"

    custom_lines = "\n".join(
        f'- "{name}": {float(value):.2f}/5.0 ({_custom_kpi_band(value)})'
        for name, value in (custom_kpi_scores or {}).items()
    )
    custom_text = (
        "Employer-defined custom KPIs (non-statutory):\n"
        f"{custom_lines}\n\n"
        if custom_lines
        else ""
    )

    return (
        "You are an HR performance assistant for a Philippine SME operating under "
        "Article 296 probation rules.\n"
        f"Employee: {employee_name}\n"
        f"Month: {month_number}\n"
        f"Overall classification: {status_classification}\n"
        "Competency averages (1.0-5.0):\n"
        f"{scores_text}\n\n"
        f"{custom_text}"
        "Recommended catalog interventions:\n"
        f"{courses_text}\n\n"
        "Write in plain, professional English. Refer to the employee by name or with "
        "gender-neutral language (they/their); never infer or state the employee's gender. "
        "Do not restate numeric scores or invent figures — the structured evidence is shown "
        "next to your text.\n\n"
        "When employer-defined custom KPIs are listed, refer to each by its exact quoted "
        "name in the summary (never invent a custom KPI that is not listed) and reflect "
        "its rating band: below 3.0 is a performance gap requiring development, 3.0–3.99 "
        "is developing, and 4.0+ meets expectations. When a recommended course has "
        'raised_by_custom_kpi="<name>", base that course\'s rationale on the exact quoted '
        "custom KPI name and explain how the course addresses that specific KPI gap.\n\n"
        "Respond with ONLY compact JSON in exactly this shape:\n"
        '{"summary": "<exactly two sentences>", '
        '"rationales": {"<catalog_id>": "<exactly one sentence>"}}\n'
        "The summary must be exactly two sentences describing the employee's monthly results. "
        "Provide exactly one rationale sentence for every catalog_id listed above, explaining "
        "why that course helps the employee's specific gap."
    )


def _config() -> Any:
    return types.GenerateContentConfig(
        temperature=TEMPERATURE,
        response_mime_type="application/json",
    )


async def _call_model(client: Any, model: str, prompt: str, timeout: float) -> str:
    """Call one model under the given timeout and return the trimmed text."""
    response = await asyncio.wait_for(
        client.aio.models.generate_content(model=model, contents=prompt, config=_config()),
        timeout=timeout,
    )
    return (response.text or "").strip()


_TRANSIENT_STATUS = (408, 429, 500, 502, 503, 504)


def _is_transient(exc: BaseException) -> bool:
    """A timeout or a 429/5xx status is worth one retry; 4xx (e.g. 404) is not."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True
    code = getattr(exc, "code", None)
    if not isinstance(code, int):
        match = re.search(r"\b(\d{3})\b", str(exc))
        code = int(match.group(1)) if match else None
    return code in _TRANSIENT_STATUS


async def _request_text(client: Any, prompt: str) -> str:
    """Try the primary model, then the fallback, retrying transient errors once.

    Bounded by a single total budget so a bad-API moment cannot hang the caller
    (worst case: TOTAL_TIMEOUT_SECONDS, not 2 x per-attempt). Raises only when
    every model has failed, so the caller degrades to empty rationales.
    """
    deadline = time.monotonic() + TOTAL_TIMEOUT_SECONDS
    for model in (PRIMARY_MODEL, FALLBACK_MODEL):
        for attempt in range(1, MAX_ATTEMPTS_PER_MODEL + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 1.0:
                logger.warning("Gemini time budget exhausted; giving up.")
                raise RuntimeError("Gemini time budget exhausted")

            try:
                return await _call_model(
                    client, model, prompt, min(PER_ATTEMPT_TIMEOUT_SECONDS, remaining)
                )
            except Exception as exc:
                timed_out = isinstance(exc, (asyncio.TimeoutError, TimeoutError))
                last_attempt = attempt >= MAX_ATTEMPTS_PER_MODEL
                retrying = not last_attempt and _is_transient(exc)
                logger.warning(
                    "Model %s %s (attempt %d/%d); %s.",
                    model,
                    "timed out" if timed_out else "failed",
                    attempt,
                    MAX_ATTEMPTS_PER_MODEL,
                    "retrying" if retrying else "moving on",
                    exc_info=not timed_out,
                )
                if not retrying:
                    break
                backoff = min(RETRY_BACKOFF_SECONDS, max(0.0, deadline - time.monotonic()))
                await asyncio.sleep(backoff)
    raise RuntimeError("Both Gemini models failed")


def _parse_response(
    text: str,
    recommended_courses: list[dict[str, Any]],
) -> tuple[str, dict[str, str]]:
    """Parse the model's JSON into a summary and per-catalog rationales."""
    course_ids = [_course_id(course) for course in recommended_courses]

    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        logger.warning("Gemini returned non-JSON output; using it as a fallback summary.")
        summary = text.strip() or FALLBACK_SUMMARY
        return summary, {course_id: "" for course_id in course_ids}

    if not isinstance(payload, dict):
        return FALLBACK_SUMMARY, {course_id: "" for course_id in course_ids}

    summary = str(payload.get("summary") or "").strip() or FALLBACK_SUMMARY

    raw_rationales = payload.get("rationales")
    if not isinstance(raw_rationales, dict):
        raw_rationales = {}

    rationales = {
        course_id: str(raw_rationales.get(course_id) or "").strip()
        for course_id in course_ids
    }
    return summary, rationales


RULE_BASED_SOURCE = "rule_based"
GEMINI_SOURCE = "gemini"


def _competency_label(name: str) -> str:
    return COMPETENCY_LABELS.get(name, name.replace("_", " "))


def build_rule_based_rationales(
    employee_name: str,
    month_number: int,
    competency_scores: dict[str, float],
    recommended_courses: list[dict[str, Any]],
    target: float = TARGET_SCORE,
) -> tuple[str, dict[str, str]]:
    """A deterministic summary and rationales, built from the scores alone.

    This is the fail-safe for when Gemini is unavailable — a missing key or SDK, a
    timeout, or repeated model failures. It states the same averages the model
    would have been given, so a rollup stays useful instead of reading
    ``"Performance summary unavailable."``.

    It is **not** AI output. The caller records ``RULE_BASED_SOURCE`` alongside it
    so the UI can say so (ARCHITECTURE.md §4-6).
    """
    course_ids = [_course_id(course) for course in recommended_courses]
    if not competency_scores:
        return FALLBACK_SUMMARY, {course_id: "" for course_id in course_ids}

    ranked = sorted(competency_scores.items(), key=lambda item: item[1])
    weakest_name, weakest = ranked[0]
    overall = sum(competency_scores.values()) / len(competency_scores)
    comparison = "meeting" if overall >= target else "below"
    summary = (
        f"{employee_name} averaged {overall:.2f} across the five competencies in "
        f"month {month_number}, {comparison} the {target:.1f} standard. "
        f"The weakest competency was {_competency_label(weakest_name)} at {weakest:.2f}."
    )

    rationales: dict[str, str] = {}
    for course in recommended_courses:
        course_id = _course_id(course)
        if not course_id:
            continue
        competency = str(course.get("competency") or "")
        title = _course_title(course) or "This course"
        score = competency_scores.get(competency)
        if score is None:
            rationales[course_id] = (
                f"{title} was raised because a competency was flagged below the "
                f"{target:.1f} standard this month."
            )
        else:
            rationales[course_id] = (
                f"{title} targets {_competency_label(competency)}, which averaged "
                f"{score:.2f} against the {target:.1f} standard."
            )
    return summary, rationales


async def generate_performance_rationales(
    employee_name: str,
    month_number: int,
    status_classification: str,
    competency_scores: dict[str, float],
    recommended_courses: list[dict[str, Any]],
    custom_kpi_scores: Optional[dict[str, float]] = None,
    custom_course_names: Optional[dict[str, str]] = None,
) -> tuple[str, dict[str, str], str]:
    """Generate a monthly summary and one rationale per recommended course.

    ``custom_kpi_scores`` (name -> monthly average) and ``custom_course_names``
    (catalog_id -> custom KPI name that raised the course) are optional
    employer-defined context. They only inform the wording of the summary and
    rationales; they never change which courses are recommended.

    Returns:
        ``(summary, rationales, source)``. ``source`` is ``GEMINI_SOURCE`` when the
        model answered, and ``RULE_BASED_SOURCE`` when it did not — a missing key or
        SDK, a timeout, a repeated failure, or a response without a usable summary.
        The rule-based fallback states the same averages deterministically, so the
        caller can always persist catalog interventions and the UI can label the
        text honestly (ARCHITECTURE.md §4-6).
    """

    def _rule_based() -> tuple[str, dict[str, str], str]:
        summary, rationales = build_rule_based_rationales(
            employee_name, month_number, competency_scores, recommended_courses
        )
        return summary, rationales, RULE_BASED_SOURCE

    client = _get_client()
    if client is None:
        return _rule_based()

    prompt = _build_prompt(
        employee_name,
        month_number,
        status_classification,
        competency_scores,
        recommended_courses,
        custom_kpi_scores,
        custom_course_names,
    )

    try:
        text = await _request_text(client, prompt)
    except Exception:
        logger.warning(
            "Gemini request failed; using the rule-based fallback.", exc_info=True
        )
        return _rule_based()

    if not text:
        logger.warning("Gemini returned an empty response; using the rule-based fallback.")
        return _rule_based()

    summary, rationales = _parse_response(text, recommended_courses)
    if summary == FALLBACK_SUMMARY:
        # The model answered but carried no usable summary, so state the scores.
        return _rule_based()
    return summary, rationales, GEMINI_SOURCE


__all__ = [
    "GEMINI_API_KEY",
    "PRIMARY_MODEL",
    "FALLBACK_MODEL",
    "TEMPERATURE",
    "PER_ATTEMPT_TIMEOUT_SECONDS",
    "TOTAL_TIMEOUT_SECONDS",
    "FALLBACK_SUMMARY",
    "GEMINI_SOURCE",
    "RULE_BASED_SOURCE",
    "build_rule_based_rationales",
    "generate_performance_rationales",
    "is_configured",
]
