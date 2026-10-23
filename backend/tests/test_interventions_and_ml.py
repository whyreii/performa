"""Intervention plans, monthly rollups, Random Forest ML, and notifications tests."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from backend.database import async_session_maker
from backend.domain import REGULARIZATION_REVIEW_MONTHS
from backend.ml.catalog import COMPETENCIES
from backend.models import ProbationaryEmployee, ProbationStatus
from backend.tests.helpers import (
    EMP1_EMAIL,
    EMPLOYER_EMAIL,
    SUPERVISOR_EMAIL,
    find_employee_id,
    login_user,
)


@pytest.mark.asyncio
async def test_my_interventions_is_self_scoped(client):
    """The /mine endpoint returns only approved interventions for the authenticated employee."""
    employee = await login_user(client, EMP1_EMAIL)
    response = await client.get("/api/interventions/mine", headers=employee)
    assert response.status_code == 200, response.text
    plans = response.json()
    assert isinstance(plans, list)

    employer = await login_user(client, EMPLOYER_EMAIL)
    no_profile = await client.get("/api/interventions/mine", headers=employer)
    assert no_profile.status_code == 404


@pytest.mark.asyncio
async def test_pending_requires_employer_role(client):
    """The /pending interventions endpoint is restricted to Employer and Supervisor roles."""
    employee = await login_user(client, EMP1_EMAIL)
    response = await client.get("/api/interventions/pending", headers=employee)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_supervisor_can_list_pending_interventions(client):
    """Supervisors can view pending interventions to monitor assigned employee development."""
    supervisor = await login_user(client, SUPERVISOR_EMAIL)
    response = await client.get("/api/interventions/pending", headers=supervisor)
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_rollup_month_filter_and_idempotency(client):
    """Monthly rollup uses a non-overlapping month window and is idempotent."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")

    low = {
        "task_completion": 2.0,
        "attendance_and_punctuality": 2.0,
        "communication_and_teamwork": 3.0,
        "initiative_and_adaptability": 3.0,
        "quality_of_work": 2.0,
    }
    created = await client.post(
        f"/api/evaluations/{carlos_id}/weekly", headers=employer, json=low
    )
    assert created.status_code == 201, created.text

    # Carlos is seeded at day 30, so the boundary evaluation belongs to month 2 only.
    month_1 = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=1", headers=employer
    )
    assert month_1.status_code == 404, "day-30 boundary must not be counted in month 1"

    first = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=2", headers=employer
    )
    assert first.status_code == 201, first.text

    pending_first = (await client.get("/api/interventions/pending", headers=employer)).json()
    assert len(pending_first) == 6  # 3 flagged competencies x 2 courses
    assert all(p["employee_name"] == "Carlos Early" for p in pending_first)

    # Re-running must update in place, not duplicate.
    second = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=2", headers=employer
    )
    assert second.status_code == 201, second.text
    pending_second = (await client.get("/api/interventions/pending", headers=employer)).json()
    assert len(pending_second) == 6, "rollup is not idempotent"

    # A month with no evaluations in its window is rejected.
    missing = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=4", headers=employer
    )
    assert missing.status_code == 404, missing.text


