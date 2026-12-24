from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.core.database import Base


class MfaBackupCode(Base):
    """Code de secours MFA à usage unique (téléphone perdu ou remplacé).

    Seule une empreinte à clé (HMAC) est stockée : le code en clair n'est
    montré qu'une fois, à sa création. `used_at` non nul = code consommé.
    """

    __tablename__ = "mfa_backup_codes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    code_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    used_at = Column(DateTime(timezone=True), nullable=True)
