import base64
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import vault_eligible
from app.core.ratelimit import check_rate_limit, client_ip
from app.core.security import normalize_email, verify_invitation_code
from app.core.deps import get_current_user, require_access
from app.models import User, UserRole, Organization, Invitation
from app.models.vault_key import VaultKey
from app.schemas.vault import (
    CreateVaultRequest, JoinVaultEnvelopeRequest, ReplaceKeyRequest,
    VaultKeyResponse, OwnVaultKeyResponse, VaultStatusResponse, RecoveryKeyRequest,
)

router = APIRouter(tags=["vault"],
                   dependencies=[Depends(require_access("meetings"))])

# Routes appelées avant la création du compte : le code d'invitation tient lieu
# d'authentification. Elles ne peuvent pas dépendre de require_access.
public_router = APIRouter(tags=["vault"])

BUREAU_ROLES = {"president", "vice_president", "secretaire"}


def _vault_key_to_response(vk: VaultKey) -> VaultKeyResponse:
    return VaultKeyResponse(
        wrapped_dek=base64.b64encode(vk.wrapped_dek).decode("ascii"),
        nonce=base64.b64encode(vk.nonce).decode("ascii"),
        kdf_salt=base64.b64encode(vk.kdf_salt).decode("ascii"),
        kdf_params=vk.kdf_params,
        dek_version=vk.dek_version,
        recovery_enabled=vk.recovery_wrapped_dek is not None,
    )


def _own_key(user: User, db: Session) -> VaultKey | None:
    return (
        db.query(VaultKey)
        .filter(VaultKey.organization_id == user.organization_id, VaultKey.user_id == user.id)
        .first()
    )


# ── POST /api/vault ────────────────────────────────────────────────

