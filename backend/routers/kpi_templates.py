"""Employer-defined KPI rubric templates, applied **per employee**.

``KpiRubric`` (``routers/kpi.py``) stays the organization-wide default. A template
is one of several named presets of the five statutory competencies, selected for an
individual employee through ``probationary_employees.kpi_template_id``
(ARCHITECTURE.md §2).

Targets are employer-set on the 0–100 scale and weights are relative, capped at
100% in total (owner decision 2026-10-31: the previous 80 floor was removed).
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..audit import record_activity
from ..auth import require_role, deny_super_admin
from ..database import get_db
from ..models import KpiTemplate, KpiTemplateItem, ProbationaryEmployee, User, UserRole
from ..schemas import (
    KpiTemplateCreate,
    KpiTemplateItemIn,
    KpiTemplateResponse,
    KpiTemplateUpdate,
)

router = APIRouter(prefix="/api/kpi-templates", tags=["KPI Templates"], dependencies=[Depends(deny_super_admin)])


def _items_from(items: list[KpiTemplateItemIn]) -> list[KpiTemplateItem]:
    return [
        KpiTemplateItem(
            competency=item.competency,
            target_score=item.target_score,
            weight=item.weight,
        )
        for item in items
    ]


async def _get_owned(
    db: AsyncSession, template_id: uuid.UUID, organization_id: str
) -> KpiTemplate:
    """Load one template for this tenant, or 404 (never leak another tenant's)."""
    template = (
        await db.execute(
            select(KpiTemplate)
            .options(selectinload(KpiTemplate.items))
            .where(
                KpiTemplate.id == template_id,
                KpiTemplate.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found"
        )
    return template


async def _assert_name_free(
    db: AsyncSession,
    organization_id: str,
    name: str,
    exclude: uuid.UUID | None = None,
) -> None:
    stmt = select(KpiTemplate.id).where(
        KpiTemplate.organization_id == organization_id,
        KpiTemplate.name == name,
    )
    if exclude is not None:
        stmt = stmt.where(KpiTemplate.id != exclude)
    if (await db.execute(stmt)).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A template with that name already exists.",
        )


@router.get(
    "",
    response_model=list[KpiTemplateResponse],
    summary="List KPI templates (Employer, Supervisor)",
)
async def list_templates(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_role(UserRole.EMPLOYER, UserRole.SUPERVISOR)
    ),
) -> list[KpiTemplate]:
    """Return the tenant's templates, each with its five items."""
    rows = (
        await db.execute(
            select(KpiTemplate)
            .options(selectinload(KpiTemplate.items))
            .where(KpiTemplate.organization_id == current_user.organization_id)
            .order_by(KpiTemplate.name)
        )
    ).scalars().all()
    return list(rows)


@router.post(
    "",
    response_model=KpiTemplateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a KPI template (Employer)",
)
async def create_template(
    payload: KpiTemplateCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> KpiTemplate:
    """Create a named preset covering all five competencies."""
    name = payload.name.strip()
    await _assert_name_free(db, current_user.organization_id, name)

    template = KpiTemplate(
        organization_id=current_user.organization_id,
        name=name,
        items=_items_from(payload.items),
    )
    db.add(template)
    await db.flush()
    record_activity(
        db,
        organization_id=current_user.organization_id,
        actor=current_user,
        action="kpi_template.create",
        entity_type="kpi_template",
        entity_id=template.id,
        detail=name,
    )
    await db.commit()
    return await _get_owned(db, template.id, current_user.organization_id)


@router.put(
    "/{template_id}",
    response_model=KpiTemplateResponse,
    summary="Replace a KPI template's name and items (Employer)",
)
async def update_template(
    template_id: uuid.UUID,
    payload: KpiTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> KpiTemplate:
    """Rename a template and replace its five items atomically."""
    template = await _get_owned(db, template_id, current_user.organization_id)
    name = payload.name.strip()
    await _assert_name_free(db, current_user.organization_id, name, exclude=template_id)

    template.name = name
    # delete-orphan on the relationship removes the previous items.
    template.items = _items_from(payload.items)
    record_activity(
        db,
        organization_id=current_user.organization_id,
        actor=current_user,
        action="kpi_template.update",
        entity_type="kpi_template",
        entity_id=template.id,
        detail=name,
    )
    await db.commit()
    return await _get_owned(db, template.id, current_user.organization_id)


@router.delete(
    "/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a KPI template (Employer)",
)
async def delete_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> Response:
    """Delete a template that is not assigned to any employee.

    Refused while assigned: deleting it would silently move those employees back to
    the organization default, changing the standard they are measured against.
    """
    template = await _get_owned(db, template_id, current_user.organization_id)

    assigned = (
        await db.execute(
            select(ProbationaryEmployee.id).where(
                ProbationaryEmployee.kpi_template_id == template.id,
                ProbationaryEmployee.organization_id == current_user.organization_id,
            )
        )
    ).first()
    if assigned is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This template is assigned to at least one employee. Unassign them "
                "before deleting it."
            ),
        )

    await db.delete(template)
    record_activity(
        db,
        organization_id=current_user.organization_id,
        actor=current_user,
        action="kpi_template.delete",
        entity_type="kpi_template",
        entity_id=template_id,
        detail=template.name,
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
