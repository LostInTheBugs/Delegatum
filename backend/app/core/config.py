from pydantic_settings import BaseSettings
from functools import lru_cache
import os


class Settings(BaseSettings):
    app_name: str = "Delegatum"
    database_url: str = "sqlite:///./staff_delegation.db"
    secret_key: str = "change-me-in-production-use-openssl-rand-hex-32"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24  # 24 hours
    invitation_code_length: int = 8
    instance_profile: str = "dp"
    data_dir: str = "./data"
    instance_admin_emails: str = ""
    update_loop: bool = True

    model_config = {"env_prefix": "SD_", "env_file": ".env"}


# Valeurs d'exemple connues publiquement (doc, README, anciens défauts) —
# un déploiement qui démarre avec l'une d'elles a des jetons forgeables.
EXAMPLE_SECRET_KEYS = {
    "change-me-in-production",
    "change-me-in-production-use-openssl-rand-hex-32",
}


def assert_secret_key_is_set() -> None:
    """Refuse le démarrage avec une clé de signature JWT faible ou par défaut.

    Sans cette garde, un déploiement qui oublie son `.env` tourne avec une
    clé publiquement connue → n'importe qui peut forger des jetons pour
    n'importe quel compte, y compris administrateur. Exigences : clé
    différente des valeurs d'exemple ET au moins 32 caractères.
    """
    key = get_settings().secret_key
    if key in EXAMPLE_SECRET_KEYS or len(key) < 32:
        raise RuntimeError(
            "SD_SECRET_KEY doit être définie (clé aléatoire d'au moins 32 "
            "caractères — ex. `openssl rand -hex 32`). Refus de démarrer "
            "avec la valeur par défaut : des jetons JWT seraient forgeables."
        )


def assert_instance_profile_valid() -> None:
    """Refuse le démarrage avec un profil d'instance invalide.

    Les profils valides sont : dp, sst, egalite, egalite,sst.
    """
    from app.core.modules import instance_modules

    try:
        instance_modules()
    except ValueError as exc:
        raise RuntimeError(f"SD_INSTANCE_PROFILE invalide : {exc}") from exc


def assert_test_mode_not_in_production() -> None:
    """Refuse SD_TEST_MODE=1 si l'environnement est marqué comme production.

    Le critère de production est l'absence de SD_TEST_MODE (la valeur par
    défaut de SD_TEST_MODE est « non défini » = production). On ne peut pas
    distinguer « test » de « prod » à partir de SD_INSTANCE_PROFILE car les
    deux environnements peuvent utiliser le même profil.

    Le seul signal fiable est SD_TEST_MODE lui-même :
      - SD_TEST_MODE=1  → environnement de test
      - SD_TEST_MODE non défini ou différent de 1 → production

    Si SD_PRODUCTION=1 est défini, le refus est immédiat (double garde).
    """
    if os.environ.get("SD_TEST_MODE", "0") != "1":
        # Pas en mode test, rien à vérifier
        return
    # SD_TEST_MODE=1 mais SD_PRODUCTION=1 → conflit dangereux
    if os.environ.get("SD_PRODUCTION", "0") == "1":
        raise RuntimeError(
            "SD_TEST_MODE=1 et SD_PRODUCTION=1 sont incompatibles — "
            "refus de démarrer : des paramètres de test ne doivent jamais "
            "pénétrer en production."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
