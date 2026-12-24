from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_access
from app.models import User, UserRole
from app.models.minute import Minute
from app.models.meeting import Meeting, MeetingPoint, MeetingInvitee, MeetingStatus, InviteeStatus
from app.schemas.meeting import (
    CreateMeetingRequest, MeetingResponse, RespondRequest,
    MeetingPointSchema, MeetingInviteeSchema,
)

router = APIRouter(prefix="/api/meetings", tags=["meetings"],
                   dependencies=[Depends(require_access("meetings"))])


def _free_meeting_id(db: Session) -> int | None:
    """Numéro à imposer à la nouvelle réunion, ou None (choix de la base).

    SQLite réattribue le numéro d'une réunion supprimée. Si un ancien PV y est
    encore rattaché, il apparaîtrait sur la nouvelle réunion.
    """
    last_minute = db.query(func.max(Minute.meeting_id)).scalar() or 0
    last_meeting = db.query(func.max(Meeting.id)).scalar() or 0
    return last_minute + 1 if last_minute > last_meeting else None


def _meeting_to_response(m: Meeting) -> dict:
    return {
        "id": m.id,
        "title": m.title,
        "date": m.date,
        "location": m.location,
        "status": m.status.value if m.status else "planned",
        "direction_invited": m.direction_invited,
        "created_by_name": m.created_by.full_name if m.created_by else None,
        "points": [
            {"description": p.description, "order": p.order}
            for p in (m.points or [])
        ],
        "invitees": [
            {
                "id": inv.id,
                "user_id": inv.user_id,
                "user_name": inv.user.full_name if inv.user else None,
                "status": inv.status.value if inv.status else "pending",
            }
            for inv in (m.invitees or [])
        ],
        "created_at": m.created_at,
    }


@router.get("", response_model=list[MeetingResponse])
def list_meetings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    meetings = (
        db.query(Meeting)
        .filter(Meeting.organization_id == current_user.organization_id)
        .order_by(Meeting.date.desc())
        .all()
    )
    return [_meeting_to_response(m) for m in meetings]


