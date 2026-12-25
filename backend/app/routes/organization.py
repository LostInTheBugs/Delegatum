from datetime import datetime, timedelta, timezone
import base64
import json
import re

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session
from sqlalchemy import or_

from app.core.database import get_db
from app.core.deps import get_current_user, require_access
from app.core.mfa_backup import reset_mfa
from app.core.permissions import effective_level, role_keys, vault_eligible
from app.core.security import (
    hash_password, create_access_token,
    generate_invitation_code, hash_invitation_code, hash_invitation_code_batch,
    verify_invitation_code,
    normalize_invitation_code, normalize_email,
)
from app.core.captcha import validate_captcha
from app.core.ratelimit import check_rate_limit, client_ip
from app.models import User, UserRole, Organization, Invitation, DelegueStatus, DelegueRole, AccountType
from app.core.vault_version import lock_vault, require_current_dek
from app.models.vault_key import VaultKey
from app.schemas.auth import (
    RegisterRequest,
    CreateOrganizationRequest,
    CreateInvitationRequest,
    UpdateOrganizationRequest,
    TokenResponse,
    DashboardResponse,
    InvitationResponse,
    CreateInvitationResponse,
    OrganizationResponse,
    UserResponse,
    BatchInviteItem,
    BatchInviteRequest,
    BatchInviteResponse,
    UpdateMemberAccessRequest,
)

router = APIRouter(prefix="/api", tags=["organization"])


def _make_slug(name: str) -> str:
    s = name.lower().strip()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[-\s]+", "-", s)
    return s.strip("-") or "org"


def _invitation_to_response(inv: Invitation) -> dict:
    return {
        "id": inv.id,
        "email": inv.email,
        "first_name": inv.first_name,
        "last_name": inv.last_name,
        "delegue_status": inv.delegue_status.value if inv.delegue_status else "titulaire",
        "delegue_role": inv.delegue_role.value if inv.delegue_role else "membre",
        "is_delegue_securite_sante": inv.is_delegue_securite_sante,
        "is_delegue_egalite": inv.is_delegue_egalite,
        "is_used": inv.is_used,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
        "organization_name": inv.organization.name if inv.organization else None,
        "account_type": inv.account_type.value if inv.account_type else "delegation",
        "access_expires_at": inv.access_expires_at.isoformat() if inv.access_expires_at else None,
    }


def _is_removed_member(user: User, org_id: int) -> bool:
    """Compte retiré de cette organisation : une nouvelle invitation le réactive."""
    return user.organization_id == org_id and not user.is_active


def _cancel_pending_invitations(db: Session, org_id: int, email: str) -> None:
    """Annule les invitations en attente d'un membre retiré : un ancien code
    ne doit pas lui permettre de revenir de lui-même."""
    pending = db.query(Invitation).filter(
        Invitation.organization_id == org_id,
        Invitation.email == normalize_email(email),
        Invitation.is_used == False,  # noqa: E712
    ).all()
    for invitation in pending:
        invitation.is_used = True
        db.query(VaultKey).filter(VaultKey.invitation_id == invitation.id).delete(synchronize_session=False)


def _active_admin_count(db: Session, org_id: int) -> int:
    return db.query(User).filter(
        User.organization_id == org_id,
        User.role == UserRole.admin,
        User.is_active == True,  # noqa: E712
    ).count()


EXTERIOR_ACCOUNT_TYPES = frozenset({"salarie_designe", "rh", "itm", "police"})


def _is_exterior_account(account_type: str) -> bool:
    return account_type != "delegation"


def _can_manage_external(current_user) -> bool:
    """True si le user est admin, président ou DSS."""
    if current_user.role.value == "admin":
        return True
    keys = role_keys(current_user)
    return "president" in keys or "dss" in keys


def _validate_external_invitation(body) -> None:
    """Vérifications propres aux comptes extérieurs :
    - forcer delegue_status=employe, delegue_role=membre
    - refuser is_delegue_securite_sante / is_delegue_egalite à vrai
    - refuser vault_envelope
    - access_expires_at (si donné) doit être dans le futur
    """
    if body.is_delegue_securite_sante:
        raise HTTPException(status_code=400, detail="Les comptes extérieurs ne peuvent pas être DSS")
    if body.is_delegue_egalite:
        raise HTTPException(status_code=400, detail="Les comptes extérieurs ne peuvent pas être délégués à l'égalité")
    if body.vault_envelope:
        raise HTTPException(status_code=400, detail="Les comptes extérieurs ne peuvent pas accéder au coffre")
    if body.access_expires_at:
        expires = datetime.fromisoformat(body.access_expires_at)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if expires <= now:
            raise HTTPException(status_code=400, detail="La date d'expiration doit être dans le futur")


def _build_external_invitation(
    db: Session, current_user: User,
    email: str, first_name: str, last_name: str,
    account_type: str,
    access_expires_at: datetime | None = None,
    hash_fn=hash_invitation_code,
) -> tuple[Invitation, str]:
    """Build invitation for an external account — forces employe/membre."""
    plaintext_code = generate_invitation_code()
    code_hash = hash_fn(plaintext_code)
    invitation = Invitation(
        code_hash=code_hash,
        email=normalize_email(email),
        first_name=first_name,
        last_name=last_name,
        delegue_status=DelegueStatus.employe,
        delegue_role=DelegueRole.membre,
        is_delegue_securite_sante=False,
        is_delegue_egalite=False,
        created_by_id=current_user.id,
        organization_id=current_user.organization_id,
        expires_at=datetime.now() + timedelta(days=30),
        account_type=AccountType(account_type),
        access_expires_at=access_expires_at,
    )
    db.add(invitation)
    return invitation, plaintext_code


