"""Email & secure-share models.

Architecture (validée Fred, 2026-08-13) : une outbox unique alimentée par les
événements de l'app (convocation, PV → direction, PV → DP, invitation,
rappel), transportée selon le mode configuré par l'organisation :

  - 'eml'      : génération de fichiers .eml (RFC 5322) téléchargeables —
                 cas « serveur interne sans accès SMTP ».
  - 'smtp'     : envoi direct via un serveur SMTP (auth ou non, STARTTLS/SSL).
  - 'external' : export JSON consommé par une CLI standalone (email_sender.py)
                 qui peut tourner sur une machine tierce.
  - 'mailbox'  : réservé (mode 4 — webmail local intégré), non implémenté.
                 Le champ transport reste extensible.

Le clair des PV ne transite JAMAIS par le serveur : l'envoi du PV vers la
direction passe par un MinuteShareLink — le client (coffre déverrouillé)
rechiffre les sections partagées sous une clé à usage unique, enveloppe cette
clé sous un code de lecture, et la direction déchiffre dans SON navigateur à
partir du code. La clé du coffre n'est jamais partagée.
"""
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Text, JSON, Enum as SAEnum, event
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum

from app.core.crypto import decrypt_secret, encrypt_secret, needs_migration
from app.core.database import Base


class TransportMode(str, enum.Enum):
    eml = "eml"
    smtp = "smtp"
    external = "external"
    mailbox = "mailbox"  # réservé (mode 4)


class EmailEventType(str, enum.Enum):
    meeting_invite = "meeting_invite"
    meeting_reminder = "meeting_reminder"
    minutes_direction = "minutes_direction"
    minutes_dp = "minutes_dp"
    member_invite = "member_invite"
    consultation_created = "consultation_created"
    consultation_reminder = "consultation_reminder"
    compliance_reminder = "compliance_reminder"
    register_seal = "register_seal"
    test = "test"


class EmailStatus(str, enum.Enum):
    ready = "ready"
    sent = "sent"
    failed = "failed"
    cancelled = "cancelled"


class EmailConfig(Base):
    """Configuration des notifications par organisation (une seule ligne)."""

    __tablename__ = "email_configs"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, unique=True, index=True)
    enabled = Column(Boolean, default=False, nullable=False)
    transport_mode = Column(SAEnum(TransportMode), default=TransportMode.eml, nullable=False)

    # Expéditeur (identité affichée dans les emails)
    from_name = Column(String(200), nullable=True)
    from_email = Column(String(300), nullable=True)
    reply_to = Column(String(300), nullable=True)
    signature = Column(Text, nullable=True)

    # SMTP (mode smtp)
    smtp_host = Column(String(300), nullable=True)
    smtp_port = Column(Integer, default=587, nullable=False)
    smtp_user = Column(String(300), nullable=True)
    _smtp_password = Column(String(500), nullable=True)  # chiffré AES-256-GCM (nom interne, ne pas utiliser directement)
    smtp_use_tls = Column(Boolean, default=True, nullable=False)   # STARTTLS (port 587)
    smtp_use_ssl = Column(Boolean, default=False, nullable=False)  # SSL direct (port 465)

    @property
    def smtp_password(self) -> str | None:
        """Mot de passe SMTP déchiffré (lecture seule).

        Les appels écriture doivent utiliser le setter.
        """
        raw: str | None = getattr(self, "_smtp_password", None)
        if raw is None:
            return None
        # Si encore en clair (migration en cours ou import manuel),
        # on le retourne tel quel — le setter le chiffrera au prochain update.
        if needs_migration(raw):
            return raw
        return decrypt_secret(raw)

    @smtp_password.setter
    def smtp_password(self, value: str | None) -> None:
        """Stocke le mot de passe chiffré.

        Si *value* est déjà chiffré (format nonce:ciphertext), il n'est
        pas re-chiffré — pratique pour les réécritures.
        """
        if value is None:
            self._smtp_password = None  # type: ignore[assignment]
        elif needs_migration(value):
            self._smtp_password = encrypt_secret(value)  # type: ignore[assignment]
        else:
            # Déjà au format chiffré → stockage direct
            self._smtp_password = value  # type: ignore[assignment]

    # Adresse email de la direction (reçoit convocations et PV partagés)
    direction_email = Column(String(300), nullable=True)

    # Rappels
    remind_days_before = Column(Integer, default=3, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    organization = relationship("Organization")


class EmailOutbox(Base):
    """File de sortie des messages. Un pipeline, plusieurs transports."""

    __tablename__ = "email_outbox"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    event_type = Column(SAEnum(EmailEventType), nullable=False)
    transport = Column(SAEnum(TransportMode), nullable=False)  # copié du config à l'enqueue

    recipient_name = Column(String(300), nullable=True)
    recipient_email = Column(String(300), nullable=False)
    lang = Column(String(8), default="fr", nullable=False)

    subject = Column(String(500), nullable=False)
    body_html = Column(Text, nullable=False)
    body_text = Column(Text, nullable=False)

    # Métadonnées de contexte (meeting_id, minute_id, token, invite code, …)
    payload = Column(JSON, nullable=True)

    status = Column(SAEnum(EmailStatus), default=EmailStatus.ready, nullable=False, index=True)
    attempts = Column(Integer, default=0, nullable=False)
    last_error = Column(Text, nullable=True)

    # Mode eml : fichier généré sur disque (volume emails/)
    eml_path = Column(String(500), nullable=True)
    # Mode external : exporté une fois (évite les doublons d'export)
    exported_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    sent_at = Column(DateTime(timezone=True), nullable=True)

    organization = relationship("Organization")

    @property
    def event_key(self) -> str:
        """Clé d'idempotence (un seul rappel/convocation par cible)."""
        return f"{self.organization_id}:{self.event_type}:{self.recipient_email}:{self.payload or {}}"


class MinuteShareLink(Base):
    """Lien sécurisé de lecture d'un PV pour la direction (sans compte).

    Chaque lien a sa propre clé aléatoire. Le serveur ne détient que cette clé
    chiffrée sous le code de lecture (`envelope`) et la copie des sections
    partagées, rechiffrée sous cette clé (`content`). Le destinataire
    n'obtient donc jamais la clé du coffre. Un lien sans copie (créé par une
    version antérieure) n'est plus lisible.
    """

    __tablename__ = "minute_share_links"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    minute_id = Column(Integer, ForeignKey("minutes.id"), nullable=False, index=True)
    token = Column(String(64), nullable=False, unique=True, index=True)
    # Enveloppe : {"algo":"argon2id","salt":b64,"nonce":b64,"wrapped":b64}
    # Clé dérivée du code de lecture côté client (mêmes params que le coffre).
    envelope = Column(Text, nullable=False)
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)
    last_viewed_at = Column(DateTime(timezone=True), nullable=True)
    revoked = Column(Boolean, default=False, nullable=False)

    minute = relationship("Minute")
    created_by = relationship("User")
    content = relationship("MinuteShareContent", uselist=False, cascade="all, delete-orphan")


class MinuteShareContent(Base):
    """Copie des sections partagées, figée à la création du lien.

    Table séparée (et non colonne) : l'application de bureau crée les tables
    manquantes au démarrage, mais n'exécute pas les migrations.
    """

    __tablename__ = "minute_share_contents"

    id = Column(Integer, primary_key=True)
    link_id = Column(Integer, ForeignKey("minute_share_links.id"), nullable=False, unique=True, index=True)
    # [{position, title, content: b64 AES-256-GCM, nonce: b64}]
    sections = Column(JSON, nullable=False)
