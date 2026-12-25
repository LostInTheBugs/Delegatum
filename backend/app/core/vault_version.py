"""Version de la clé du coffre (DEK) d'une organisation.

Quand le bureau change la clé, un navigateur resté ouvert détient encore
l'ancienne. Tout ce qu'il chiffrerait avec serait illisible pour les autres :
le serveur, qui ne peut pas le voir, refuse donc ce qui n'annonce pas la
version courante.
"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Organization
from app.models.vault_key import VaultKey

KEY_CHANGED_HEADER = "X-Vault-Key-Changed"


def current_dek_version(db: Session, org_id: int) -> int | None:
    """Version courante, ou None si personne ne détient de clé."""
    row = db.query(VaultKey.dek_version).filter(
        VaultKey.organization_id == org_id, VaultKey.user_id.isnot(None),
    ).order_by(VaultKey.dek_version.desc()).first()
    return row[0] if row else None


def lock_vault(db: Session, org_id: int) -> None:
    """Verrou d'écriture jusqu'à la fin de la transaction (SQLite et PostgreSQL) :
    un PV ne peut pas être enregistré pendant un changement de clé."""
    db.query(Organization).filter(Organization.id == org_id).update(
        {Organization.pv_vault_enabled: Organization.pv_vault_enabled},
        synchronize_session=False,
    )


def key_changed() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail="La clé du coffre a été changée. Déverrouillez de nouveau le coffre, puis recommencez.",
        headers={KEY_CHANGED_HEADER: "1"},
    )


def require_current_dek(db: Session, org_id: int, sent: int | None) -> int | None:
    """Refuse (409) un contenu ou une enveloppe produits avec une ancienne clé.

    Une version absente vaut 1 : c'est ce qu'envoie une page chargée avant
    l'existence du changement de clé."""
    lock_vault(db, org_id)
    current = current_dek_version(db, org_id)
    if current is not None and (sent or 1) != current:
        raise key_changed()
    return current