@router.post("/organizations", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def create_organization(body: CreateOrganizationRequest, request: Request, db: Session = Depends(get_db)):
    # Anti-spam : 5 créations / 1h / IP
    check_rate_limit(f"org:{client_ip(request)}", 5, 3600)
    # CAPTCHA
    if not validate_captcha(body.captcha_id, body.captcha_answer):
        raise HTTPException(status_code=400, detail="CAPTCHA invalide")

    if body.employee_count < 15:
        raise HTTPException(status_code=400, detail="L'effectif minimum est de 15 salariés")
    if db.query(User).filter(User.email == normalize_email(body.admin_email)).first():
        raise HTTPException(status_code=409, detail="Cet email existe déjà")

    base_slug = _make_slug(body.organization_name)
    slug = base_slug
    counter = 1
    while db.query(Organization).filter(Organization.slug == slug).first():
        slug = f"{base_slug}-{counter}"
        counter += 1

    org = Organization(
        name=body.organization_name, slug=slug,
        company_name=body.company_name, employee_count=body.employee_count, country="LU",
    )
    db.add(org)
    db.flush()

    # ── Profil délégué : le créateur EST le délégué ─────────────────
    # En profil délégué, pas de « président » : le créateur est le
    # délégué (rôle=membre) + admin. `admin_delegue_role` est ignoré.

    from app.core.config import get_settings
    from app.core.modules import instance_domains, _parse_profile

    instance_profile = _parse_profile(get_settings().instance_profile)
    parsed = set(instance_profile.split(","))

    # ── Calculer les attributs du délégué avant construction ─────────
    if "sst" in parsed and "egalite" in parsed:
        # Profil combiné : admin_domain obligatoire
        domain = body.admin_domain or "securite_sante"
        allowed_domains = instance_domains()
        if domain not in allowed_domains:
            raise HTTPException(
                status_code=400,
                detail=f"admin_domain inconnu pour ce profil : {domain} (attendu un des domaines : {', '.join(sorted(allowed_domains))})",
            )
        delegue_role = "membre"
        is_dss = domain == "securite_sante"
        is_deg = domain == "egalite"
    elif "sst" in parsed:
        delegue_role = "membre"
        is_dss = True
        is_deg = False
        if body.admin_domain:
            raise HTTPException(status_code=400, detail="admin_domain interdit pour le profil sst")
    elif "egalite" in parsed:
        delegue_role = "membre"
        is_dss = False
        is_deg = True
        if body.admin_domain:
            raise HTTPException(status_code=400, detail="admin_domain interdit pour le profil egalite")
    else:
        # Profil dp : admin_delegue_role respecté
        delegue_role = body.admin_delegue_role
        is_dss = False
        is_deg = False
        if body.admin_domain:
            raise HTTPException(status_code=400, detail="admin_domain interdit pour le profil dp")

    # ── Crée l'utilisateur admin ─────────────────────────────────────
    admin = User(
        email=normalize_email(body.admin_email),
        password_hash=hash_password(body.admin_password),
        first_name=body.admin_first_name,
        last_name=body.admin_last_name,
        delegue_status=DelegueStatus(body.admin_delegue_status),
        delegue_role=DelegueRole(delegue_role),
        role=UserRole.admin,
        organization_id=org.id,
        is_delegue_securite_sante=is_dss,
        is_delegue_egalite=is_deg,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    token = create_access_token(data={"sub": str(admin.id), "org_id": org.id, "typ": "access", "ver": admin.token_version or 0})
    return TokenResponse(access_token=token)


@router.post("/join", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def join_organization(body: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    # Anti brute-force : 10 tentatives / 15 min / IP
    check_rate_limit(f"join:{client_ip(request)}", 10, 900)
    # CAPTCHA
    if not validate_captcha(body.captcha_id, body.captcha_answer):
        raise HTTPException(status_code=400, detail="CAPTCHA invalide")

    # The invitation code is hashed with Argon2id — we cannot do an equality
    # lookup. Instead, iterate over all unused invitations for this email, and
    # verify the hash one by one. This is acceptable: invitation tables are small
    # (tens of rows per org), and Argon2id verification is engineered to be
    # moderately expensive (memory-hard) to resist brute-forcing.
    normalized_email = normalize_email(body.email)
    candidates = (
        db.query(Invitation)
        .filter(
            Invitation.is_used == False,
            Invitation.email == normalized_email,
            # Expiration : 30 jours après création (NULL = anciennes, jamais expirées)
            or_(Invitation.expires_at.is_(None), Invitation.expires_at > datetime.now()),
        )
        .all()
    )

    invitation = None
    for inv in candidates:
        if verify_invitation_code(body.invitation_code, inv.code_hash):
            invitation = inv
            break

    if not invitation:
        raise HTTPException(status_code=400, detail="Code d'invitation invalide, expiré ou déjà utilisé")
    user = db.query(User).filter(User.email == normalized_email).first()
    if user is not None and not _is_removed_member(user, invitation.organization_id):
        raise HTTPException(status_code=409, detail="Cet email existe déjà")

    if user is None:
        user = User(email=normalized_email, organization_id=invitation.organization_id)
        db.add(user)
    else:
        # Retour d'un membre retiré : même compte, donc même historique, mais
        # rien des anciens accès (sessions, MFA, rôle d'administrateur).
        reset_mfa(user, db)
        user.is_active = True
        if body.vault_envelope:
            db.query(VaultKey).filter(VaultKey.user_id == user.id).delete(synchronize_session=False)
        # Sinon sa clé du coffre reste : ce peut être la dernière de
        # l'organisation, et seul l'ancien mot de passe du coffre l'ouvre.
    user.password_hash = hash_password(body.password)
    user.first_name = body.first_name
    user.last_name = body.last_name
    user.role = UserRole.member
    user.delegue_status = invitation.delegue_status
    user.delegue_role = invitation.delegue_role
    user.is_delegue_securite_sante = invitation.is_delegue_securite_sante
    user.is_delegue_egalite = invitation.is_delegue_egalite
    user.account_type = invitation.account_type
    user.access_expires_at = invitation.access_expires_at
    db.flush()  # get user.id before commit

    # Vault envelope exchange: if the org has a vault and the client sent a
    # re-wrapped envelope, delete the old invitation-key envelope and store
    # the user's envelope.
    if body.vault_envelope:
        _handle_join_vault_envelope(db, body.vault_envelope, invitation, user)

    invitation.is_used = True
    invitation.used_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)

    token = create_access_token(data={"sub": str(user.id), "org_id": user.organization_id, "typ": "access", "ver": user.token_version or 0})
    return TokenResponse(access_token=token)


@router.post("/invitations", response_model=CreateInvitationResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_access("members"))])
def create_invitation(
    body: CreateInvitationRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    is_ext = _is_exterior_account(body.account_type)

    if current_user.role == UserRole.admin:
        # Admin : toutes les règles existantes s'appliquent
        from app.core.modules import instance_domains
        domains = instance_domains()
        if body.is_delegue_securite_sante and "securite_sante" not in domains:
            raise HTTPException(status_code=400, detail="La désignation sécurité-santé est hors profil d'instance")
        if body.is_delegue_egalite and "egalite" not in domains:
            raise HTTPException(status_code=400, detail="La désignation égalité est hors profil d'instance")
        _validate_invitation_fields(body.delegue_status, body.delegue_role,
                                    body.is_delegue_securite_sante, body.is_delegue_egalite)
        if is_ext:
            _validate_external_invitation(body)
            invitation, plaintext_code = _build_external_invitation(
                db, current_user, body.email, body.first_name, body.last_name,
                body.account_type,
                datetime.fromisoformat(body.access_expires_at) if body.access_expires_at else None,
            )
        else:
            invitation, plaintext_code = _build_invitation(
                db, current_user, body.email, body.first_name, body.last_name,
                body.delegue_status, body.delegue_role,
                body.is_delegue_securite_sante, body.is_delegue_egalite,
                body.account_type,
                datetime.fromisoformat(body.access_expires_at) if body.access_expires_at else None,
                hash_fn=hash_invitation_code,
            )
    else:
        # Non-admin : président ou DSS uniquement pour comptes extérieurs
        if not _can_manage_external(current_user):
            raise HTTPException(status_code=403, detail="Seuls l'administrateur, le président et le délégué sécurité-santé peuvent créer des accès extérieurs")
        if not is_ext:
            raise HTTPException(status_code=403, detail="Seuls les comptes extérieurs (RH, ITM, police, salarié désigné) sont autorisés")
        if body.account_type not in EXTERIOR_ACCOUNT_TYPES:
            raise HTTPException(status_code=400, detail=f"account_type invalide pour un accès extérieur : {body.account_type}")
        _validate_external_invitation(body)
        invitation, plaintext_code = _build_external_invitation(
            db, current_user, body.email, body.first_name, body.last_name,
            body.account_type,
            datetime.fromisoformat(body.access_expires_at) if body.access_expires_at else None,
        )

    db.flush()  # get invitation.id

    if not is_ext:
        # Vault invitation envelope (uniquement pour comptes internes)
        if body.vault_envelope:
            _store_invitation_vault_envelope(
                db, body.vault_envelope, invitation, current_user
            )

    db.commit()
    db.refresh(invitation)

    # ── Déclencheur : email d'invitation avec le code (une seule fois) ──
    _queue_invite_email(db, request, background_tasks, invitation, plaintext_code)

    result = dict(_invitation_to_response(invitation))
    result["code"] = plaintext_code  # ONE-TIME only
    return result


def _validate_invitation_fields(
    delegue_status: str, delegue_role: str,
    is_delegue_securite_sante: bool, is_delegue_egalite: bool,
) -> None:
    """Règles légales communes (invitation simple ET invitation en masse).

    Depuis le chantier « invitation en masse » (2026-08-19), un salarié
    non-élu (delegue_status=employe) PEUT être invité sans désignation
    sécurité/santé : ce sont les comptes « employés » (répondre aux enquêtes,
    consulter les informations de la délégation). Les règles conservées :
    égalité → élu ; non-élu → pas de fonction au bureau.
    """
    valid_statuses = [s.value for s in DelegueStatus]
    if delegue_status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Statut invalide : {', '.join(valid_statuses)}")

    valid_roles = [r.value for r in DelegueRole]
    if delegue_role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Rôle invalide : {', '.join(valid_roles)}")

    # Règle : égalité → doit être un élu (titulaire ou suppléant)
    if is_delegue_egalite and delegue_status == DelegueStatus.employe.value:
        raise HTTPException(status_code=400, detail="Le délégué à l'égalité doit être titulaire ou suppléant")

    # Règle : employé (non-élu) → pas de fonction au bureau
    if delegue_status == DelegueStatus.employe.value and delegue_role != DelegueRole.membre.value:
        raise HTTPException(status_code=400, detail="Un salarié non-élu n'a pas de fonction au bureau")


def _build_invitation(
    db: Session, current_user: User,
    email: str, first_name: str, last_name: str,
    delegue_status: str, delegue_role: str,
    is_delegue_securite_sante: bool, is_delegue_egalite: bool,
    account_type: str = "delegation",
    access_expires_at: datetime | None = None,
    hash_fn=hash_invitation_code,
) -> tuple[Invitation, str]:
    """Create the Invitation row + plaintext code (shown once).

    `hash_fn` lets the batch endpoint use the lighter Argon2id params —
    the code entropy (~130 bits) makes brute force infeasible either way.
    """
    plaintext_code = generate_invitation_code()
    code_hash = hash_fn(plaintext_code)

    invitation = Invitation(
        code_hash=code_hash,
        email=normalize_email(email),
        first_name=first_name,
        last_name=last_name,
        delegue_status=DelegueStatus(delegue_status),
        delegue_role=DelegueRole(delegue_role),
        is_delegue_securite_sante=is_delegue_securite_sante,
        is_delegue_egalite=is_delegue_egalite,
        created_by_id=current_user.id,
        organization_id=current_user.organization_id,
        expires_at=datetime.now() + timedelta(days=30),
        account_type=AccountType(account_type),
        access_expires_at=access_expires_at,
    )
    db.add(invitation)
    return invitation, plaintext_code


@router.post("/invitations/batch", response_model=BatchInviteResponse, dependencies=[Depends(require_access("members"))])
def create_invitations_batch(
    body: BatchInviteRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Invitation en masse (admin) : chaque ligne est validée séparément —
    une ligne invalide ne fait jamais échouer le lot. Les invités en masse
    sont des salariés non-élus (delegue_status=employe, rôle membre) —
    ils pourront rejoindre avec leur code et répondre aux enquêtes.

    Les enveloppes de coffre (vault) ne sont PAS attachées : l'accès au
    coffre des PV reste réservé aux invitations individuelles (bureau).
    """
    if current_user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")

    results: list[dict] = []
    created = skipped = failed = 0
    seen_emails: set[str] = set()
    now = datetime.now()

    for raw in body.invitations:
        try:
            item = BatchInviteItem.model_validate(raw)
        except ValidationError:
            email_raw = str(raw.get("email", "")).strip() if isinstance(raw, dict) else ""
            results.append({
                "email": email_raw or "(ligne invalide)",
                "status": "invalid",
                "message": "Format invalide : il faut email, prénom et nom (une ligne par personne, séparés par des points-virgules)",
            })
            failed += 1
            continue

        email = normalize_email(item.email)
        first_name = item.first_name.strip()
        last_name = item.last_name.strip()

        # Doublon dans le même lot
        if email in seen_emails:
            results.append({"email": email, "status": "duplicate", "message": "Doublon dans le lot"})
            skipped += 1
            continue
        seen_emails.add(email)

        # Compte existant (email unique globalement — déjà membre d'une org)
        # Un membre retiré de cette organisation peut être réinvité.
        existing = db.query(User).filter(User.email == email).first()
        if existing is not None and not _is_removed_member(existing, current_user.organization_id):
            results.append({"email": email, "status": "duplicate", "message": "Un compte existe déjà avec cet email"})
            skipped += 1
            continue

        # Invitation en attente pour ce même email (même org)
        pending = db.query(Invitation).filter(
            Invitation.organization_id == current_user.organization_id,
            Invitation.email == email,
            Invitation.is_used == False,  # noqa: E712
        ).first()
        if pending is not None and (pending.expires_at is None or pending.expires_at > now):
            results.append({"email": email, "status": "duplicate", "message": "Invitation déjà envoyée pour cet email"})
            skipped += 1
            continue

        # Invitation en masse : compte de délégation toujours, salariés non-élus
        invitation, plaintext_code = _build_invitation(
            db, current_user, email, first_name, last_name,
            DelegueStatus.employe.value, DelegueRole.membre.value,
            False, False,
            "delegation",
            hash_fn=hash_invitation_code_batch,
        )
        db.flush()  # get invitation.id
        _queue_invite_email(db, request, background_tasks, invitation, plaintext_code)

        inv_dict = dict(_invitation_to_response(invitation))
        inv_dict["code"] = plaintext_code  # ONE-TIME only
        results.append({
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "status": "created",
            "invitation": inv_dict,
        })
        created += 1

    db.commit()
    return {"results": results, "created": created, "skipped": skipped, "failed": failed}


@router.delete("/organization/members/{user_id}", dependencies=[Depends(require_access("members"))])
def remove_member(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retirer un membre (admin) — suppression DOUCE : is_active=False.

    Le compte reste en base (les références historiques — PV, heures,
    réunions — restent valides), mais le login et l'API sont bloqués et le
    membre disparaît des listes. C'est le pattern is_active déjà en place.
    Une nouvelle invitation à la même adresse réactive le compte.

    Le président et le délégué sécurité-santé peuvent aussi retirer un
    compte extérieur (ex: ITM, RH, police).
    """
    is_admin = current_user.role == UserRole.admin

    target = db.query(User).filter(
        User.id == user_id,
        User.organization_id == current_user.organization_id,
    ).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Membre introuvable")
    if target.id == current_user.id:
        raise HTTPException(status_code=400, detail="Impossible de retirer votre propre compte")
    if not target.is_active:
        return {"id": target.id, "removed": False}

    # Non-admin (président/DSS) : autorisé uniquement pour un compte extérieur
    if not is_admin:
        if not _can_manage_external(current_user):
            raise HTTPException(status_code=403, detail="Réservé à l'administrateur, au président ou au délégué sécurité-santé")
        if target.account_type == AccountType.delegation:
            raise HTTPException(status_code=403, detail="Seul l'administrateur peut gérer un compte interne")

    # Garde défensive : ne jamais laisser l'org sans administrateur
    if target.role == UserRole.admin:
        if _active_admin_count(db, current_user.organization_id) <= 1:
            raise HTTPException(status_code=400, detail="Impossible de retirer le dernier administrateur de l'organisation")

    target.is_active = False
    # Révocation immédiate de tous les jetons du membre retiré (T9) :
    # sans ça, un jeton déjà émis restait valable jusqu'à expiration (24 h).
    target.token_version = (target.token_version or 0) + 1
    _cancel_pending_invitations(db, target.organization_id, target.email)
    db.commit()
    return {"id": target.id, "removed": True}


@router.put("/organization/members/{user_id}/access", dependencies=[Depends(require_access("members"))])
def update_member_access(
    user_id: int,
    body: UpdateMemberAccessRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Modifier ou supprimer la date d'expiration d'un accès extérieur.

    Admin, président ou DSS : modifie access_expires_at d'un membre.
    Date passée = révocation immédiate ; None = accès permanent ;
    date future = nouvelle date d'expiration.
    """
    is_admin = current_user.role == UserRole.admin

    target = db.query(User).filter(
        User.id == user_id,
        User.organization_id == current_user.organization_id,
    ).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Membre introuvable")

    # Non-admin (président/DSS) : autorisé uniquement pour un compte extérieur
    if not is_admin:
        if not _can_manage_external(current_user):
            raise HTTPException(status_code=403, detail="Réservé à l'administrateur, au président ou au délégué sécurité-santé")
        if target.account_type == AccountType.delegation:
            raise HTTPException(status_code=403, detail="Seul l'administrateur peut gérer un compte interne")

    # Date fournie : vérifier qu'elle est dans le futur (sauf None ou date passée = révocation)
    if body.access_expires_at is not None:
        expires = datetime.fromisoformat(body.access_expires_at)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        # Date dans le passé = révocation immédiate (ok)
        # Date dans le futur = nouvelle expiration (ok)

    target.access_expires_at = datetime.fromisoformat(body.access_expires_at) if body.access_expires_at else None
    # Si la nouvelle date est dans le passé, révoquer immédiatement (token_version seulement — l'expiration gère déjà le blocage)
    if target.access_expires_at is not None:
        if target.access_expires_at <= datetime.now(timezone.utc):
            target.token_version = (target.token_version or 0) + 1
    db.commit()
    db.refresh(target)
    return {
        "id": target.id,
        "email": target.email,
        "access_expires_at": target.access_expires_at.isoformat() if target.access_expires_at else None,
        "is_active": target.is_active,
    }


def _queue_invite_email(
    db: Session, request: Request, background_tasks: BackgroundTasks,
    invitation: Invitation, plaintext_code: str,
) -> None:
    """Email d'invitation avec le code — silencieux si notifications désactivées."""
    from app.models.email import EmailConfig, EmailEventType, TransportMode
    from app.services.email_service import queue_email, send_ready_smtp

    cfg = db.query(EmailConfig).filter(EmailConfig.organization_id == invitation.organization_id).first()
    if cfg is None or not cfg.enabled:
        return
    recipient_name = f"{invitation.first_name} {invitation.last_name}".strip()
    ctx = {
        "base_url": str(request.base_url),
        "recipient_name": recipient_name,
        "invite_code": plaintext_code,
    }
    queue_email(db, invitation.organization_id, EmailEventType.member_invite.value,
                recipient_name, invitation.email, "fr", ctx)
    if cfg.transport_mode == TransportMode.smtp:
        background_tasks.add_task(send_ready_smtp, db, invitation.organization_id)


@router.put("/organization", response_model=OrganizationResponse, dependencies=[Depends(require_access("members"))])
def update_organization(
    body: UpdateOrganizationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    if current_user.account_type and current_user.account_type != AccountType.delegation:
        raise HTTPException(status_code=403, detail="Réservé aux comptes de délégation")

    org = current_user.organization
    if body.name is not None:
        org.name = body.name
        org.slug = _make_slug(body.name)
        counter = 1
        base = org.slug
        while db.query(Organization).filter(Organization.slug == org.slug, Organization.id != org.id).first():
            org.slug = f"{base}-{counter}"
            counter += 1
    if body.company_name is not None:
        org.company_name = body.company_name
    if body.employee_count is not None:
        if body.employee_count < 15:
            raise HTTPException(status_code=400, detail="L'effectif minimum est de 15 salariés")
        org.employee_count = body.employee_count
    if body.mandate_end_date is not None:
        from datetime import datetime
        org.mandate_end_date = datetime.fromisoformat(body.mandate_end_date.replace("Z", "+00:00"))
    # Coordonnées de contact DP (page contact) — vides = champ effacé
    if body.contact_email is not None:
        org.contact_email = body.contact_email.strip() or None
    if body.contact_phone is not None:
        org.contact_phone = body.contact_phone.strip() or None
    if body.contact_hours is not None:
        org.contact_hours = body.contact_hours.strip() or None

    db.commit()
    db.refresh(org)
    return OrganizationResponse.model_validate(org)


@router.get("/dashboard", response_model=DashboardResponse)
def get_dashboard(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.core.modules import ALL_MODULES, enabled_modules_of
    from app.core.mfa_policy import mfa_setup_required

    user = UserResponse.model_validate(current_user)
    user.mfa_setup_required = mfa_setup_required(current_user)
    organization = OrganizationResponse.model_validate(current_user.organization)
    # L'interface n'affiche que les modules listés ici : on retire ceux que
    # cette personne ne peut pas ouvrir. Liste vide = « tous » côté interface,
    # d'où la valeur "none" quand rien n'est accessible.
    active = enabled_modules_of(current_user.organization.enabled_modules)
    organization.enabled_modules = [
        m for m in ALL_MODULES if m in active and effective_level(current_user, m, db) != "none"
    ] or ["none"]
    return DashboardResponse(user=user, organization=organization)


# ── Modules activables / désactivables (personnalisation) ────────────

class ModulesUpdate(BaseModel):
    modules: list[str] = []


@router.get("/organization/modules")
def get_modules(current_user: User = Depends(get_current_user)):
    """Liste des modules actifs et disponibles pour l'organisation (tout membre)."""
    from app.core.modules import ALL_MODULES, enabled_modules_of, instance_modules, instance_domains
    from app.core.config import get_settings
    active = enabled_modules_of(current_user.organization.enabled_modules)
    settings = get_settings()
    return {
        "modules": [m for m in ALL_MODULES if m in active],
        "available": list(instance_modules()),
        "profile": settings.instance_profile,
        "domains": list(instance_domains()),
    }


@router.put("/organization/modules", response_model=OrganizationResponse, dependencies=[Depends(require_access("members"))])
def update_modules(
    body: ModulesUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Active/désactive les modules (admin). Modules inconnus → 422.
    Modules hors profil d'instance → 400."""
    from app.core.modules import ALL_MODULES, instance_modules
    if current_user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    if current_user.account_type and current_user.account_type != AccountType.delegation:
        raise HTTPException(status_code=403, detail="Réservé aux comptes de délégation")
    unknown = [m for m in body.modules if m not in ALL_MODULES]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Modules inconnus : {', '.join(unknown)}")
    avail = instance_modules()
    forbidden = [m for m in body.modules if m not in avail]
    if forbidden:
        raise HTTPException(
            status_code=400,
            detail=f"Module{'s' if len(forbidden)>1 else ''} non disponible{'s' if len(forbidden)>1 else ''} pour ce profil d'instance : {', '.join(forbidden)}",
        )
    org = current_user.organization
    org.enabled_modules = json.dumps(body.modules)
    db.commit()
    db.refresh(org)
    return OrganizationResponse.model_validate(org)


# ── Logo de l'entreprise (login + pages) ─────────────────────────────

MAX_LOGO_BYTES = 512 * 1024  # 512 Ko (data URL base64)


class LogoUpdate(BaseModel):
    logo_data: str  # data URL : "data:image/png;base64,..."


@router.put("/organization/logo", response_model=OrganizationResponse, dependencies=[Depends(require_access("members"))])
def update_logo(
    body: LogoUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Enregistre le logo de l'entreprise (admin). Data URL ≤ 512 Ko."""
    if current_user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    if current_user.account_type and current_user.account_type != AccountType.delegation:
        raise HTTPException(status_code=403, detail="Réservé aux comptes de délégation")
    data = body.logo_data.strip()
    if not data.startswith("data:image/"):
        raise HTTPException(status_code=422, detail="Format invalide : data URL d'image attendue (data:image/png;base64,...)")
    if len(data) > MAX_LOGO_BYTES:
        raise HTTPException(status_code=422, detail="Logo trop volumineux (max 512 Ko)")
    org = current_user.organization
    org.logo_data = data
    db.commit()
    db.refresh(org)
    return OrganizationResponse.model_validate(org)


@router.delete("/organization/logo", response_model=OrganizationResponse, dependencies=[Depends(require_access("members"))])
def delete_logo(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    if current_user.account_type and current_user.account_type != AccountType.delegation:
        raise HTTPException(status_code=403, detail="Réservé aux comptes de délégation")
    org = current_user.organization
    org.logo_data = None
    db.commit()
    db.refresh(org)
    return OrganizationResponse.model_validate(org)


# ── Infos publiques d'une organisation (login : logo + nom) ─────────

class PublicOrgResponse(BaseModel):
    name: str
    company_name: str | None = None
    logo_data: str | None = None


@router.get("/organizations/{slug}/public", response_model=PublicOrgResponse)
def get_public_org(slug: str, db: Session = Depends(get_db)):
    """Infos publiques par slug — utilisé par l'écran de connexion pour
    afficher le logo et le nom de l'entreprise AVANT authentification."""
    org = db.query(Organization).filter(Organization.slug == slug).first()
    if org is None:
        raise HTTPException(status_code=404, detail="Organisation introuvable")
    return PublicOrgResponse(name=org.name, company_name=org.company_name, logo_data=org.logo_data)


@router.get("/instance")
def get_instance_info():
    """Profil et domaines de l'instance (public, sans auth)."""
    from app.core.config import get_settings
    from app.core.modules import instance_domains, _parse_profile
    return {
        "profile": _parse_profile(get_settings().instance_profile),
        "domains": sorted(instance_domains()),
    }


@router.get("/invitations", response_model=list[InvitationResponse])
def list_invitations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != UserRole.admin:
        raise HTTPException(status_code=403)
    invitations = (
        db.query(Invitation)
        .filter(Invitation.organization_id == current_user.organization_id, Invitation.is_used == False)
        .all()
    )
    return [_invitation_to_response(inv) for inv in invitations]


@router.get("/organization/members", response_model=list[UserResponse], dependencies=[Depends(require_access("members"))])
def list_members(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    members = (
        db.query(User)
        .filter(User.organization_id == current_user.organization_id, User.is_active == True)
        .all()
    )
    if role_keys(current_user) == {"salarie"}:
        # Un salarié non élu voit ses délégués, pas la liste des autres salariés.
        members = [m for m in members if m.id == current_user.id or (
            m.account_type == AccountType.delegation and role_keys(m) != {"salarie"})]
    return [UserResponse.model_validate(m) for m in members]


@router.put("/organization/members/{user_id}/role", dependencies=[Depends(require_access("members"))])
def change_member_role(
    user_id: int,
    body: dict,  # {"role": "admin" | "member"}
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    new_role = body.get("role")
    if new_role not in ("admin", "member"):
        raise HTTPException(status_code=400, detail="Rôle invalide (admin ou member)")
    target = db.query(User).filter(User.id == user_id, User.organization_id == current_user.organization_id).first()
    if not target:
        raise HTTPException(status_code=404)
    if new_role == "admin" and target.account_type != AccountType.delegation:
        raise HTTPException(status_code=400, detail="Un compte extérieur ne peut pas être administrateur")
    if new_role == "member" and target.role == UserRole.admin and target.is_active \
            and _active_admin_count(db, current_user.organization_id) <= 1:
        raise HTTPException(status_code=400, detail="Impossible de retirer le dernier administrateur de l'organisation")
    target.role = new_role
    db.commit()
    return UserResponse.model_validate(target)


@router.post("/organization/members/{user_id}/mfa-reset", dependencies=[Depends(require_access("members"))])
def reset_member_mfa(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retirer le MFA d'un membre qui a perdu son téléphone (admin).

    Le mot de passe ne change pas ; ses sessions sont fermées. Un membre du
    bureau ou un administrateur devra réactiver le MFA à sa connexion.
    """
    if current_user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    target = db.query(User).filter(
        User.id == user_id, User.organization_id == current_user.organization_id,
    ).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Membre introuvable")
    if target.id == current_user.id:
        raise HTTPException(status_code=400, detail="Pour votre propre compte, passez par Paramètres du compte")
    if not target.totp_enabled:
        raise HTTPException(status_code=400, detail="Le MFA n'est pas activé sur ce compte")
    reset_mfa(target, db)
    db.commit()
    return {"id": target.id, "mfa_reset": True}


@router.put("/organization/members/{user_id}/delegue-role", dependencies=[Depends(require_access("members"))])
def change_delegue_role(
    user_id: int,
    body: dict,  # {"delegue_role": "president"|"vice_president"|"secretaire"|"membre"}
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    new_role = body.get("delegue_role")
    if new_role not in ("president", "vice_president", "secretaire", "membre"):
        raise HTTPException(status_code=400, detail="Rôle invalide")
    target = db.query(User).filter(User.id == user_id, User.organization_id == current_user.organization_id).first()
    if not target:
        raise HTTPException(status_code=404)
    # Si on assigne un rôle de bureau, on désassigne l'ancien titulaire de ce rôle
    if new_role != "membre":
        db.query(User).filter(
            User.organization_id == current_user.organization_id,
            User.id != user_id,
            User.delegue_role == new_role
        ).update({User.delegue_role: "membre"})
    target.delegue_role = new_role
    # Si on met président/VP/secrétaire, le membre doit être titulaire
    if new_role in ("president", "vice_president", "secretaire") and target.delegue_status == "suppleant":
        target.delegue_status = "titulaire"
    db.commit()
    return UserResponse.model_validate(target)


@router.put("/organization/members/{user_id}/designate")
def designate_member(
    user_id: int,
    body: dict,  # {"field": "securite_sante" | "egalite", "value": true | false}
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "admin" and current_user.delegue_role not in ("president", "vice_president", "secretaire"):
        raise HTTPException(status_code=403, detail="Réservé au bureau ou administrateurs")
    field = body.get("field")
    if field not in ("securite_sante", "egalite"):
        raise HTTPException(status_code=400, detail="Champ invalide")
    value = body.get("value", True)
    target = db.query(User).filter(User.id == user_id, User.organization_id == current_user.organization_id).first()
    if not target:
        raise HTTPException(status_code=404)
    # Vérifier que la désignation est dans le profil d'instance
    if value:
        from app.core.modules import instance_domains
        domains = instance_domains()
        domain_key = "securite_sante" if field == "securite_sante" else "egalite"
        if domain_key not in domains:
            raise HTTPException(status_code=400, detail=f"La désignation {field} est hors profil d'instance")
    # Si on désigne, on peut aussi désigner le membre précédent
    if value:
        if field == "securite_sante":
            db.query(User).filter(User.organization_id == current_user.organization_id, User.is_delegue_securite_sante == True).update({User.is_delegue_securite_sante: False})
            target.is_delegue_securite_sante = True
        else:
            db.query(User).filter(User.organization_id == current_user.organization_id, User.is_delegue_egalite == True).update({User.is_delegue_egalite: False})
            target.is_delegue_egalite = True
    else:
        if field == "securite_sante":
            target.is_delegue_securite_sante = False
        else:
            target.is_delegue_egalite = False
    db.commit()
    return UserResponse.model_validate(target)


# ── Vault envelope helpers ──────────────────────────────────────────


def _validate_vault_envelope(env: dict) -> dict:
    """Validate a vault envelope dict and return decoded blobs, or raise 400."""
    required = {"wrapped_dek", "nonce", "kdf_salt", "kdf_params"}
    missing = required - set(env.keys())
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"vault_envelope: champs manquants : {', '.join(sorted(missing))}",
        )
    try:
        wrapped_dek = base64.b64decode(env["wrapped_dek"])
        nonce = base64.b64decode(env["nonce"])
        kdf_salt = base64.b64decode(env["kdf_salt"])
    except Exception:
        raise HTTPException(status_code=400, detail="vault_envelope: base64 invalide")

    if len(wrapped_dek) < 48:
        raise HTTPException(status_code=400, detail=f"vault_envelope: wrapped_dek trop court ({len(wrapped_dek)} bytes)")
    if len(nonce) != 12:
        raise HTTPException(status_code=400, detail=f"vault_envelope: nonce: attendu 12 bytes, reçu {len(nonce)}")
    if len(kdf_salt) != 16:
        raise HTTPException(status_code=400, detail=f"vault_envelope: kdf_salt: attendu 16 bytes, reçu {len(kdf_salt)}")

    # Validate kdf_params JSON
    try:
        json.loads(env["kdf_params"])
    except (json.JSONDecodeError, TypeError):
        raise HTTPException(status_code=400, detail="vault_envelope: kdf_params: JSON invalide")

    return {"wrapped_dek": wrapped_dek, "nonce": nonce, "kdf_salt": kdf_salt,
            "kdf_params": env["kdf_params"]}


def _store_invitation_vault_envelope(db, envelope: dict, invitation, current_user) -> None:
    """Validate and store a vault invitation envelope."""
    if not vault_eligible(invitation):
        raise HTTPException(status_code=400, detail="Le coffre est réservé aux membres de la délégation")
    org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
    if not org or not org.pv_vault_enabled:
        raise HTTPException(status_code=400, detail="Le coffre n'est pas activé pour cette organisation")

    blobs = _validate_vault_envelope(envelope)

    dek_version = require_current_dek(db, org.id, envelope.get("dek_version"))

    # Check no existing invitation envelope for this invitation
    existing = db.query(VaultKey).filter(VaultKey.invitation_id == invitation.id).first()
    if existing:
        raise HTTPException(status_code=409, detail="Une enveloppe existe déjà pour cette invitation")

    vk = VaultKey(
        organization_id=current_user.organization_id,
        invitation_id=invitation.id,  # user_id is NULL
        wrapped_dek=blobs["wrapped_dek"],
        nonce=blobs["nonce"],
        kdf_salt=blobs["kdf_salt"],
        kdf_params=blobs["kdf_params"],
        dek_version=dek_version or 1,
    )
    db.add(vk)


def _handle_join_vault_envelope(db, envelope: dict, invitation, user) -> None:
    """Process vault envelope exchange during /join.

    Deletes the old invitation-key envelope and stores the user's new
    password-wrapped envelope.
    """
    blobs = _validate_vault_envelope(envelope)
    lock_vault(db, invitation.organization_id)

    # Find and delete the invitation envelope
    invite_key = (
        db.query(VaultKey)
        .filter(
            VaultKey.organization_id == invitation.organization_id,
            VaultKey.invitation_id == invitation.id,
        )
        .first()
    )
    if invite_key is None:
        # Clé du coffre changée pendant l'inscription : l'enveloppe envoyée
        # contient l'ancienne. Au nouvel essai, le compte sera créé sans coffre.
        raise HTTPException(
            status_code=409,
            detail="L'accès au coffre joint à cette invitation n'est plus valable. Validez de nouveau pour créer "
                   "votre compte, puis demandez l'accès au coffre au bureau.",
        )
    dek_version = invite_key.dek_version
    db.delete(invite_key)

    # Store the user's new envelope
    vk = VaultKey(
        organization_id=invitation.organization_id,
        user_id=user.id,
        wrapped_dek=blobs["wrapped_dek"],
        nonce=blobs["nonce"],
        kdf_salt=blobs["kdf_salt"],
        kdf_params=blobs["kdf_params"],
        dek_version=dek_version,
    )
    db.add(vk)
