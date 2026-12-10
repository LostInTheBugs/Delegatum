from datetime import datetime
import csv
import io

from fastapi import APIRouter, Depends, HTTPException, status, Query, Response
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.core.database import get_db
from app.core.deps import get_current_user, require_access
from app.models import Organization, User, TimeEntry
from app.models.time_entry import TimeEntry
from sqlalchemy.sql import func

router = APIRouter(prefix="/api/time", tags=["time"], dependencies=[Depends(require_access("time_tracking"))])

BUREAU_ROLES = {"president", "vice_president", "secretaire"}


def _is_bureau(user: User) -> bool:
    return user.role.value == "admin" or (
        user.delegue_role is not None and user.delegue_role.value in BUREAU_ROLES
    )


def monthly_credit_from_weekly(weekly: float | None, days_in_month: int) -> float | None:
    """Crédit collectif d'un mois = crédit hebdomadaire L.415-5 × (jours / 7), arrondi à 0,5 h."""
    if weekly is None:
        return None
    return round(weekly * days_in_month / 7 * 2) / 2


class CreateTimeEntryRequest(BaseModel):
    date: str  # ISO date
    hours: float
    description: str | None = None
    category: str = "administratif"


class TimeEntryResponse(BaseModel):
    id: int
    date: str
    hours: float
    description: str | None
    category: str
    created_at: str | None = None

    model_config = {"from_attributes": True}


class MonthlySummaryResponse(BaseModel):
    """Résumé mensuel des heures de délégation (Art. L.415-5).

    Le crédit légal est une enveloppe COLLECTIVE de la délégation, exprimée
    par semaine (Organization.weekly_credit_hours) et non un forfait par
    délégué. Le crédit du mois est donc ce crédit hebdomadaire × le nombre
    de semaines du mois, comparé aux heures de toute la délégation.
    credit_hours = None : délégués libérés (≥ 250 salariés), pas de crédit.
    """
    month: str
    total_hours: float  # heures saisies par l'utilisateur ce mois
    delegation_hours: float  # heures saisies par toute la délégation ce mois
    weekly_credit_hours: float | None
    credit_hours: float | None  # crédit collectif du mois (L.415-5)
    remaining: float | None  # crédit collectif restant


def _entry_to_response(e: TimeEntry) -> dict:
    return {
        "id": e.id,
        "date": e.date.isoformat() if e.date else "",
        "hours": e.hours,
        "description": e.description,
        "category": e.category,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


@router.get("", response_model=list[TimeEntryResponse])
def list_entries(
    month: str | None = Query(None, description="YYYY-MM"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(TimeEntry).filter(TimeEntry.user_id == current_user.id).order_by(TimeEntry.date.desc())
    if month:
        try:
            y, m = month.split("-")
            start = datetime(int(y), int(m), 1)
            if int(m) == 12:
                end = datetime(int(y) + 1, 1, 1)
            else:
                end = datetime(int(y), int(m) + 1, 1)
            q = q.filter(TimeEntry.date >= start, TimeEntry.date < end)
        except (ValueError, IndexError):
            pass
    entries = q.all()
    return [_entry_to_response(e) for e in entries]


@router.get("/export")
def export_csv(
    month: str | None = Query(None, description="YYYY-MM"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export CSV des heures — membre : ses heures ; bureau/admin : toute la délégation."""
    q = db.query(TimeEntry).order_by(TimeEntry.date.asc())
    if _is_bureau(current_user):
        q = q.filter(TimeEntry.user_id.in_(
            db.query(User.id).filter(User.organization_id == current_user.organization_id)
        ))
    else:
        q = q.filter(TimeEntry.user_id == current_user.id)

    if month:
        try:
            y, m = month.split("-")
            start = datetime(int(y), int(m), 1)
            end = datetime(int(y) + 1, 1, 1) if int(m) == 12 else datetime(int(y), int(m) + 1, 1)
            q = q.filter(TimeEntry.date >= start, TimeEntry.date < end)
        except (ValueError, IndexError):
            raise HTTPException(status_code=422, detail="Format de mois attendu : YYYY-MM")

    entries = q.all()
    is_global = _is_bureau(current_user)

    buf = io.StringIO()
    writer = csv.writer(buf)
    if is_global:
        writer.writerow(["Member", "Email", "Date", "Hours", "Category", "Description"])
        for e in entries:
            name = f"{e.user.first_name} {e.user.last_name}" if e.user else ""
            email = e.user.email if e.user else ""
            writer.writerow([
                name, email,
                e.date.date().isoformat() if e.date else "",
                e.hours, e.category, e.description or "",
            ])
    else:
        writer.writerow(["Date", "Hours", "Category", "Description"])
        for e in entries:
            writer.writerow([
                e.date.date().isoformat() if e.date else "",
                e.hours, e.category, e.description or "",
            ])

    filename = f"hours_{month or 'all'}_{'delegation' if is_global else 'mine'}.csv"
    return Response(
        content="\ufeff" + buf.getvalue(),  # BOM UTF-8 pour Excel
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("", response_model=TimeEntryResponse, status_code=status.HTTP_201_CREATED)
def create_entry(
    body: CreateTimeEntryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.hours <= 0 or body.hours > 24:
        raise HTTPException(status_code=400, detail="Heures invalides (0-24)")
    try:
        dt = datetime.fromisoformat(body.date)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Date invalide")

    entry = TimeEntry(
        user_id=current_user.id,
        date=dt,
        hours=body.hours,
        description=body.description,
        category=body.category,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return _entry_to_response(entry)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entry = db.query(TimeEntry).filter(TimeEntry.id == entry_id, TimeEntry.user_id == current_user.id).first()
    if not entry:
        raise HTTPException(status_code=404)
    db.delete(entry)
    db.commit()
    return None


@router.get("/summary", response_model=MonthlySummaryResponse)
def monthly_summary(
    month: str | None = Query(None, description="YYYY-MM (default: current month)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not month:
        now = datetime.now()
        month = now.strftime("%Y-%m")
    y, m = month.split("-")
    start = datetime(int(y), int(m), 1)
    if int(m) == 12:
        end = datetime(int(y) + 1, 1, 1)
    else:
        end = datetime(int(y), int(m) + 1, 1)

    total = db.query(TimeEntry).filter(
        TimeEntry.user_id == current_user.id,
        TimeEntry.date >= start,
        TimeEntry.date < end,
    ).with_entities(func.sum(TimeEntry.hours)).scalar() or 0.0

    delegation_total = db.query(TimeEntry).join(User, TimeEntry.user_id == User.id).filter(
        User.organization_id == current_user.organization_id,
        TimeEntry.date >= start,
        TimeEntry.date < end,
    ).with_entities(func.sum(TimeEntry.hours)).scalar() or 0.0

    org = db.get(Organization, current_user.organization_id)
    weekly = org.weekly_credit_hours if org else None
    credit = monthly_credit_from_weekly(weekly, (end - start).days)
    return {
        "month": month,
        "total_hours": round(total, 1),
        "delegation_hours": round(delegation_total, 1),
        "weekly_credit_hours": weekly,
        "credit_hours": credit,
        "remaining": round(credit - delegation_total, 1) if credit is not None else None,
    }
