"""Migration 0024 : suppression du module élections.

1. Base neuve → alembic upgrade jusqu'à 20261125_0001 (avant 0024)
2. Insertion de données d'élection + permission « elections » + module activé
3. alembic upgrade head → tables supprimées, permission et module retirés
4. downgrade -1 puis upgrade head → aller-retour sans erreur (idempotence)
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import sqlalchemy as sa

BACKEND = Path(__file__).resolve().parent.parent
ELECTION_TABLES = {"elections", "election_candidates", "election_ballots", "election_vote_tallies"}


def _alembic(env, *args):
    r = subprocess.run([sys.executable, "-m", "alembic", *args],
                       cwd=str(BACKEND), env=env, capture_output=True, text=True)
    assert r.returncode == 0, f"alembic {' '.join(args)} failed: {r.stderr}"
    return r


def test_migration_0024_drops_elections():
    fd, path = tempfile.mkstemp(suffix=".db", prefix="sd_migration_0024_")
    os.close(fd)
    try:
        db_url = f"sqlite:///{path}"
        env = os.environ.copy()
        env["SD_DATABASE_URL"] = db_url

        _alembic(env, "upgrade", "20261125_0001_encrypt_smtp_password")

        engine = sa.create_engine(db_url)
        with engine.begin() as c:
            assert ELECTION_TABLES <= set(sa.inspect(c).get_table_names())
            c.execute(sa.text(
                "INSERT INTO organizations (id, name, slug, employee_count, enabled_modules) "
                "VALUES (1, 'Org', 'org', 50, :m)"), {"m": json.dumps(["elections", "notices"])})
            c.execute(sa.text(
                "INSERT INTO role_permissions (organization_id, role_key, module, level) VALUES "
                "(1, 'itm', 'elections', 'read'), (1, 'itm', 'compliance', 'read')"))
            c.execute(sa.text(
                "INSERT INTO elections (id, organization_id, title, election_date, status, "
                "derogation_motivated, created_by_id) "
                "VALUES (1, 1, 'E', '2027-02-15', 'announced', 0, 1)"))
            c.execute(sa.text(
                "INSERT INTO election_candidates (id, election_id, full_name, list_label, "
                "declared_not_excluded) VALUES (1, 1, 'X', 'L', 1)"))
        engine.dispose()

        _alembic(env, "upgrade", "head")

        engine = sa.create_engine(db_url)
        with engine.connect() as c:
            tables = set(sa.inspect(c).get_table_names())
            assert not (ELECTION_TABLES & tables)
            assert "election_votes" not in tables
            mods = c.execute(sa.text("SELECT enabled_modules FROM organizations WHERE id = 1")).scalar()
            assert json.loads(mods) == ["notices"]
            perms = [r[0] for r in c.execute(sa.text("SELECT module FROM role_permissions"))]
            assert perms == ["compliance"]
        engine.dispose()

        # aller-retour : downgrade recrée des tables vides, upgrade les supprime à nouveau
        _alembic(env, "downgrade", "20261125_0001_encrypt_smtp_password")
        engine = sa.create_engine(db_url)
        with engine.connect() as c:
            assert ELECTION_TABLES <= set(sa.inspect(c).get_table_names())
        engine.dispose()
        _alembic(env, "upgrade", "head")
        r = _alembic(env, "current")
        assert "(head)" in r.stdout
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