@pytest.mark.asyncio
async def test_rollup_regeneration_preserves_evidentiary_state(client):
    """Regenerating a dispatched/acknowledged month is blocked to preserve records."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 3.0 for competency in COMPETENCIES},
    )
    rollup = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=2", headers=employer
    )
    assert rollup.status_code == 201, rollup.text
    summary_id = rollup.json()["id"]

    dispatch = await client.post(
        f"/api/interventions/summaries/{summary_id}/dispatch", headers=employer
    )
    assert dispatch.status_code == 200, dispatch.text
    employee = await login_user(client, EMP1_EMAIL)
    ack = await client.post(
        f"/api/interventions/summaries/{summary_id}/acknowledge", headers=employee
    )
    assert ack.status_code == 200, ack.text

    # Re-running after dispatch/acknowledgement must be refused (409), not wipe records.
    rerun = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=2", headers=employer
    )
    assert rerun.status_code == 409, rerun.text

    mine = await client.get("/api/interventions/summaries/mine", headers=employee)
    assert mine.status_code == 200
    assert mine.json()[0]["acknowledged_at"], "acknowledgement must be preserved"


@pytest.mark.asyncio
async def test_risk_explanation_includes_feature_importances(client):
    """Risk explanation returns risk tier and non-empty feature importances from Random Forest."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")

    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 3.5 for competency in COMPETENCIES},
    )

    response = await client.get(
        f"/api/evaluations/{carlos_id}/risk-explanation", headers=employer
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert "predicted_tier" in data
    assert "confidence" in data
    assert "feature_importances" in data
    assert len(data["feature_importances"]) > 0


@pytest.mark.asyncio
async def test_regularization_recommendation(client):
    """The decision is built from the first five monthly aggregates, per Ch. 3."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    employees = (await client.get("/api/employees/", headers=employer)).json()
    maria = next(e for e in employees if e["user"]["full_name"] == "Maria Midterm")
    start = date.fromisoformat(maria["start_date"])

    # One rating per month for the first five months, every score 4.0, so the
    # monthly basis is unambiguous: the decision must land on 4.0 and not be
    # dragged by any ratings outside the window.
    for month in range(1, REGULARIZATION_REVIEW_MONTHS + 1):
        rating = await client.post(
            f"/api/evaluations/{maria['id']}/weekly",
            headers=employer,
            json={
                **{competency: 4.0 for competency in COMPETENCIES},
                "evaluation_date": (start + timedelta(days=(month - 1) * 30 + 1)).isoformat(),
            },
        )
        assert rating.status_code == 201, rating.text
        rollup = await client.post(
            f"/api/interventions/{maria['id']}/monthly-rollup?month_number={month}",
            headers=employer,
        )
        assert rollup.status_code in (200, 201), rollup.text

    created = await client.post(
        f"/api/evaluations/{maria['id']}/regularization-recommendation", headers=employer
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["month_number"] == REGULARIZATION_REVIEW_MONTHS
    assert body["overall_average"] == pytest.approx(4.0)
    assert body["recommendation"] in ("Regularize", "Do Not Regularize")

    fetched = await client.get(
        f"/api/evaluations/{maria['id']}/regularization-recommendation", headers=employer
    )
    assert fetched.status_code == 200
    assert fetched.json()["id"] == body["id"]


@pytest.mark.asyncio
async def test_regularization_recommendation_ignores_months_after_the_fifth(client):
    """A month outside the review window must not move the decision."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    employees = (await client.get("/api/employees/", headers=employer)).json()
    maria = next(e for e in employees if e["user"]["full_name"] == "Maria Midterm")
    start = date.fromisoformat(maria["start_date"])

    for month in range(1, REGULARIZATION_REVIEW_MONTHS + 2):
        await client.post(
            f"/api/evaluations/{maria['id']}/weekly",
            headers=employer,
            json={
                # Month 6 fails hard; months 1-5 are perfect.
                **{competency: (1.0 if month > REGULARIZATION_REVIEW_MONTHS else 4.0)
                   for competency in COMPETENCIES},
                "evaluation_date": (start + timedelta(days=(month - 1) * 30 + 1)).isoformat(),
            },
        )
        await client.post(
            f"/api/interventions/{maria['id']}/monthly-rollup?month_number={month}",
            headers=employer,
        )

    created = await client.post(
        f"/api/evaluations/{maria['id']}/regularization-recommendation", headers=employer
    )
    assert created.status_code == 201, created.text
    # If month 6 leaked in, this would be well below 4.0.
    assert created.json()["overall_average"] == pytest.approx(4.0)


@pytest.mark.asyncio
async def test_regularization_recommendation_requires_day_150(client):
    """Before Day 150 the mid-5th-month recommendation is refused (400)."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")  # seeded at Day 30
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 4.5 for competency in COMPETENCIES},
    )

    response = await client.post(
        f"/api/evaluations/{carlos_id}/regularization-recommendation", headers=employer
    )
    assert response.status_code == 400, response.text
    assert "150 days" in response.json()["detail"]


@pytest.mark.asyncio
async def test_rollup_requires_active_employee(client):
    """Monthly rollups are refused for non-active (terminated) employees (400)."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")

    terminated = await client.patch(
        f"/api/employees/{carlos_id}/status",
        headers=employer,
        json={"status": "terminated", "reason": "Article 296 non-regularization."},
    )
    assert terminated.status_code == 200, terminated.text

    response = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=1", headers=employer
    )
    assert response.status_code == 400, response.text
    assert "active" in response.json()["detail"]


