from pydantic import BaseModel, Field, field_validator
import base64
import json


class CreateVaultRequest(BaseModel):
    """Create a vault: client sends its key envelope. Server never sees secrets in clear."""
    wrapped_dek: str   # base64-encoded AES-GCM(KEK, DEK) — 48 bytes
    nonce: str         # base64-encoded 12-byte nonce
    kdf_salt: str      # base64-encoded 16-byte KDF salt
    kdf_params: str    # JSON string: {"algo":"argon2id","m":65536,"t":3,"p":1}
    dek_version: int | None = None  # version de la DEK enveloppée (absente : 1)

    @field_validator("wrapped_dek")
    @classmethod
    def validate_wrapped_dek(cls, v: str) -> str:
        raw = base64.b64decode(v)
        if len(raw) < 48:
            raise ValueError(f"wrapped_dek too short: {len(raw)} bytes (expected ≥ 48)")
        return v

    @field_validator("nonce")
    @classmethod
    def validate_nonce(cls, v: str) -> str:
        raw = base64.b64decode(v)
        if len(raw) != 12:
            raise ValueError(f"nonce: expected 12 bytes, got {len(raw)}")
        return v

    @field_validator("kdf_salt")
    @classmethod
    def validate_salt(cls, v: str) -> str:
        raw = base64.b64decode(v)
        if len(raw) != 16:
            raise ValueError(f"kdf_salt: expected 16 bytes, got {len(raw)}")
        return v

    @field_validator("kdf_params")
    @classmethod
    def validate_kdf_params(cls, v: str) -> str:
        try:
            parsed = json.loads(v)
        except json.JSONDecodeError:
            raise ValueError("kdf_params: invalid JSON")
        if not isinstance(parsed, dict):
            raise ValueError("kdf_params: must be a JSON object")
        return v


class ReplaceKeyRequest(BaseModel):
    """Replace own key envelope (password change: re-wraps client-side)."""
    wrapped_dek: str
    nonce: str
    kdf_salt: str
    kdf_params: str
    dek_version: int | None = None

    @field_validator("wrapped_dek")
    @classmethod
    def validate_wrapped_dek(cls, v: str) -> str:
        raw = base64.b64decode(v)
        if len(raw) < 48:
            raise ValueError(f"wrapped_dek too short: {len(raw)} bytes (expected ≥ 48)")
        return v

    @field_validator("nonce")
    @classmethod
    def validate_nonce(cls, v: str) -> str:
        raw = base64.b64decode(v)
        if len(raw) != 12:
            raise ValueError(f"nonce: expected 12 bytes, got {len(raw)}")
        return v

    @field_validator("kdf_salt")
    @classmethod
    def validate_salt(cls, v: str) -> str:
        raw = base64.b64decode(v)
        if len(raw) != 16:
            raise ValueError(f"kdf_salt: expected 16 bytes, got {len(raw)}")
        return v

    @field_validator("kdf_params")
    @classmethod
    def validate_kdf_params(cls, v: str) -> str:
        try:
            json.loads(v)
        except json.JSONDecodeError:
            raise ValueError("kdf_params: invalid JSON")
        return v


class VaultKeyResponse(BaseModel):
    """The key envelope as stored on the server — opaque blobs, no secrets."""
    wrapped_dek: str   # base64
    nonce: str         # base64
    kdf_salt: str      # base64
    kdf_params: str    # JSON
    dek_version: int
    recovery_enabled: bool = False


class OwnVaultKeyResponse(VaultKeyResponse):
    """Own envelope, plus the recovery envelope when a recovery key is set."""
    recovery_wrapped_dek: str | None = None
    recovery_nonce: str | None = None
    recovery_kdf_salt: str | None = None
    recovery_kdf_params: str | None = None


class JoinVaultEnvelopeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=255)


class VaultStatusResponse(BaseModel):
    enabled: bool
    has_key: bool
    dek_version: int | None
    recovery_enabled: bool = False


class RecoveryKeyRequest(BaseModel):
    """Enveloppe de récupération — la clé elle-même ne quitte jamais le client."""
    wrapped_dek: str  # base64 — AES-GCM(KEK_recovery, DEK)
    nonce: str        # base64 — 12 octets
    kdf_salt: str     # base64 — 16 octets
    kdf_params: str   # JSON — {"algo":"pbkdf2","iterations":210000,"hash":"SHA-256"}
    dek_version: int | None = None


class GrantKeyRequest(CreateVaultRequest):
    # True : remplace l'accès d'un membre qui a perdu son mot de passe ou son code.
    replace: bool = False


# ── Changement de la clé du coffre ─────────────────────────────────


class RotationSource(BaseModel):
    """Section chiffrée à rechiffrer."""
    id: int
    minute_id: int
    meeting_title: str | None = None
    content: str  # base64
    nonce: str    # base64


class RotationMember(BaseModel):
    user_id: int
    full_name: str


class RotationMaterial(BaseModel):
    dek_version: int
    sections: list[RotationSource]
    members: list[RotationMember]  # autres membres à qui rendre l'accès
    pending_invitations: int       # invitations qui perdront l'accès au coffre


class RotatedSection(BaseModel):
    id: int
    previous_nonce: str  # base64 — prouve que la section n'a pas changé entre-temps
    content: str
    nonce: str
    content_digest: str


class RotatedMemberKey(CreateVaultRequest):
    user_id: int


class RotationRecoveryKey(CreateVaultRequest):
    """Mêmes champs et contrôles de taille que l'enveloppe d'un membre (KDF : PBKDF2)."""


class RotateVaultRequest(BaseModel):
    dek_version: int  # version remplacée
    own_key: CreateVaultRequest
    recovery_key: RotationRecoveryKey
    members: list[RotatedMemberKey]
    sections: list[RotatedSection]
