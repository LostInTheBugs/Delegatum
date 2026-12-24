"""MFA obligatoire pour les comptes privilégiés (audit externe déc. 2026, SEC-03).

Un compte privilégié (administrateur de l'organisation, ou membre du bureau :
président, vice-président, secrétaire) DOIT activer la double authentification
TOTP. Tant qu'il ne l'a pas fait, son jeton ne donne accès qu'aux routes
nécessaires pour l'activer (profil, configuration MFA, déconnexion) ; toute
autre route répond 403 avec l'en-tête « X-MFA-Setup-Required: 1 ».

Désactivation (déconseillée, ex. application de bureau mono-utilisateur) :
SD_REQUIRE_PRIVILEGED_MFA=0. Exemption par organisation (ex. démo publique
aux mots de passe partagés) : SD_MFA_EXEMPT_ORGS=demo (slugs, séparés par
des virgules).
"""

import os

BUREAU_ROLES = {"president", "vice_president", "secretaire"}

# Routes accessibles à un compte privilégié sans MFA (pour pouvoir l'activer).
_ALLOWED_PREFIXES = (
    "/api/auth/me",
    "/api/dashboard",
    "/api/auth/mfa/setup",
    "/api/auth/mfa/verify",
    "/api/auth/logout",
    "/api/auth/password",
)

MFA_SETUP_DETAIL = (
    "Double authentification obligatoire pour les administrateurs et le bureau : "
    "activez-la dans Paramètres du compte."
)


def privileged_mfa_required() -> bool:
    return os.environ.get("SD_REQUIRE_PRIVILEGED_MFA", "1") != "0"


def is_privileged(user) -> bool:
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    drole = getattr(getattr(user, "delegue_role", None), "value", getattr(user, "delegue_role", None))
    return role == "admin" or drole in BUREAU_ROLES


def _exempt_org(user) -> bool:
    slugs = {s.strip() for s in os.environ.get("SD_MFA_EXEMPT_ORGS", "").split(",") if s.strip()}
    org = getattr(user, "organization", None)
    return bool(slugs) and org is not None and getattr(org, "slug", None) in slugs


def mfa_setup_required(user) -> bool:
    """True si ce compte doit encore activer le MFA avant d'utiliser l'application."""
    return (
        privileged_mfa_required()
        and is_privileged(user)
        and not bool(getattr(user, "totp_enabled", False))
        and not _exempt_org(user)
    )


def path_allowed_without_mfa(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") or path.startswith(p + "?") for p in _ALLOWED_PREFIXES)
