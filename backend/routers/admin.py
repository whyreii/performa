"""Admin routes: User account management module for system administrators."""
from __future__ import annotations

import re
import secrets
import unicodedata
import uuid
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_password_hash, require_role
from ..audit import record_activity
from ..config import get_settings
from ..database import get_db
from ..domain import (
    MILESTONE_CRITICAL_DAY,
    MILESTONE_NOTICE_DAY,
    MILESTONE_REVIEW_DAY,
    PROBATION_TERM_DAYS,
)
from ..models import (
    ActivityLog,
    MonthlySummary,
    Organization,
    ProbationStatus,
    ProbationaryEmployee,
    TrainingPlan,
    TrainingStatusEnum,
    User,
    UserRole,
)
from ..schemas import (
    ActivityLogResponse,
    OrganizationResponse,
    PasswordStr,
    UserResponse,
    validate_email,
)
from ..timeutils import manila_day_start_utc, manila_today
from .kpi import INDUSTRY_TEMPLATES
from .auth import _issue_invite

router = APIRouter(prefix="/api/admin", tags=["Admin User Management"])

# The platform-level Super Admin shares the account-provisioning surface with the
# tenant Admin (ARCHITECTURE.md §6a-9). System settings and the tenant performance
# overview stay Admin-only, so the Super Admin never reaches performance data.
admin_or_super_admin = require_role(UserRole.ADMIN, UserRole.SUPER_ADMIN)

DEADLINE_THRESHOLDS = {
    "day_150": MILESTONE_REVIEW_DAY,
    "day_165": MILESTONE_NOTICE_DAY,
    "day_178": MILESTONE_CRITICAL_DAY,
    "day_180": PROBATION_TERM_DAYS,
}

# Presentation windows for the platform analytics endpoint.
ANALYTICS_MONTHS = 6
ANALYTICS_TOP_COMPANIES = 5


