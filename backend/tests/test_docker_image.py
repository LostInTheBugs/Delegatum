"""Contenu de l'image du backend (la construction réelle est testée par la CI)."""

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_dockerfile_keeps_the_app_package():
    lines = [line.strip() for line in (BACKEND / "Dockerfile").read_text(encoding="utf-8").splitlines()]
    assert "COPY . ." in lines
    assert not any(line.startswith("COPY app") for line in lines)
    assert not any("SECRET_KEY=" in line and not line.startswith("#") for line in lines)


def test_dockerignore_keeps_runtime_files_and_drops_local_data():
    ignored = {line.strip().rstrip("/") for line in (BACKEND / ".dockerignore").read_text(encoding="utf-8").splitlines()}
    assert {".env", "*.db", "data", "tests"} <= ignored
    assert not {"app", "alembic", "alembic.ini", "scripts"} & ignored