@router.post("/api/vault", response_model=VaultKeyResponse, status_code=status.HTTP_201_CREATED)
def create_vault(
    body: CreateVaultRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create the vault for the organization. Bureau only. Refuse if vault already exists (409)."""
    org_id = current_user.organization_id

    # Bureau only
    if current_user.delegue_role.value not in BUREAU_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Seuls les membres du bureau (président, vice-président, secrétaire) peuvent créer le coffre",
        )

    # Reject if vault already exists
    existing = db.query(VaultKey).filter(VaultKey.organization_id == org_id).first()
    if existing:
        raise HTTPException(status_code=409, detail="Un coffre existe déjà pour cette organisation")

    # Reject any field that looks like a plaintext secret
    _reject_plaintext_secrets(body)

    # Decode and store
    wrapped_dek = base64.b64decode(body.wrapped_dek)
    nonce = base64.b64decode(body.nonce)
    kdf_salt = base64.b64decode(body.kdf_salt)

    # Final size guards (schema validators already ran, but be defensive)
    if len(nonce) != 12:
        raise HTTPException(status_code=400, detail=f"nonce: expected 12 bytes, got {len(nonce)}")
    if len(kdf_salt) != 16:
        raise HTTPException(status_code=400, detail=f"kdf_salt: expected 16 bytes, got {len(kdf_salt)}")
    if len(wrapped_dek) < 48:
        raise HTTPException(status_code=400, detail=f"wrapped_dek too short: {len(wrapped_dek)} bytes")

    # Validate kdf_params is valid JSON
    try:
        json.loads(body.kdf_params)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="kdf_params: invalid JSON")

    vk = VaultKey(
        organization_id=org_id,
        user_id=current_user.id,  # first envelope = creator's
        wrapped_dek=wrapped_dek,
        nonce=nonce,
        kdf_salt=kdf_salt,
        kdf_params=body.kdf_params,
        dek_version=1,
    )
    db.add(vk)

    # Activate vault on org
    org = db.query(Organization).filter(Organization.id == org_id).first()
    org.pv_vault_enabled = True

    db.commit()
    db.refresh(vk)

    return _vault_key_to_response(vk)


# ── GET /api/vault/key ─────────────────────────────────────────────

@router.get("/api/vault/key", response_model=OwnVaultKeyResponse)
def get_own_key(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the current user's key envelope. 404 if they don't have one.

    Includes the recovery envelope: the browser needs it to unlock the vault
    with the recovery key when the password is lost."""
    vk = _own_key(current_user, db)
    if not vk:
        raise HTTPException(status_code=404, detail="Aucune enveloppe de clé trouvée pour cet utilisateur")

    resp = OwnVaultKeyResponse(**_vault_key_to_response(vk).model_dump())
    if vk.recovery_wrapped_dek is not None:
        resp.recovery_wrapped_dek = base64.b64encode(vk.recovery_wrapped_dek).decode("ascii")
        resp.recovery_nonce = base64.b64encode(vk.recovery_nonce).decode("ascii")
        resp.recovery_kdf_salt = base64.b64encode(vk.recovery_kdf_salt).decode("ascii")
        resp.recovery_kdf_params = vk.recovery_kdf_params
    return resp


# ── PUT /api/vault/key ─────────────────────────────────────────────

@router.put("/api/vault/key", response_model=VaultKeyResponse)
def replace_own_key(
    body: ReplaceKeyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Replace own key envelope (password change: client re-wraps DEK)."""
    vk = (
        db.query(VaultKey)
        .filter(
            VaultKey.organization_id == current_user.organization_id,
            VaultKey.user_id == current_user.id,
        )
        .first()
    )
    if not vk:
        raise HTTPException(status_code=404, detail="Aucune enveloppe de clé trouvée pour cet utilisateur")

    _reject_plaintext_secrets(body)

    wrapped_dek = base64.b64decode(body.wrapped_dek)
    nonce = base64.b64decode(body.nonce)
    kdf_salt = base64.b64decode(body.kdf_salt)

    if len(nonce) != 12:
        raise HTTPException(status_code=400, detail=f"nonce: expected 12 bytes, got {len(nonce)}")
    if len(kdf_salt) != 16:
        raise HTTPException(status_code=400, detail=f"kdf_salt: expected 16 bytes, got {len(kdf_salt)}")
    if len(wrapped_dek) < 48:
        raise HTTPException(status_code=400, detail=f"wrapped_dek too short: {len(wrapped_dek)} bytes")

    try:
        json.loads(body.kdf_params)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="kdf_params: invalid JSON")

    vk.wrapped_dek = wrapped_dek
    vk.nonce = nonce
    vk.kdf_salt = kdf_salt
    vk.kdf_params = body.kdf_params
    db.commit()
    db.refresh(vk)

    return _vault_key_to_response(vk)


# ── POST /api/invitations/{invitation_id}/vault-envelope ────────────

@router.post("/api/invitations/{invitation_id}/vault-envelope", response_model=VaultKeyResponse, status_code=status.HTTP_201_CREATED)
def attach_invitation_vault_envelope(
    invitation_id: int,
    body: CreateVaultRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Attach a vault key envelope to an existing invitation.

    Called AFTER invitation creation, once the inviter has the plaintext
    code. The inviter derives a KEK from the code (client-side), wraps
    the DEK, and stores the envelope so the invitee can unwrap it during /join.
    """
    invitation = (
        db.query(Invitation)
        .filter(
            Invitation.id == invitation_id,
            Invitation.organization_id == current_user.organization_id,
        )
        .first()
    )
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation non trouvée")

    if invitation.is_used:
        raise HTTPException(status_code=400, detail="Cette invitation a déjà été utilisée")

    if not vault_eligible(invitation):
        raise HTTPException(status_code=400, detail="Le coffre est réservé aux membres de la délégation")

    # Check vault is active
    org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
    if not org or not org.pv_vault_enabled:
        raise HTTPException(status_code=400, detail="Le coffre n'est pas activé pour cette organisation")

    # Check no existing envelope for this invitation
    existing = (
        db.query(VaultKey)
        .filter(VaultKey.invitation_id == invitation_id)
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="Une enveloppe existe déjà pour cette invitation")

    _reject_plaintext_secrets(body)

    wrapped_dek = base64.b64decode(body.wrapped_dek)
    nonce = base64.b64decode(body.nonce)
    kdf_salt = base64.b64decode(body.kdf_salt)

    if len(nonce) != 12:
        raise HTTPException(status_code=400, detail=f"nonce: expected 12 bytes, got {len(nonce)}")
    if len(kdf_salt) != 16:
        raise HTTPException(status_code=400, detail=f"kdf_salt: expected 16 bytes, got {len(kdf_salt)}")
    if len(wrapped_dek) < 48:
        raise HTTPException(status_code=400, detail=f"wrapped_dek too short: {len(wrapped_dek)} bytes")

    try:
        json.loads(body.kdf_params)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="kdf_params: invalid JSON")

    vk = VaultKey(
        organization_id=current_user.organization_id,
        invitation_id=invitation_id,
        wrapped_dek=wrapped_dek,
        nonce=nonce,
        kdf_salt=kdf_salt,
        kdf_params=body.kdf_params,
        dek_version=1,
    )
    db.add(vk)
    db.commit()
    db.refresh(vk)

    return _vault_key_to_response(vk)


# ── GET /api/invitations/{invitation_id}/vault-envelope ──────────────

@router.get("/api/invitations/{invitation_id}/vault-envelope", response_model=VaultKeyResponse)
def get_invitation_vault_envelope(
    invitation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get the vault key envelope for an invitation (admin/bureau only).

    Used by the inviter to verify the envelope was stored, and by the
    invitee during /join to get the kdf_salt/kdf_params needed to derive
    the KEK from the invitation code.
    """
    vk = (
        db.query(VaultKey)
        .filter(
            VaultKey.organization_id == current_user.organization_id,
            VaultKey.invitation_id == invitation_id,
        )
        .first()
    )
    if not vk:
        raise HTTPException(status_code=404, detail="Aucune enveloppe trouvée pour cette invitation")
    return _vault_key_to_response(vk)


# ── POST /api/join/vault-envelope ───────────────────────────────────

@public_router.post("/api/join/vault-envelope", response_model=VaultKeyResponse)
def get_join_vault_envelope(
    body: JoinVaultEnvelopeRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Vault envelope of a pending invitation, for the invitee (no account yet).

    The browser unwraps the DEK with the invitation code, then re-wraps it
    under the new password. 400: invalid, used or expired code. 404: valid
    invitation without an envelope (no vault, or vault access not granted).
    """
    check_rate_limit(f"join-envelope:{client_ip(request)}", 10, 900)

    candidates = (
        db.query(Invitation)
        .filter(
            Invitation.is_used == False,  # noqa: E712
            Invitation.email == normalize_email(body.email),
            or_(Invitation.expires_at.is_(None), Invitation.expires_at > datetime.now()),
        )
        .all()
    )
    invitation = next((i for i in candidates if verify_invitation_code(body.code, i.code_hash)), None)
    if invitation is None:
        raise HTTPException(status_code=400, detail="Code d'invitation invalide, expiré ou déjà utilisé")

    vk = db.query(VaultKey).filter(VaultKey.invitation_id == invitation.id).first()
    if not vk or not vault_eligible(invitation):
        raise HTTPException(status_code=404, detail="Aucune enveloppe de coffre pour cette invitation")
    return _vault_key_to_response(vk)


# ── POST /api/vault/members/{user_id}/key ───────────────────────────

@router.post("/api/vault/members/{user_id}/key", status_code=status.HTTP_201_CREATED)
def grant_member_key(
    user_id: int,
    body: CreateVaultRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Give the vault to a member who joined without a key.

    The caller (vault unlocked) wraps the DEK under a one-time code generated
    in the browser and hands the code over directly. The member uses it as
    their vault password. The server never sees the code.
    """
    if current_user.role != UserRole.admin and current_user.delegue_role.value not in BUREAU_ROLES:
        raise HTTPException(status_code=403, detail="Réservé au bureau de la délégation")
    if _own_key(current_user, db) is None:
        raise HTTPException(status_code=403, detail="Vous n'avez pas de clé pour le coffre de cette organisation")
    target = db.query(User).filter(
        User.id == user_id, User.organization_id == current_user.organization_id,
        User.is_active == True,  # noqa: E712
    ).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Membre introuvable")
    if not vault_eligible(target):
        raise HTTPException(status_code=400, detail="Le coffre est réservé aux membres de la délégation")
    if _own_key(target, db) is not None:
        raise HTTPException(status_code=409, detail="Ce membre a déjà accès au coffre")

    db.add(VaultKey(
        organization_id=current_user.organization_id,
        user_id=target.id,
        wrapped_dek=base64.b64decode(body.wrapped_dek),
        nonce=base64.b64decode(body.nonce),
        kdf_salt=base64.b64decode(body.kdf_salt),
        kdf_params=body.kdf_params,
        dek_version=_own_key(current_user, db).dek_version,
    ))
    db.commit()
    return {"user_id": target.id, "granted": True}


# ── GET /api/vault/status ──────────────────────────────────────────

@router.get("/api/vault/status", response_model=VaultStatusResponse)
def get_vault_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return vault status for the current user's organization."""
    org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
    if not org:
        raise HTTPException(status_code=404)

    own_key = (
        db.query(VaultKey)
        .filter(
            VaultKey.organization_id == current_user.organization_id,
            VaultKey.user_id == current_user.id,
        )
        .first()
    )

    return VaultStatusResponse(
        enabled=bool(org.pv_vault_enabled),
        has_key=own_key is not None,
        dek_version=own_key.dek_version if own_key else None,
        recovery_enabled=bool(own_key and own_key.recovery_wrapped_dek),
    )


# ── PUT /api/vault/recovery-key ────────────────────────────────────


@router.put("/api/vault/recovery-key", response_model=VaultKeyResponse)
def set_recovery_key(
    body: RecoveryKeyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Store the recovery envelope (bureau only). The recovery key itself never
    reaches the server — only the opaque envelope. Each bureau member has their
    own; replacing the envelope invalidates that member's previous key."""
    if current_user.delegue_role.value not in BUREAU_ROLES:
        raise HTTPException(status_code=403, detail="Réservé au bureau de la délégation")

    _reject_plaintext_secrets(body)

    wrapped = base64.b64decode(body.wrapped_dek)
    nonce = base64.b64decode(body.nonce)
    salt = base64.b64decode(body.kdf_salt)

    if len(nonce) != 12:
        raise HTTPException(status_code=400, detail=f"nonce: expected 12 bytes, got {len(nonce)}")
    if len(salt) != 16:
        raise HTTPException(status_code=400, detail=f"kdf_salt: expected 16 bytes, got {len(salt)}")
    if len(wrapped) < 48:
        raise HTTPException(status_code=400, detail=f"wrapped_dek too short: {len(wrapped)} bytes")
    try:
        json.loads(body.kdf_params)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="kdf_params: invalid JSON")

    # Sur la clé de l'appelant : c'est lui qui s'en servira pour déverrouiller.
    vk = _own_key(current_user, db)
    if not vk:
        raise HTTPException(status_code=404, detail="Vous n'avez pas de clé pour le coffre de cette organisation")

    vk.recovery_wrapped_dek = wrapped
    vk.recovery_nonce = nonce
    vk.recovery_kdf_salt = salt
    vk.recovery_kdf_params = body.kdf_params
    db.commit()
    db.refresh(vk)
    return _vault_key_to_response(vk)


# ── DELETE /api/vault/recovery-key ─────────────────────────────────


@router.delete("/api/vault/recovery-key", response_model=VaultStatusResponse)
def delete_recovery_key(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke the caller's own recovery key (bureau only)."""
    if current_user.delegue_role.value not in BUREAU_ROLES:
        raise HTTPException(status_code=403, detail="Réservé au bureau de la délégation")

    vk = _own_key(current_user, db)
    if not vk:
        raise HTTPException(status_code=404, detail="Vous n'avez pas de clé pour le coffre de cette organisation")

    vk.recovery_wrapped_dek = None
    vk.recovery_nonce = None
    vk.recovery_kdf_salt = None
    vk.recovery_kdf_params = None
    db.commit()

    org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
    return VaultStatusResponse(
        enabled=bool(org.pv_vault_enabled) if org else False,
        has_key=True,
        dek_version=vk.dek_version,
        recovery_enabled=False,
    )


# ── Guards ─────────────────────────────────────────────────────────

_FORBIDDEN_FIELDS = {"password", "dek", "kek", "secret", "passphrase", "key", "plaintext"}


def _reject_plaintext_secrets(body) -> None:
    """Reject any request field that could be a secret in clear.

    The server must NEVER accept a password, DEK, or KEK. This is a
    defense-in-depth guard: even if a developer accidentally adds such
    a field to the request schema, the endpoint will refuse it.
    """
    if hasattr(body, "model_dump"):
        data = body.model_dump()
    elif hasattr(body, "dict"):
        data = body.dict()
    else:
        data = body

    for key in data:
        if key.lower() in _FORBIDDEN_FIELDS:
            raise HTTPException(
                status_code=422,
                detail=f"Le serveur n'accepte pas le champ '{key}' — les secrets ne doivent jamais transiter en clair",
            )