class AdminCreateUserRequest(BaseModel):
    # Name parts, collected by the Administrator's create-account form. When any
    # part is supplied, all three are required (middle name included) and the
    # address is generated server-side; a caller may not choose it.
    first_name: Optional[str] = Field(default=None, max_length=100)
    middle_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)

    # Back-compat: a single full name plus a caller-supplied email, still used by
    # the API tests and by clients that never split the name.
    full_name: Optional[str] = Field(default=None, max_length=255)
    email: Optional[str] = Field(default=None, max_length=255)
    # Real inbox that receives the generated temporary password. Required with
    # the name-parts form, because the generated login address is on a platform
    # domain that is not guaranteed to accept mail.
    contact_email: Optional[str] = Field(default=None, max_length=255)
    # Optional: when omitted, a strong password is generated and emailed to the
    # account. Supplying one is kept for API/back-compat and tests.
    password: Optional[PasswordStr] = Field(default=None, min_length=8, max_length=128)
    role: UserRole
    # Optional tenant to place the account in. A new name provisions a new
    # Organization (empty workspace); an existing name reuses that tenant.
    # Omitted/blank keeps the administrator's own tenant (backward compatible).
    organization_name: Optional[str] = Field(default=None, max_length=255)

    # Employee-only fields. When role is probationary_employee the account and its
    # probationary profile are created together, so the account appears on the
    # employer side immediately. The record starts PENDING: the Employer assigns
    # the start date and supervisor later, which is when the 180-day clock starts.
    job_title: Optional[str] = Field(default=None, max_length=255)
    department: Optional[str] = Field(default=None, max_length=255)
    supervisor_id: Optional[uuid.UUID] = None

    @field_validator("email", "contact_email")
    @classmethod
    def _check_email(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        return validate_email(value)

    @model_validator(mode="after")
    def _resolve_name_and_email(self) -> "AdminCreateUserRequest":
        """Join the name parts, and decide whether the email is generated."""
        parts = [self.first_name, self.middle_name, self.last_name]
        if any(part is not None for part in parts):
            if any(not (part or "").strip() for part in parts):
                raise ValueError(
                    "first_name, middle_name and last_name are all required"
                )
            cleaned = [part.strip() for part in parts if part is not None]
            self.first_name, self.middle_name, self.last_name = cleaned
            joined = " ".join(cleaned)
            if len(joined) > 255:
                raise ValueError("The full name is too long")
            self.full_name = joined
            # A generated address replaces any client-supplied one: the form has
            # no email field, and the Admin must not pick someone's login identity.
            self.email = None
            # The password still has to reach a human, so a real inbox is required
            # even though the login address is generated.
            if not (self.contact_email or "").strip():
                raise ValueError(
                    "contact_email is required: the generated sign-in address "
                    "cannot receive the temporary password"
                )
            self.contact_email = self.contact_email.strip()
        elif not (self.full_name or "").strip():
            raise ValueError(
                "Provide first_name, middle_name and last_name (or a full_name)"
            )
        else:
            self.full_name = self.full_name.strip()
            if not self.email:
                raise ValueError("email is required when name parts are not supplied")
            # Back-compat: the supplied address is both identity and inbox.
            self.contact_email = (self.contact_email or self.email).strip()
        return self


def _email_local_part(first_name: str, last_name: str) -> str:
    """``Maria Santos`` -> ``maria.santos``; diacritics folded, punctuation dotted."""
    raw = f"{first_name}.{last_name}"
    ascii_text = (
        unicodedata.normalize("NFKD", raw)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    slug = re.sub(r"[^a-z0-9]+", ".", ascii_text).strip(".")
    return slug or "user"


async def _generate_account_email(
    db: AsyncSession, first_name: str, last_name: str
) -> str:
    """A unique ``first.last@<ACCOUNT_EMAIL_DOMAIN>`` address for a new account.

    Collisions get a numeric suffix (``maria.santos2``, ``maria.santos3``, …).
    ``users.email`` is globally unique, so this loop is the single source of the
    suffix rule; concurrent inserts are still caught by ``IntegrityError``.
    """
    domain = (get_settings().account_email_domain or "").strip().lstrip("@")
    if not domain:
        domain = "performa.quest"
    local_part = _email_local_part(first_name, last_name)

    candidate = f"{local_part}@{domain}"
    suffix = 2
    while (
        await db.execute(select(User.id).where(User.email == candidate))
    ).scalar_one_or_none() is not None:
        if suffix > 999:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Could not generate a unique email address for this name.",
            )
        candidate = f"{local_part}{suffix}@{domain}"
        suffix += 1
    return candidate


async def _org_employer_id(db: AsyncSession, organization_id: str) -> Optional[uuid.UUID]:
    """Return an employer account in the organization, or None if there is none.

    A probationary record must be owned by an Employer (the Admin is never an
    employer), so a new employee account is attached to the organization's
    existing employer.
    """
    return (
        await db.execute(
            select(User.id)
            .where(
                User.organization_id == organization_id,
                User.role == UserRole.EMPLOYER,
                User.is_active.is_(True),
            )
            .order_by(User.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()


def _slugify(value: str) -> str:
    """Lowercase, dash-separated slug for a new tenant key."""
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "org"


async def _unique_slug(db: AsyncSession, base: str) -> str:
    """Return a slug not already used by an organization."""
    slug = base
    suffix = 2
    while (
        await db.execute(select(Organization.id).where(Organization.slug == slug))
    ).scalar_one_or_none() is not None:
        slug = f"{base}-{suffix}"
        suffix += 1
    return slug


async def _resolve_organization_id(
    db: AsyncSession, organization_name: Optional[str]
) -> Optional[str]:
    """Resolve a tenant slug from a name, creating the Organization when new.

    Returns ``None`` when no name is supplied so callers fall back to their own
    tenant.
    """
    if organization_name is None or not organization_name.strip():
        return None
    name = organization_name.strip()
    existing = (
        await db.execute(select(Organization).where(Organization.name == name))
    ).scalar_one_or_none()
    if existing is not None:
        return existing.slug
    slug = await _unique_slug(db, _slugify(name))
    db.add(Organization(name=name, slug=slug))
    await db.flush()
    return slug


class AdminUpdateStatusRequest(BaseModel):
    is_active: bool


@router.get(
    "/users",
    response_model=list[UserResponse],
    summary="List all platform user accounts (Admin only)",
)
async def list_users(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(admin_or_super_admin),
) -> list[UserResponse]:
    """Retrieve every account across all tenants for platform oversight."""
    result = await db.execute(select(User).order_by(User.created_at.desc()))
    users = list(result.scalars().all())
    org_names = {
        org.slug: org.name
        for org in (await db.execute(select(Organization))).scalars().all()
    }
    responses: list[UserResponse] = []
    for user in users:
        item = UserResponse.model_validate(user)
        item.organization_name = org_names.get(user.organization_id)
        responses.append(item)
    return responses


@router.get(
    "/organizations",
    response_model=list[OrganizationResponse],
    summary="List all tenant organizations (Admin only)",
)
async def list_organizations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(admin_or_super_admin),
) -> list[Organization]:
    """Return every tenant on the platform for account provisioning."""
    result = await db.execute(select(Organization).order_by(Organization.name.asc()))
    return list(result.scalars().all())


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user account with specified role (Admin only)",
)
async def create_user(
    payload: AdminCreateUserRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(admin_or_super_admin),
) -> UserResponse:
    """Create a new user account and assign their role (Employer, Supervisor, or Probationary Employee).

    When ``organization_name`` names a new tenant, that Organization is
    provisioned so the account starts with an empty workspace.

    A **Super Admin** has no tenant of its own, so it must name the company and may
    only create that company's Admin (`ARCHITECTURE.md` §6a-9).
    """
    if current_user.role == UserRole.SUPER_ADMIN and payload.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "A Super Admin creates a company's Admin account. The Admin then "
                "creates the employer, supervisor and employee accounts."
            ),
        )
    if current_user.role == UserRole.SUPER_ADMIN and not (
        payload.organization_name or ""
    ).strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A company name is required: the Super Admin belongs to no company.",
        )
    # A name-parts request always gets a generated address (the form has no email
    # field); a back-compat request keeps the caller-supplied one.
    if payload.first_name and payload.last_name:
        email = await _generate_account_email(
            db, payload.first_name, payload.last_name
        )
    else:
        email = payload.email or ""

    # Email is globally unique across the platform (see User model)
    existing = await db.execute(select(User.id).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An account with email '{email}' already exists.",
        )

    organization_id = (
        await _resolve_organization_id(db, payload.organization_name)
        or current_user.organization_id
    )

    # A probationary employee account is created together with its profile, so it
    # appears on the employer side immediately. The HR fields are required here;
    # all of them stay editable by the Employer afterwards.
    employer_id: Optional[uuid.UUID] = None
    supervisor_id: Optional[uuid.UUID] = None
    if payload.role == UserRole.PROBATIONARY_EMPLOYEE:
        if not (payload.job_title or "").strip() or not (payload.department or "").strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "job_title and department are required to create a probationary "
                    "employee account."
                ),
            )
        employer_id = await _org_employer_id(db, organization_id)
        if employer_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "This organization has no employer account to own the employee "
                    "record. Create an employer account first."
                ),
            )
        if payload.supervisor_id is not None:
            supervisor = await db.get(User, payload.supervisor_id)
            if (
                supervisor is None
                or supervisor.organization_id != organization_id
                or supervisor.role != UserRole.SUPERVISOR
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="supervisor_id must reference a supervisor in this organization",
                )
            supervisor_id = payload.supervisor_id

    # Supplying a password is kept for API/tests back-compat. The form does not:
    # an invited account stays unusable until the owner sets one from the emailed
    # link, which also verifies the address.
    invited = payload.password is None
    raw_password = payload.password or secrets.token_urlsafe(32)

    new_user = User(
        email=email,
        contact_email=payload.contact_email,
        full_name=payload.full_name or "",
        first_name=payload.first_name,
        middle_name=payload.middle_name,
        last_name=payload.last_name,
        hashed_password=get_password_hash(raw_password),
        role=payload.role,
        organization_id=organization_id,
        is_active=True,
        email_verified=not invited,
    )
    db.add(new_user)
    await db.flush()

    if payload.role == UserRole.PROBATIONARY_EMPLOYEE:
        db.add(
            ProbationaryEmployee(
                user_id=new_user.id,
                employer_id=employer_id,
                supervisor_id=supervisor_id,
                organization_id=organization_id,
                job_title=(payload.job_title or "").strip(),
                department=(payload.department or "").strip(),
                start_date=None,
                day_180_date=None,
                status=ProbationStatus.PENDING,
            )
        )
        await db.flush()
    record_activity(
        db,
        # A Super Admin has no tenant of its own, so the entry is filed against
        # the company it just provisioned.
        organization_id=current_user.organization_id or organization_id,
        actor=current_user,
        action="user.create",
        entity_type="user",
        entity_id=new_user.id,
        detail=f"{new_user.role.value}:{new_user.email}",
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An account with email '{email}' already exists.",
        )
    await db.refresh(new_user)

    # The created account's company label, resolved once for the response — the
    # list endpoint does the same, so a create reply is never a partial row.
    organization_name = (
        await db.execute(
            select(Organization.name).where(Organization.slug == organization_id)
        )
    ).scalar_one_or_none()
    response = UserResponse.model_validate(new_user)
    response.organization_name = organization_name

    if invited:
        invite_link = await _issue_invite(
            db,
            new_user,
            new_user.contact_email or new_user.email,
            organization_name,
        )
        # Dev/demo only (see EXPOSE_INVITE_LINK): return the link so it can be
        # copied when outbound mail is not configured.
        if get_settings().expose_invite_link:
            response.invite_link = invite_link

    return response


