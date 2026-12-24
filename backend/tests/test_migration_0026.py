"""Migration 20261224_0026 : liens de partage, droits des salariés, PV orphelins, codes MFA."""

import os
import subprocess
import sys

import sqlalchemy as sa

from tests.test_migration_0025_register_chain_unique import BACKEND, _alembic, _db

PREVIOUS = "20261210_0025_register_chain_unique_link"

SEED = """
INSERT INTO organizations (id, name, slug, employee_count) VALUES (1,'O','o',50),(2,'P','p',50),(3,'Q','q',50);
INSERT INTO users (id,email,password_hash,first_name,last_name,delegue_status,delegue_role,role,token_version,account_type,organization_id)
 VALUES (1,'a@x.lu','x','A','A','titulaire','president','admin',0,'delegation',1);
INSERT INTO meetings (id,title,date,status,created_by_id,organization_id,created_at) VALUES
 (1,'Normale','2026-01-10','held',1,1,'2026-01-01 10:00:00'),
 (2,'Numéro repris','2026-05-10','planned',1,1,'2026-05-01 10:00:00'),
 (3,'Repris et modifié','2026-05-10','planned',1,1,'2026-05-01 10:00:00');
INSERT INTO minutes (id,meeting_id,organization_id,status,is_encrypted,created_by_id,created_at,updated_at) VALUES
 (1,1,1,'valide',0,1,'2026-01-11 10:00:00','2026-01-11 10:00:00'),
 (2,2,1,'valide',0,1,'2026-02-01 10:00:00','2026-02-02 10:00:00'),
 (3,3,1,'brouillon',0,1,'2026-02-01 10:00:00','2026-05-02 10:00:00'),
 (4,9,1,'valide',0,1,'2026-03-01 10:00:00','2026-03-01 10:00:00');
INSERT INTO minute_share_links (id,organization_id,minute_id,token,envelope,created_by_id,revoked) VALUES (1,1,1,'t','{"wrapped":"DEK"}',1,0);
INSERT INTO role_permissions (organization_id,role_key,module,level) VALUES
 (1,'salarie','meetings','write'),(1,'salarie','notices','write'),(1,'salarie','consultations','read'),
 (1,'delegue','meetings','write'),
 (2,'salarie','meetings','read'),(2,'salarie','legal','read');
"""


def test_migration_0026(capfd):
    path, env = _db()
    try:
        _alembic(env, "upgrade", PREVIOUS)
        engine = sa.create_engine(env["SD_DATABASE_URL"])
        with engine.begin() as c:
            for statement in SEED.split(";\n"):
                if statement.strip():
                    c.exec_driver_sql(statement)

        out = _alembic(env, "upgrade", "head").stdout
        assert "PV n° 3" in out  # signalé, pas déplacé

        def rows(sql):
            with engine.connect() as c:
                return [tuple(r) for r in c.exec_driver_sql(sql)]

        assert rows("SELECT revoked, envelope FROM minute_share_links") == [(1, "{}")]
        assert rows("SELECT organization_id, role_key, module, level FROM role_permissions ORDER BY id") == [
            (1, "salarie", "meetings", "none"), (1, "salarie", "notices", "read"),
            (1, "salarie", "consultations", "read"),  # choix de l'administrateur : gardé
            (1, "delegue", "meetings", "write"),
            (2, "salarie", "meetings", "none"), (2, "salarie", "legal", "read"),
        ]
        assert rows("SELECT m.id, m.meeting_id, r.title FROM minutes m JOIN meetings r ON r.id = m.meeting_id ORDER BY m.id") == [
            (1, 1, "Normale"),
            (2, 10, "Réunion supprimée (PV n° 2 récupéré)"),
            (3, 3, "Repris et modifié"),
            (4, 11, "Réunion supprimée (PV n° 4 récupéré)"),
        ]
        assert rows("SELECT updated_at FROM minutes WHERE id = 2")[0][0].startswith("2026-02-02")

        # Rejouée, elle ne change plus rien
        _alembic(env, "downgrade", PREVIOUS)
        _alembic(env, "upgrade", "head")
        assert len(rows("SELECT id FROM meetings")) == 5
        assert rows("SELECT * FROM mfa_backup_codes") == []
        # Lisible par l'application (types de dates et d'énumérations)
        from sqlalchemy.orm import Session
        from app.models.minute import Minute
        with Session(engine) as s:
            assert s.get(Minute, 2).meeting.status.value == "held"
        engine.dispose()
    finally:
        os.unlink(path)


def _start_app_once(env):
    code = "from app.core.database import init_db; init_db()"
    r = subprocess.run([sys.executable, "-c", code], cwd=str(BACKEND), env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_fresh_install_can_be_upgraded():
    """Installation du README : l'application crée la base, puis « alembic upgrade head »."""
    path, env = _db()
    try:
        _start_app_once(env)
        assert "(head)" in _alembic(env, "current").stdout
        _alembic(env, "upgrade", "head")
    finally:
        os.unlink(path)


def test_older_install_without_history_can_be_upgraded():
    path, env = _db()
    try:
        _start_app_once(env)
        engine = sa.create_engine(env["SD_DATABASE_URL"])
        with engine.begin() as c:
            for table in ("alembic_version", "mfa_backup_codes", "minute_share_contents"):
                c.exec_driver_sql(f"DROP TABLE {table}")
        assert "reprise" in _alembic(env, "upgrade", "head").stdout
        with engine.connect() as c:
            assert {"mfa_backup_codes", "minute_share_contents"} <= set(sa.inspect(c).get_table_names())
        engine.dispose()
        assert "(head)" in _alembic(env, "current").stdout
    finally:
        os.unlink(path)


def test_reset_mfa_script_runs_on_its_own():
    """Lancé seul dans le conteneur, sans que l'application soit chargée."""
    path, env = _db()
    try:
        _start_app_once(env)
        r = subprocess.run([sys.executable, "scripts/reset_mfa.py", "personne@x.lu"],
                           cwd=str(BACKEND), env=env, capture_output=True, text=True)
        assert r.returncode == 1 and "Aucun compte" in r.stdout, r.stderr
    finally:
        os.unlink(path)
