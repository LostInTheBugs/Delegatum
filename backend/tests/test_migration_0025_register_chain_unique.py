"""Migration 20261210_0025 : index unique (organization_id, prev_hash) sur la chaîne du registre."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import sqlalchemy as sa

BACKEND = Path(__file__).resolve().parents[1]
INDEX = "uq_safety_register_events_org_prev"


def _alembic(env, *args):
    r = subprocess.run([sys.executable, "-m", "alembic", *args],
                       cwd=str(BACKEND), env=env, capture_output=True, text=True)
    assert r.returncode == 0, f"alembic {' '.join(args)} failed: {r.stderr}"
    return r


def _indexes(url):
    engine = sa.create_engine(url)
    with engine.connect() as c:
        names = {ix["name"] for ix in sa.inspect(c).get_indexes("safety_register_events")}
    engine.dispose()
    return names


def _db():
    fd, path = tempfile.mkstemp(suffix=".db", prefix="sd_migration_0025_")
    os.close(fd)
    env = os.environ.copy()
    env["SD_DATABASE_URL"] = f"sqlite:///{path}"
    return path, env


def test_migration_0025_creates_and_drops_index():
    path, env = _db()
    try:
        url = env["SD_DATABASE_URL"]
        _alembic(env, "upgrade", "head")
        assert INDEX in _indexes(url)
        _alembic(env, "downgrade", "20261209_0024_drop_elections")
        assert INDEX not in _indexes(url)
        _alembic(env, "upgrade", "head")
        assert INDEX in _indexes(url)
    finally:
        os.unlink(path)


def test_migration_0025_skips_index_when_chain_already_forked():
    """Une branche existante n'est jamais réécrite : l'index n'est pas créé, la migration passe."""
    path, env = _db()
    try:
        url = env["SD_DATABASE_URL"]
        _alembic(env, "upgrade", "20261209_0024_drop_elections")
        engine = sa.create_engine(url)
        with engine.begin() as c:
            c.execute(sa.text("INSERT INTO organizations (id, name, slug, employee_count) VALUES (1, 'O', 'o', 50)"))
            for i in (1, 2):
                c.execute(sa.text(
                    "INSERT INTO safety_register_events (id, organization_id, action, at, payload_json, "
                    "prev_hash, event_hash) VALUES (:i, 1, 'create', '2026-01-01', '{}', :p, :h)"),
                    {"i": i, "p": "0" * 64, "h": str(i) * 64})
        engine.dispose()
        r = _alembic(env, "upgrade", "head")
        assert "branche" in r.stdout
        assert INDEX not in _indexes(url)
    finally:
        os.unlink(path)