@router.patch(
    "/users/{user_id}/status",
    response_model=UserResponse,
    summary="Activate or deactivate a user account (Admin only)",
)
async def update_user_status(
    user_id: uuid.UUID,
    payload: AdminUpdateStatusRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(admin_or_super_admin),
) -> User:
    """Toggle a user's active status."""
    if user_id == current_user.id and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot deactivate their own account.",
        )

    target_user = await db.get(User, user_id)
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    if not payload.is_active and target_user.role in (
        UserRole.ADMIN,
        UserRole.SUPER_ADMIN,
    ):
        other_active = (
            await db.execute(
                select(func.count())
                .select_from(User)
                .where(
                    User.role == target_user.role,
                    User.is_active.is_(True),
                    User.id != target_user.id,
                )
            )
        ).scalar_one()
        if other_active == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Cannot deactivate the last active administrator."
                    if target_user.role == UserRole.ADMIN
                    else "Cannot deactivate the last active super administrator."
                ),
            )

    target_user.is_active = payload.is_active
    record_activity(
        db,
        # Super Admin entries are filed against the affected account's company.
        organization_id=current_user.organization_id or target_user.organization_id,
        actor=current_user,
        action="user.status",
        entity_type="user",
        entity_id=target_user.id,
        detail=f"is_active={payload.is_active}",
    )
    await db.commit()
    await db.refresh(target_user)
    return target_user