@router.post("", response_model=MeetingResponse, status_code=status.HTTP_201_CREATED)
def create_meeting(
    body: CreateMeetingRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Validation : direction invitée → J+5 ouvrables minimum
    if body.direction_invited:
        from datetime import datetime, timedelta
        now = datetime.now(body.date.tzinfo) if body.date.tzinfo else datetime.now()
        min_date = now + timedelta(days=7)  # 5 ouvrables ≈ 7 jours calendaires
        if body.date < min_date:
            raise HTTPException(status_code=400, detail="Avec la direction, la réunion doit être planifiée au moins 5 jours ouvrables à l'avance (J+7 calendaires minimum)")

    meeting = Meeting(
        id=_free_meeting_id(db),
        title=body.title,
        date=body.date,
        location=body.location,
        direction_invited=body.direction_invited,
        created_by_id=current_user.id,
        organization_id=current_user.organization_id,
    )
    db.add(meeting)
    db.flush()

    # Points
    for i, pt in enumerate(body.points):
        db.add(MeetingPoint(meeting_id=meeting.id, description=pt.description, order=pt.order or i))

    # Invitees
    invited_users = []
    for uid in body.invitee_ids:
        user = db.query(User).filter(User.id == uid, User.organization_id == current_user.organization_id).first()
        if user:
            db.add(MeetingInvitee(meeting_id=meeting.id, user_id=uid))
            invited_users.append(user)

    db.commit()
    db.refresh(meeting)

    # ── Déclencheur : convocations par email (si notifications actives) ──
    _queue_meeting_invites(db, request, background_tasks, meeting, invited_users)
    return _meeting_to_response(meeting)


def _queue_meeting_invites(
    db: Session, request: Request, background_tasks: BackgroundTasks,
    meeting: Meeting, invited_users: list[User],
) -> None:
    """Met en file les convocations (membres + direction) — silencieux si
    les notifications sont désactivées pour l'organisation."""
    from app.models.email import EmailConfig, EmailEventType, TransportMode
    from app.services.email_service import queue_email, send_ready_smtp

    cfg = db.query(EmailConfig).filter(EmailConfig.organization_id == meeting.organization_id).first()
    if cfg is None or not cfg.enabled:
        return
    base_url = str(request.base_url)
    agenda = ", ".join(p.description for p in (meeting.points or [])[:5])
    meeting_date = meeting.date
    if meeting_date.tzinfo:
        meeting_date = meeting_date.replace(tzinfo=None)

    ctx_base = {
        "base_url": base_url,
        "meeting_title": meeting.title,
        "meeting_date": f"{meeting_date:%d/%m/%Y}",
        "meeting_location": meeting.location or "",
        "agenda": agenda,
    }
    for user in invited_users:
        ctx = dict(ctx_base, recipient_name=user.full_name or user.email, meeting_id=meeting.id)
        queue_email(db, meeting.organization_id, EmailEventType.meeting_invite.value,
                    user.full_name, user.email, user.language or "fr", ctx)
    if meeting.direction_invited and cfg.direction_email:
        ctx = dict(ctx_base, recipient_name="Direction", meeting_id=meeting.id)
        queue_email(db, meeting.organization_id, EmailEventType.meeting_invite.value,
                    "Direction", cfg.direction_email, "fr", ctx)
    if cfg.transport_mode == TransportMode.smtp:
        background_tasks.add_task(send_ready_smtp, db, meeting.organization_id)


@router.get("/stats")
def meeting_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from datetime import datetime
    year_start = datetime(datetime.now().year, 1, 1)
    total = db.query(Meeting).filter(
        Meeting.organization_id == current_user.organization_id,
        Meeting.date >= year_start,
        Meeting.status != MeetingStatus.cancelled,
    ).count()
    with_direction = db.query(Meeting).filter(
        Meeting.organization_id == current_user.organization_id,
        Meeting.date >= year_start,
        Meeting.direction_invited == True,
        Meeting.status != MeetingStatus.cancelled,
    ).count()
    return {
        "total": total,
        "with_direction": with_direction,
        "min_required": 6,
        "min_with_direction": 3,
    }


@router.get("/{meeting_id}", response_model=MeetingResponse)
def get_meeting(
    meeting_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    meeting = (
        db.query(Meeting)
        .filter(Meeting.id == meeting_id, Meeting.organization_id == current_user.organization_id)
        .first()
    )
    if not meeting:
        raise HTTPException(status_code=404, detail="Réunion non trouvée")
    return _meeting_to_response(meeting)


@router.post("/{meeting_id}/respond")
def respond_meeting(
    meeting_id: int,
    body: RespondRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.status not in ("accepted", "declined"):
        raise HTTPException(status_code=400, detail="Statut invalide (accepted ou declined)")

    invitee = (
        db.query(MeetingInvitee)
        .filter(MeetingInvitee.meeting_id == meeting_id, MeetingInvitee.user_id == current_user.id)
        .first()
    )
    if not invitee:
        raise HTTPException(status_code=404, detail="Vous n'êtes pas invité à cette réunion")

    invitee.status = InviteeStatus(body.status)
    db.commit()
    return {"status": "ok"}


@router.get("/count/pending")
def pending_count(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = (
        db.query(MeetingInvitee)
        .join(Meeting)
        .filter(
            MeetingInvitee.user_id == current_user.id,
            MeetingInvitee.status == InviteeStatus.pending,
            Meeting.status == MeetingStatus.planned,
            Meeting.organization_id == current_user.organization_id,
        )
        .count()
    )
    return {"count": count}


@router.delete("/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_meeting(
    meeting_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    meeting = (
        db.query(Meeting)
        .filter(Meeting.id == meeting_id, Meeting.organization_id == current_user.organization_id)
        .first()
    )
    if not meeting:
        raise HTTPException(status_code=404)
    if current_user.role != UserRole.admin and meeting.created_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Seul l'admin ou le créateur peut supprimer")
    if db.query(Minute.id).filter(Minute.meeting_id == meeting.id).first():
        raise HTTPException(
            status_code=409,
            detail="Cette réunion a un PV : elle ne peut pas être supprimée. Vous pouvez l'annuler.",
        )
    db.delete(meeting)
    db.commit()
    return None
