"""Every employee-scoped read endpoint must survive every probation status.

The report crash came from an endpoint meeting a data state no test exercised: an
unassigned (``pending``) employee, whose ``start_date`` is ``None``. Rendering then
called ``start_date.isoformat()`` on ``None`` and raised an unhandled 500.

This walks all four ``ProbationStatus`` values across every employee-scoped read
endpoint and asserts no 5xx, so a new branch on ``status`` or ``start_date`` cannot
silently introduce one. The set was verified by hand against a live server first;
this pins it.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from backend.database import async_session_maker
from backend.models import ProbationaryEmployee, ProbationStatus
from backend.tests.helpers import EMPLOYER_EMAIL, find_employee_id, login_user

# Employee-scoped read endpoints ({id} is substituted). Kept as literal paths so a
# rename fails here as well as in the app.
_EMPLOYEE_ENDPOINTS = (
    "/api/employees/{id}",
    "/api/evaluations/{id}/scorecard",
    "/api/evaluations/{id}/risk-explanation",
    "/api/evaluations/{id}/trend",
    "/api/evaluations/{id}/report",
    "/api/evaluations/{id}/report.pdf",
    "/api/evaluations/{id}/audit-trail",
    "/api/evaluations/{id}/audit-trail/verify",
)

# Tenant-wide reads that also have to cope with an unassigned record.
_TENANT_ENDPOINTS = (
    "/api/employees/",
    "/api/employees/milestones",
)


async def _set_status(employee_id: str, status: ProbationStatus) -> None:
    """Move one employee to ``status``, clearing the clock for a pending record."""
    async with async_session_maker() as session:
        employee = (
            await session.execute(
                select(ProbationaryEmployee).where(
                    ProbationaryEmployee.id == uuid.UUID(employee_id)
                )
            )
        ).scalar_one()
        employee.status = status
        if status is ProbationStatus.PENDING:
            # An unassigned record has no probation clock at all.
            employee.start_date = None
            employee.day_180_date = None
        await session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", list(ProbationStatus), ids=lambda s: s.value)
async def test_no_endpoint_returns_a_server_error_for_any_status(client, status):
    """No employee status may produce a 5xx on a read endpoint."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    employee_id = await find_employee_id(client, employer, "Carlos Early")
    await _set_status(employee_id, status)

    failures: list[str] = []
    for path in _EMPLOYEE_ENDPOINTS + _TENANT_ENDPOINTS:
        response = await client.get(path.format(id=employee_id), headers=employer)
        if response.status_code >= 500:
            failures.append(
                f"{path} -> {response.status_code} {response.text[:160]}"
            )

    assert not failures, (
        f"server error(s) for a '{status.value}' employee:\n" + "\n".join(failures)
    )


@pytest.mark.asyncio
async def test_report_routes_explain_an_unassigned_employee(client):
    """Both report routes must refuse with a reason, not crash.

    They share the renderer, so the 400 guard has to cover the printable HTML and
    the PDF alike.
    """
    employer = await login_user(client, EMPLOYER_EMAIL)
    employee_id = await find_employee_id(client, employer, "Carlos Early")
    await _set_status(employee_id, ProbationStatus.PENDING)

    for path in ("/api/evaluations/{id}/report", "/api/evaluations/{id}/report.pdf"):
        response = await client.get(path.format(id=employee_id), headers=employer)
        assert response.status_code == 400, f"{path} -> {response.status_code}"
        assert "start date" in response.text, f"{path} did not explain why"


@pytest.mark.asyncio
async def test_milestone_item_declines_an_unassigned_record(client):
    """``_milestone_item`` guards itself, not just its caller's query filter."""
    from backend.routers.employees import _milestone_item
    from backend.timeutils import manila_today

    async with async_session_maker() as session:
        employee = (
            await session.execute(
                select(ProbationaryEmployee).where(
                    ProbationaryEmployee.start_date.is_(None)
                )
            )
        ).scalars().first()
        if employee is None:
            employee = (
                await session.execute(select(ProbationaryEmployee))
            ).scalars().first()
            employee.start_date = None
            employee.day_180_date = None

        assert _milestone_item(employee, manila_today()) is None