@router.get(
    "/activity",
    response_model=list[ActivityLogResponse],
    summary="List the platform audit log (Admin only)",
)
async def list_activity(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    # Business dates are Asia/Manila calendar days, inclusive at both ends.
    from_: Optional[date] = Query(
        default=None, alias="from", description="First Manila day to include (YYYY-MM-DD)."
    ),
    to: Optional[date] = Query(
        default=None, alias="to", description="Last Manila day to include (YYYY-MM-DD)."
    ),
    # Matches the actor's display name (case-insensitive substring) or, when the
    # value is a full UUID, the actor's account id exactly.
    user: Optional[str] = Query(
        default=None, max_length=255, description="Actor name or actor account id."
    ),
    action: Optional[str] = Query(
        default=None, max_length=100, description="Exact action key, e.g. user.create."
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(admin_or_super_admin),
) -> list[ActivityLogResponse]:
    """Return general system activity entries across the platform.

    The optional filters combine freely; omitting all of them keeps the
    unfiltered newest-first listing.
    """
    if from_ is not None and to is not None and from_ > to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="'from' must be on or before 'to'.",
        )

    conditions = []
    if from_ is not None:
        conditions.append(ActivityLog.created_at >= manila_day_start_utc(from_))
    if to is not None:
        # Exclusive upper bound on the day after ``to`` keeps the range
        # inclusive without assuming a time on the last day.
        conditions.append(
            ActivityLog.created_at < manila_day_start_utc(to + timedelta(days=1))
        )
    if user is not None and user.strip():
        value = user.strip()
        actor_matches = [
            func.lower(ActivityLog.actor_name).contains(
                value.lower(), autoescape=True
            )
        ]
        try:
            actor_id = uuid.UUID(value)
        except ValueError:
            pass
        else:
            actor_matches.append(ActivityLog.actor_id == actor_id)
        conditions.append(or_(*actor_matches))
    if action is not None and action.strip():
        conditions.append(ActivityLog.action == action.strip())

    stmt = select(ActivityLog)
    if conditions:
        stmt = stmt.where(*conditions)
    stmt = (
        stmt.order_by(ActivityLog.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    logs = list((await db.execute(stmt)).scalars().all())
    org_names = {
        org.slug: org.name
        for org in (await db.execute(select(Organization))).scalars().all()
    }
    return [
        ActivityLogResponse.model_validate(log).model_copy(
            update={"organization_name": org_names.get(log.organization_id)}
        )
        for log in logs
    ]


@router.get("/settings", summary="System settings (Admin only)")
async def get_system_settings(
    current_user: User = Depends(require_role(UserRole.ADMIN)),
) -> dict:
    """Return the statutory deadline thresholds and the KPI template library."""
    return {
        "deadline_thresholds": DEADLINE_THRESHOLDS,
        "kpi_templates": INDUSTRY_TEMPLATES,
        # The domain Administrator-provisioned sign-in addresses are built on.
        # Exposed so the create form can preview the generated address instead of
        # duplicating the value in the frontend.
        "account_email_domain": get_settings().account_email_domain,
    }


@router.get("/reports/overview", summary="Tenant performance overview (Admin only)")
async def reports_overview(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
) -> dict:
    """Aggregate probationary and intervention metrics for the tenant."""
    organization_id = current_user.organization_id

    total = (
        await db.execute(
            select(func.count())
            .select_from(ProbationaryEmployee)
            .where(ProbationaryEmployee.organization_id == organization_id)
        )
    ).scalar_one()

    status_rows = (
        await db.execute(
            select(ProbationaryEmployee.status, func.count())
            .where(ProbationaryEmployee.organization_id == organization_id)
            .group_by(ProbationaryEmployee.status)
        )
    ).all()
    by_status = {status.value: count for status, count in status_rows}

    pending_interventions = (
        await db.execute(
            select(func.count())
            .select_from(TrainingPlan)
            .join(ProbationaryEmployee, TrainingPlan.employee_id == ProbationaryEmployee.id)
            .where(
                ProbationaryEmployee.organization_id == organization_id,
                TrainingPlan.status == TrainingStatusEnum.PENDING_APPROVAL,
            )
        )
    ).scalar_one()

    average_overall = (
        await db.execute(
            select(func.avg(MonthlySummary.overall_average))
            .join(ProbationaryEmployee, MonthlySummary.employee_id == ProbationaryEmployee.id)
            .where(ProbationaryEmployee.organization_id == organization_id)
        )
    ).scalar_one()

    return {
        "total_employees": total,
        "by_status": by_status,
        "pending_interventions": pending_interventions,
        "average_overall_score": (
            round(float(average_overall), 2) if average_overall is not None else None
        ),
    }


@router.get(
    "/reports/platform",
    summary="Platform account report (Admin only)",
)
async def reports_platform(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(admin_or_super_admin),
) -> dict:
    """Account totals and a per-company headcount across the platform.

    This is the IT-oversight report: it counts **accounts**, never probationary
    records or performance data (``AGENTS.md`` §2). A company is an
    ``organizations`` row, so a provisioned company with no accounts still
    appears, with zero accounts.
    """
    total_accounts, active_accounts, deactivated_accounts = (
        await db.execute(
            select(
                func.count(User.id),
                func.coalesce(
                    func.sum(case((User.is_active.is_(True), 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((User.is_active.is_(False), 1), else_=0)), 0
                ),
            )
        )
    ).one()

    total_companies = (
        await db.execute(select(func.count()).select_from(Organization))
    ).scalar_one()

    company_rows = (
        await db.execute(
            select(
                Organization.slug,
                Organization.name,
                func.count(User.id).label("accounts"),
                func.coalesce(
                    func.sum(case((User.role == UserRole.ADMIN, 1), else_=0)), 0
                ).label("admins"),
            )
            .select_from(Organization)
            .outerjoin(User, User.organization_id == Organization.slug)
            .group_by(Organization.slug, Organization.name)
            .order_by(func.count(User.id).desc(), Organization.name.asc())
        )
    ).all()

    return {
        "total_accounts": int(total_accounts),
        "active_accounts": int(active_accounts),
        "deactivated_accounts": int(deactivated_accounts),
        "total_companies": int(total_companies),
        "companies": [
            {
                "organization_id": slug,
                "organization_name": name,
                "accounts": int(accounts),
                "admins": int(admins),
            }
            for slug, name, accounts, admins in company_rows
        ],
    }


@router.get("/analytics", summary="Platform account analytics (Super Admin only)")
async def platform_analytics(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.SUPER_ADMIN)),
) -> dict:
    """Four aggregates over platform accounts, for the Super Admin.

    Platform-wide by owner decision: the Super Admin sits above the tenants,
    while a tenant Admin never reads another company's headcount. Only
    ``users`` and ``organizations`` are read — no employee or performance data
    (``AGENTS.md`` §2, ``ARCHITECTURE.md`` §6a-9). Each block is one aggregate
    query. ``by_role`` also carries ``super_admin`` so the roles sum to the
    platform account total.
    """
    counts_by_role = {
        role.value: int(count)
        for role, count in (
            await db.execute(
                select(User.role, func.count(User.id)).group_by(User.role)
            )
        ).all()
    }
    by_role = {
        role.value: counts_by_role.get(role.value, 0) for role in UserRole
    }

    active, deactivated = (
        await db.execute(
            select(
                func.coalesce(
                    func.sum(case((User.is_active.is_(True), 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((User.is_active.is_(False), 1), else_=0)), 0
                ),
            )
        )
    ).one()
    by_status = {"active": int(active), "deactivated": int(deactivated)}

    # The last ANALYTICS_MONTHS Manila calendar months, oldest first. One
    # SELECT sums a CASE per month, so no rows are grouped in Python and the
    # query stays dialect-agnostic (no date_trunc / strftime).
    month_starts: list[date] = []
    cursor = manila_today().replace(day=1)
    for _ in range(ANALYTICS_MONTHS):
        month_starts.append(cursor)
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    month_starts.reverse()

    month_columns = []
    for index, start in enumerate(month_starts):
        # A month start plus 32 days is always inside the next month.
        next_start = (start + timedelta(days=32)).replace(day=1)
        month_columns.append(
            func.coalesce(
                func.sum(
                    case(
                        (
                            (User.created_at >= manila_day_start_utc(start))
                            & (User.created_at < manila_day_start_utc(next_start)),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label(f"month_{index}")
        )
    month_values = (await db.execute(select(*month_columns))).one()
    by_month = [
        {"month": start.strftime("%Y-%m"), "accounts": int(month_values[index])}
        for index, start in enumerate(month_starts)
    ]

    company_rows = (
        await db.execute(
            select(
                Organization.slug,
                Organization.name,
                func.count(User.id).label("accounts"),
            )
            .select_from(Organization)
            .join(User, User.organization_id == Organization.slug)
            .group_by(Organization.slug, Organization.name)
            .order_by(func.count(User.id).desc(), Organization.name.asc())
            .limit(ANALYTICS_TOP_COMPANIES)
        )
    ).all()
    by_company = [
        {
            "organization_id": slug,
            "organization_name": name,
            "accounts": int(accounts),
        }
        for slug, name, accounts in company_rows
    ]

    return {
        "by_role": by_role,
        "by_status": by_status,
        "by_month": by_month,
        "by_company": by_company,
    }
