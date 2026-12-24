"""Codes de secours MFA : création, consommation, réinitialisation du MFA."""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.mfa_backup_code import MfaBackupCode

BACKUP_CODE_COUNT = 10
# Sans caractères ambigus (0/O, 1/I/L, U) : 10 caractères ≈ 49 bits.
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
_LENGTH = 10


def normalize_backup_code(code: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (code or "").upper())


def looks_like_backup_code(code: str) -> bool:
    """Un code TOTP a 6 chiffres ; un code de secours a 10 caractères."""
    return len(normalize_backup_code(code)) == _LENGTH


def _hash(user_id: int, code: str) -> str:
    key = get_settings().secret_key.encode("utf-8")
    msg = f"mfa-backup:{user_id}:{normalize_backup_code(code)}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def generate_backup_codes(user_id: int, db: Session) -> list[str]:
    """Remplace les codes du compte et renvoie les nouveaux en clair (une seule fois).

    Ne fait pas de commit : l'appelant valide l'ensemble de son opération."""
    delete_backup_codes(user_id, db)
    codes = []
    for _ in range(BACKUP_CODE_COUNT):
        raw = "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))
        db.add(MfaBackupCode(user_id=user_id, code_hash=_hash(user_id, raw)))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes


def delete_backup_codes(user_id: int, db: Session) -> None:
    db.query(MfaBackupCode).filter(MfaBackupCode.user_id == user_id).delete()


def remaining_backup_codes(user_id: int, db: Session) -> int:
    return db.query(MfaBackupCode).filter(
        MfaBackupCode.user_id == user_id, MfaBackupCode.used_at.is_(None),
    ).count()


def consume_backup_code(user_id: int, code: str, db: Session) -> bool:
    """Consomme un code valide. L'UPDATE conditionnel garantit l'usage unique,
    même si deux requêtes présentent le même code en même temps."""
    if not looks_like_backup_code(code):
        return False
    updated = db.query(MfaBackupCode).filter(
        MfaBackupCode.user_id == user_id,
        MfaBackupCode.code_hash == _hash(user_id, code),
        MfaBackupCode.used_at.is_(None),
    ).update({MfaBackupCode.used_at: datetime.now(timezone.utc)}, synchronize_session=False)
    return updated == 1


def reset_mfa(user, db: Session) -> None:
    """Retire le MFA d'un compte et ferme ses sessions (sans commit).

    Un compte privilégié devra réactiver le MFA avant d'accéder au reste."""
    user.totp_secret = None
    user.totp_enabled = False
    user.totp_failed_attempts = 0
    user.totp_locked_until = None
    user.token_version = (user.token_version or 0) + 1
    delete_backup_codes(user.id, db)