@pytest.mark.asyncio
async def test_regularization_recommendation_requires_monthly_summaries(client):
    """Without the monthly aggregates there is nothing for the classifier to read."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    maria_id = await find_employee_id(client, employer, "Maria Midterm")

    response = await client.post(
        f"/api/evaluations/{maria_id}/regularization-recommendation", headers=employer
    )
    assert response.status_code == 404, response.text
    assert "monthly summaries" in response.json()["detail"]


@pytest.mark.asyncio
async def test_monthly_summary_dispatch_and_acknowledge(client):
    """Employer dispatches monthly summary, employee receives and acknowledges it."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 3.5 for competency in COMPETENCIES},
    )
    rollup = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=2", headers=employer
    )
    assert rollup.status_code == 201, rollup.text
    summary_id = rollup.json()["id"]

    employee = await login_user(client, EMP1_EMAIL)
    before = await client.get("/api/interventions/summaries/mine", headers=employee)
    assert before.status_code == 200 and before.json() == []

    dispatch = await client.post(
        f"/api/interventions/summaries/{summary_id}/dispatch", headers=employer
    )
    assert dispatch.status_code == 200, dispatch.text
    assert dispatch.json()["dispatched_at"]

    mine = await client.get("/api/interventions/summaries/mine", headers=employee)
    assert mine.status_code == 200 and len(mine.json()) == 1

    ack = await client.post(
        f"/api/interventions/summaries/{summary_id}/acknowledge", headers=employee
    )
    assert ack.status_code == 200, ack.text
    assert ack.json()["acknowledged_at"]


@pytest.mark.asyncio
async def test_notifications_created_on_dispatch(client):
    """Dispatching a monthly summary generates in-app notifications for the employee."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 3.5 for competency in COMPETENCIES},
    )
    rollup = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=2", headers=employer
    )
    assert rollup.status_code == 201, rollup.text
    summary_id = rollup.json()["id"]
    await client.post(
        f"/api/interventions/summaries/{summary_id}/dispatch", headers=employer
    )

    employee = await login_user(client, EMP1_EMAIL)
    notes = await client.get("/api/notifications", headers=employee)
    assert notes.status_code == 200, notes.text
    assert len(notes.json()) >= 1
    notification_id = notes.json()[0]["id"]

    read = await client.post(
        f"/api/notifications/{notification_id}/read", headers=employee
    )
    assert read.status_code == 200, read.text
    assert read.json()["is_read"] is True


@pytest.mark.asyncio
async def test_printable_report(client):
    """Evaluation report endpoint returns printable HTML containing employee and score data."""
    supervisor = await login_user(client, SUPERVISOR_EMAIL)
    carlos_id = await find_employee_id(client, supervisor, "Carlos Early")
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=supervisor,
        json={competency: 4.0 for competency in COMPETENCIES},
    )
    response = await client.get(f"/api/evaluations/{carlos_id}/report", headers=supervisor)
    assert response.status_code == 200, response.text
    assert "text/html" in response.headers["content-type"]
    assert "Carlos Early" in response.text
    # Scores carry the percentage alongside the stored 1.0-5.0 value, so the
    # printed report reads the same way as the app.
    assert "4.0 (80%)" in response.text


@pytest.mark.asyncio
async def test_report_pdf_download(client):
    """The same report is downloadable as a real PDF file."""
    supervisor = await login_user(client, SUPERVISOR_EMAIL)
    carlos_id = await find_employee_id(client, supervisor, "Carlos Early")

    response = await client.get(f"/api/evaluations/{carlos_id}/report.pdf", headers=supervisor)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert "attachment" in response.headers["content-disposition"]
    assert response.content[:5] == b"%PDF-"
    assert len(response.content) > 500


def test_to_percent_maps_the_scale_with_the_standard_at_80():
    """The PDF's percentage is a projection of the stored 1.0-5.0 score."""
    from backend.domain import to_percent

    assert to_percent(1.0) == 20
    assert to_percent(3.0) == 60
    assert to_percent(4.0) == 80
    assert to_percent(4.25) == 85
    assert to_percent(5.0) == 100


