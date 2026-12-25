from datetime import datetime, timedelta

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.security import verify_password, create_access_token, hash_password, decode_access_token, normalize_email
from app.core.captcha import validate_captcha
from app.core.mfa_policy import _exempt_org, is_privileged, mfa_setup_required, privileged_mfa_required
from app.core.mfa import generate_totp_secret, generate_totp_uri, generate_qr_code_b64, verify_totp
from app.core.mfa_backup import (
    consume_backup_code, delete_backup_codes, generate_backup_codes,
    remaining_backup_codes, reset_mfa,
)
from app.core.ratelimit import (
    check_rate_limit, clear_rate_limit, client_ip, is_rate_limited, refund_attempt,
)
from app.core.permissions import is_access_expired
from app.models import User
from app.models.jwt_revocation import JwtRevocation
from app.schemas.auth import (
    LoginRequest, MfaLoginRequest, TokenResponse, UserResponse, UpdateProfileRequest,
    MfaSetupResponse, MfaVerifyRequest, MfaDisableRequest, MfaConfirmRequest, MfaBackupCodesResponse,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
security = HTTPBearer()

# Mots de passe erronés pour un même compte, toutes adresses confondues
LOGIN_ACCOUNT_MAX_FAILURES = 30
# Anciens mots de passe erronés lors d'un changement, par compte et par quart d'heure
PASSWORD_CHANGE_MAX_FAILURES = 10


def _fresh_token(user: User) -> str:
    return create_access_token(data={
        "sub": str(user.id), "org_id": user.organization_id, "typ": "access",
        "ver": user.token_version or 0,
    })


def _check_second_factor(user: User, code: str, db: Session) -> None:
    """Vérifie un code TOTP ou un code de secours (consommé s'il est valide).

    5 échecs → compte bloqué 15 minutes, quel que soit le type de code."""
    now = datetime.now()
    if user.totp_locked_until and user.totp_locked_until > now:
        raise HTTPException(
            status_code=429,
            detail="Trop de tentatives MFA. Compte verrouillé temporairement (15 minutes).",
        )
    if verify_totp(user.totp_secret, code.strip()) or consume_backup_code(user.id, code, db):
        user.totp_failed_attempts = 0
        user.totp_locked_until = None
        db.commit()
        return
    user.totp_failed_attempts = (user.totp_failed_attempts or 0) + 1
    if user.totp_failed_attempts >= 5:
        user.totp_locked_until = now + timedelta(minutes=15)
        user.totp_failed_attempts = 0
    db.commit()
    raise HTTPException(status_code=401, detail="Code invalide")


def _confirm_mfa_change(body: MfaConfirmRequest, user: User, db: Session) -> None:
    if not user.totp_enabled or not user.totp_secret:
        raise HTTPException(status_code=400, detail="MFA n'est pas activé")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Mot de passe incorrect")
    _check_second_factor(user, body.code, db)


# ── CAPTCHA ────────────────────────────────────────────────────────

@router.get("/captcha")
def get_captcha():
    from app.core.captcha import generate_captcha
    from app.schemas.auth import CaptchaResponse
    return CaptchaResponse(**generate_captcha())


# ── LOGIN (with MFA) ──────────────────────────────────────────────

@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    # Anti brute-force : 10 tentatives / 15 min / IP
    ip_key = f"login:{client_ip(request)}"
    check_rate_limit(ip_key, 10, 900)
    # Validate CAPTCHA
    if not validate_captcha(body.captcha_id, body.captcha_answer):
        raise HTTPException(status_code=400, detail="CAPTCHA invalide")

    # Attaque répartie sur plusieurs adresses contre un même compte
    account_key = f"login-account:{normalize_email(body.email)}"
    if is_rate_limited(account_key, LOGIN_ACCOUNT_MAX_FAILURES, 900):
        raise HTTPException(status_code=429, detail="Trop de tentatives. Réessayez dans quelques minutes.")

    user = db.query(User).filter(User.email == normalize_email(body.email)).first()
    if not user or not verify_password(body.password, user.password_hash):
        check_rate_limit(account_key, LOGIN_ACCOUNT_MAX_FAILURES, 900)
        raise HTTPException(status_code=401, detail="Email ou mot de passe incorrect")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Compte désactivé")

    # Vérification expiration d'accès (RBAC)
    if is_access_expired(user):
        raise HTTPException(status_code=401, detail="Accès expiré")

    refund_attempt(ip_key)
    clear_rate_limit(account_key)

    # MFA: if enabled, return a temporary MFA token (3 min expiry)
    if user.totp_enabled:
        from datetime import timedelta
        mfa_token = create_access_token(
            data={"sub": str(user.id), "mfa": True, "typ": "mfa_pending", "ver": user.token_version or 0},
            expires_delta=timedelta(minutes=3),
        )
        return TokenResponse(access_token="", mfa_required=True, mfa_token=mfa_token)

    return TokenResponse(access_token=_fresh_token(user), mfa_required=False, mfa_setup_required=mfa_setup_required(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
):
    """Révoque le jeton courant (jti) — idempotent, aucun accès requis."""
    payload = decode_access_token(credentials.credentials)
    jti = payload.get("jti") if payload else None
    sub = payload.get("sub") if payload else None
    if jti and sub is not None:
        existing = db.query(JwtRevocation).filter(JwtRevocation.jti == jti).first()
        if existing is None:  # jti unique : un second logout ne doit pas crasher
            db.add(JwtRevocation(user_id=int(sub), jti=jti))
            db.commit()
    return None


@router.post("/revoke-user/{user_id}")
def revoke_user_tokens(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Révoque TOUS les jetons d'un membre (admin) — compte compromis,
    poste partagé, etc. Incrémente users.token_version : chaque jeton
    existant (même sans claim `ver`, traité comme 0) devient invalide."""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    target = db.query(User).filter(
        User.id == user_id,
        User.organization_id == current_user.organization_id,
    ).first()
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")
    target.token_version = (target.token_version or 0) + 1
    db.commit()
    return {"ok": True, "message": "Tous les jetons de cet utilisateur ont été révoqués"}


@router.post("/mfa/login", response_model=TokenResponse)
def mfa_login(body: MfaLoginRequest, request: Request, db: Session = Depends(get_db)):
    """Second step, after the password: TOTP code or one-time backup code."""
    # Anti brute-force : 10 tentatives / 15 min / IP
    ip_key = f"mfa:{client_ip(request)}"
    check_rate_limit(ip_key, 10, 900)

    payload = decode_access_token(body.mfa_token)
    if payload is None or payload.get("typ") != "mfa_pending" or not payload.get("mfa"):
        raise HTTPException(status_code=401, detail="Token MFA invalide ou expiré")

    user_id = payload.get("sub")
    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user:
        raise HTTPException(status_code=401, detail="Utilisateur non trouvé")

    # Le ver du token doit correspondre à la version courante — un jeton émis
    # avant révocation est invalidé par l'incrémentation de token_version.
    if (payload.get("ver") or 0) != (user.token_version or 0):
        raise HTTPException(status_code=401, detail="Token MFA expiré (révoqué)")
    if not user.totp_enabled or not user.totp_secret:
        raise HTTPException(status_code=400, detail="MFA non configuré")

    _check_second_factor(user, body.totp_code, db)
    refund_attempt(ip_key)

    return TokenResponse(access_token=_fresh_token(user), mfa_required=False)


# ── MFA SETUP ──────────────────────────────────────────────────────

@router.post("/mfa/setup", response_model=MfaSetupResponse)
def mfa_setup(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if current_user.totp_enabled:
        raise HTTPException(status_code=400, detail="MFA déjà activé. Désactivez-le d'abord.")

    secret = generate_totp_secret()
    uri = generate_totp_uri(current_user.email, secret)
    qr_b64 = generate_qr_code_b64(uri)

    # Store secret temporarily (not enabled yet)
    current_user.totp_secret = secret
    db.commit()

    return MfaSetupResponse(secret=secret, qr_code_b64=qr_b64, uri=uri)


@router.post("/mfa/verify")
def mfa_verify(
    body: MfaVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not current_user.totp_secret:
        raise HTTPException(status_code=400, detail="Aucun secret TOTP généré. Faites /mfa/setup d'abord.")
    if current_user.totp_enabled:
        raise HTTPException(status_code=400, detail="MFA déjà activé")

    if not verify_totp(current_user.totp_secret, body.totp_code):
        raise HTTPException(status_code=401, detail="Code TOTP invalide. Réessayez.")

    current_user.totp_enabled = True
    codes = generate_backup_codes(current_user.id, db)
    db.commit()
    return {"status": "ok", "message": "MFA activé avec succès", "backup_codes": codes}


@router.get("/mfa/backup-codes")
def mfa_backup_codes_status(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Nombre de codes de secours encore utilisables (jamais les codes)."""
    return {"remaining": remaining_backup_codes(current_user.id, db)}


@router.post("/mfa/backup-codes", response_model=MfaBackupCodesResponse)
def mfa_regenerate_backup_codes(
    body: MfaConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Crée 10 nouveaux codes ; les anciens ne fonctionnent plus."""
    _confirm_mfa_change(body, current_user, db)
    codes = generate_backup_codes(current_user.id, db)
    db.commit()
    return MfaBackupCodesResponse(backup_codes=codes)


@router.post("/mfa/reset", response_model=TokenResponse)
def mfa_reset_own(
    body: MfaConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Changer de téléphone : retire le MFA pour en configurer un nouveau.

    Ouvert aux comptes privilégiés, qui ne peuvent pas désactiver le MFA : il
    faut le mot de passe ET un code, et l'accès reste limité à la page du
    compte tant que le MFA n'est pas réactivé. Les autres sessions sont fermées.
    """
    _confirm_mfa_change(body, current_user, db)
    reset_mfa(current_user, db)
    db.commit()
    return TokenResponse(access_token=_fresh_token(current_user),
                         mfa_setup_required=mfa_setup_required(current_user))


@router.post("/mfa/disable")
def mfa_disable(
    body: MfaDisableRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not current_user.totp_enabled:
        raise HTTPException(status_code=400, detail="MFA n'est pas activé")
    if privileged_mfa_required() and is_privileged(current_user) and not _exempt_org(current_user):
        raise HTTPException(status_code=403, detail="Le MFA est obligatoire pour les administrateurs et le bureau")

    if not verify_password(body.password, current_user.password_hash):
        raise HTTPException(status_code=401, detail="Mot de passe incorrect")

    current_user.totp_secret = None
    current_user.totp_enabled = False
    delete_backup_codes(current_user.id, db)
    db.commit()
    return {"status": "ok", "message": "MFA désactivé"}


# ── PROFILE ────────────────────────────────────────────────────────

@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)):
    resp = UserResponse.model_validate(user)
    resp.mfa_setup_required = mfa_setup_required(user)
    return resp


# ── PASSWORD CHANGE ────────────────────────────────────────────────

@router.put("/password", response_model=TokenResponse)
def change_password(
    body: dict,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change le mot de passe et ferme toutes les autres sessions du compte.

    Le jeton renvoyé remplace celui de l'appelant, qui n'est plus valable."""
    old_password = body.get("old_password")
    new_password = body.get("new_password")
    if not (isinstance(old_password, str) and old_password and isinstance(new_password, str) and new_password):
        raise HTTPException(status_code=400, detail="Ancien et nouveau mot de passe requis")
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="Le mot de passe doit contenir au moins 8 caractères")
    if len(new_password.encode("utf-8")) > 72:
        raise HTTPException(status_code=400, detail="Le mot de passe est trop long (72 octets maximum)")
    # Une session volée ne doit pas permettre de deviner le mot de passe
    failures_key = f"password-change:{current_user.id}"
    if is_rate_limited(failures_key, PASSWORD_CHANGE_MAX_FAILURES, 900):
        raise HTTPException(status_code=429, detail="Trop de tentatives. Réessayez dans quelques minutes.")
    if not verify_password(old_password, current_user.password_hash):
        check_rate_limit(failures_key, PASSWORD_CHANGE_MAX_FAILURES, 900)
        raise HTTPException(status_code=401, detail="Ancien mot de passe incorrect")
    clear_rate_limit(failures_key)
    current_user.password_hash = hash_password(new_password)
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()
    return TokenResponse(access_token=_fresh_token(current_user),
                         mfa_setup_required=mfa_setup_required(current_user))


# ── PROFILE UPDATE ─────────────────────────────────────────────────

@router.put("/profile", response_model=UserResponse)
def update_profile(
    body: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = body.model_dump(exclude_unset=True)
    if "email" in data:
        email = normalize_email(data.pop("email"))
        if email != current_user.email:
            try:
                validate_email(email, check_deliverability=False)
            except EmailNotValidError:
                raise HTTPException(status_code=422, detail="Adresse email invalide")
            if db.query(User).filter(User.email == email, User.id != current_user.id).first():
                raise HTTPException(status_code=409, detail="Cet email est déjà utilisé")
            current_user.email = email
    if data.get("language") not in ("fr", "en", "de", "pt", "lb"):
        data.pop("language", None)
    for field, value in data.items():
        setattr(current_user, field, value)
    db.commit()
    db.refresh(current_user)
    return UserResponse.model_validate(current_user)
