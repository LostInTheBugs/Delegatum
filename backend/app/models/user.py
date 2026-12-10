from sqlalchemy import Column, Integer, String, Boolean, Float, DateTime, ForeignKey, Enum as SAEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum

from app.core.database import Base


class UserRole(str, enum.Enum):
    admin = "admin"
    member = "member"


class AccountType(str, enum.Enum):
    """Type de compte pour les droits RBAC."""
    delegation = "delegation"        # comportement actuel (tous les comptes existants)
    salarie_designe = "salarie_designe"
    rh = "rh"
    itm = "itm"
    police = "police"


class DelegueStatus(str, enum.Enum):
    titulaire = "titulaire"
    suppleant = "suppleant"
    employe = "employe"


class DelegueRole(str, enum.Enum):
    president = "president"
    vice_president = "vice_president"
    secretaire = "secretaire"
    membre = "membre"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)

    delegue_status = Column(SAEnum(DelegueStatus), default=DelegueStatus.titulaire, nullable=False)
    delegue_role = Column(SAEnum(DelegueRole), default=DelegueRole.membre, nullable=False)

    role = Column(SAEnum(UserRole), default=UserRole.member, nullable=False)
    is_active = Column(Boolean, default=True)
    # Version de sécurité des jetons : incrémentée pour révoquer TOUS les
    # jetons d'un compte (retrait de membre, compte compromis). Le JWT porte
    # `ver` ; get_current_user refuse toute différence.
    token_version = Column(Integer, default=0, nullable=False)

    # MFA (TOTP)
    totp_secret = Column(String(64), nullable=True)
    totp_enabled = Column(Boolean, default=False)
    # Verrouillage anti brute-force TOTP
    totp_failed_attempts = Column(Integer, default=0)
    totp_locked_until = Column(DateTime(timezone=True), nullable=True)

    # Photo de profil
    avatar_url = Column(String(500), nullable=True)

    # Langue préférée
    language = Column(String(5), default="fr")  # fr, en, de, pt

    # Crédit d'heures mensuel (pour le suivi des heures de mandat)
    # Obsolète depuis 2026.12.002 : le crédit L.415-5 est collectif (Organization.weekly_credit_hours),
    # plus un forfait de 20 h par délégué. Colonne conservée pour compatibilité.
    monthly_credit_hours = Column(Float, default=20.0)

    # Désignations spéciales (Art. L.414-2 et L.414-3)
    is_delegue_securite_sante = Column(Boolean, default=False)
    is_delegue_egalite = Column(Boolean, default=False)
    is_first_mandate = Column(Boolean, default=False)  # primo-élu : +16h congé-formation L.415-9

    # Type de compte (RBAC) : délégation (comportement actuel) ou extérieur
    account_type = Column(SAEnum(AccountType), default=AccountType.delegation, nullable=False)
    # Date d'expiration de l'accès pour les comptes extérieurs (NULL = permanent)
    access_expires_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False)
    organization = relationship("Organization", back_populates="members")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"