@pytest.mark.asyncio
async def test_reports_library_generate_list_and_delete(client):
    """The report library records a generated report and removes it on delete."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 4.0 for competency in COMPETENCIES},
    )

    created = await client.post(
        "/api/reports",
        headers=employer,
        json={"employee_id": carlos_id, "report_type": "performance"},
    )
    assert created.status_code == 201, created.text
    report_id = created.json()["id"]
    assert created.json()["employee_name"] == "Carlos Early"

    listed = await client.get("/api/reports", headers=employer)
    assert listed.status_code == 200, listed.text
    assert any(r["id"] == report_id for r in listed.json())

    deleted = await client.delete(f"/api/reports/{report_id}", headers=employer)
    assert deleted.status_code == 204, deleted.text

    after = await client.get("/api/reports", headers=employer)
    assert all(r["id"] != report_id for r in after.json())

    missing = await client.delete(f"/api/reports/{report_id}", headers=employer)
    assert missing.status_code == 404, missing.text


@pytest.mark.asyncio
async def test_report_generation_refuses_an_unassigned_employee(client):
    """An employee with no start date has no day count, so a report is refused.

    The renderer called ``start_date.isoformat()`` on ``None``, which raised
    AttributeError -> an unhandled 500. The browser could not even read that 500
    (Starlette's error middleware sits outside CORS, so the response carried no
    Access-Control-Allow-Origin), and the UI showed a bare "Network Error".
    """
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")

    # Simulate a record whose probation clock has not started.
    async with async_session_maker() as session:
        employee = (
            await session.execute(
                select(ProbationaryEmployee).where(
                    ProbationaryEmployee.id == uuid.UUID(carlos_id)
                )
            )
        ).scalar_one()
        employee.start_date = None
        employee.day_180_date = None
        employee.status = ProbationStatus.PENDING
        await session.commit()

    created = await client.post(
        "/api/reports",
        headers=employer,
        json={"employee_id": carlos_id, "report_type": "performance"},
    )
    assert created.status_code == 400, created.text
    assert "start date" in created.json()["detail"]

    # The printable routes share the same renderer, so they refuse it too.
    printable = await client.get(f"/api/evaluations/{carlos_id}/report", headers=employer)
    assert printable.status_code == 400, printable.text


@pytest.mark.asyncio
async def test_employee_can_complete_approved_training(client):
    """An employee marks an approved intervention completed; not-approved and wrong-role are rejected."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    employee = await login_user(client, EMP1_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")

    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={
            "task_completion": 2.0,
            "attendance_and_punctuality": 2.0,
            "communication_and_teamwork": 3.0,
            "initiative_and_adaptability": 3.0,
            "quality_of_work": 2.0,
        },
    )
    rollup = await client.post(
        f"/api/interventions/{carlos_id}/monthly-rollup?month_number=2", headers=employer
    )
    assert rollup.status_code == 201, rollup.text

    pending = (await client.get("/api/interventions/pending", headers=employer)).json()
    assert pending
    plan_id = pending[0]["id"]

    # Cannot complete a plan that has not been approved yet.
    not_approved = await client.post(
        f"/api/interventions/{plan_id}/complete", headers=employee
    )
    assert not_approved.status_code == 409

    # A non-employee role cannot use the employee completion endpoint.
    forbidden = await client.post(
        f"/api/interventions/{plan_id}/complete", headers=employer
    )
    assert forbidden.status_code == 403

    sign = await client.post(
        f"/api/interventions/{plan_id}/sign-off", headers=employer, json={"approved": True}
    )
    assert sign.status_code == 200, sign.text
    # Per-cycle approval record: the approver is recorded and the rationale is
    # frozen at the value that was on screen at sign-off.
    assert sign.json()["employer_approved_by_id"] is not None
    assert sign.json()["approved_rationale"] == sign.json()["rationale"]

    done = await client.post(f"/api/interventions/{plan_id}/complete", headers=employee)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"
    assert done.json()["completed_at"] is not None

    mine = (await client.get("/api/interventions/mine", headers=employee)).json()
    assert any(p["id"] == plan_id and p["status"] == "completed" for p in mine)
