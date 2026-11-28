"""Test : docker-compose.yml doit définir SD_PRODUCTION=1 pour le service backend.

La garde assert_test_mode_not_in_production() ne se déclenche que si
SD_PRODUCTION=1. Sans cette variable dans le déploiement Docker, la garde
n'est jamais active en production et SD_TEST_MODE=1 passerait silencieusement.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = REPO_ROOT / "docker-compose.yml"


def _backend_block() -> str:
    """Extrait le bloc YAML du service « backend » (entre « backend: » et le
    service suivant ou le prochain niveau supérieur)."""
    lines = COMPOSE.read_text().splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith("  backend:"):
            start = i
            break
    assert start is not None, "service « backend » introuvable dans docker-compose.yml"
    end = len(lines)
    for i in range(start + 1, len(lines)):
        stripped = lines[i].strip()
        if not stripped:
            continue
        # Fin du service : ligne top-level (indent 0) ou autre service (indent 2)
        indent = len(lines[i]) - len(lines[i].lstrip())
        if indent == 0 or (indent == 2 and stripped.endswith(":")):
            end = i
            break
    return "\n".join(lines[start:end])


def test_docker_compose_sets_sd_production_for_backend():
    block = _backend_block()
    # Liste (- SD_PRODUCTION=1) ou mapping (SD_PRODUCTION: "1" / SD_PRODUCTION: 1)
    assert (
        "SD_PRODUCTION=1" in block
        or 'SD_PRODUCTION: "1"' in block
        or "SD_PRODUCTION: '1'" in block
        or "SD_PRODUCTION: 1" in block
    ), (
        "docker-compose.yml doit définir SD_PRODUCTION=1 pour le service backend "
        "(garde SD_TEST_MODE vs production ne s'active que via cette variable).\n"
        f"Bloc backend :\n{block}"
    )
