"""share snapshots, MFA backup codes, employee rights, orphan minutes

Revision ID: 20261224_0026_share_snapshots_mfa_backup
Revises: 20261210_0025_register_chain_unique_link
Create Date: 2026-12-24

1. Tables `minute_share_contents` et `mfa_backup_codes`.
2. Liens de partage antérieurs : révoqués, et leur enveloppe effacée. Elle
   contenait la clé du coffre ; un nouveau partage crée une clé à usage unique.
3. Rôle `salarie` : les droits d'écriture (valeur par défaut enregistrée en
   bloc, jamais un choix) sont ramenés aux nouveaux défauts.
4. PV dont la réunion a été supprimée : rattachés à une réunion de
   remplacement, pour redevenir consultables.

Idempotente (create_all peut avoir créé les tables avant Alembic).
"""

import sqlalchemy as sa

from alembic import op

revision = "20261224_0026_share_snapshots_mfa_backup"
down_revision = "20261210_0025_register_chain_unique_link"
branch_labels = None
depends_on = None

# Copie figée de app.core.permissions.EMPLOYEE_READ_MODULES à cette version.
_EMPLOYEE_READ = {"notices", "contact", "legal", "compliance", "members"}


def _create_tables(tables: set[str]) -> None:
    if "minute_share_contents" not in tables:
        op.create_table(
            "minute_share_contents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("link_id", sa.Integer(), sa.ForeignKey("minute_share_links.id"), nullable=False),
            sa.Column("sections", sa.JSON(), nullable=False),
        )
        op.create_index("ix_minute_share_contents_link_id", "minute_share_contents", ["link_id"], unique=True)
    if "mfa_backup_codes" not in tables:
        op.create_table(
            "mfa_backup_codes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("code_hash", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_mfa_backup_codes_id", "mfa_backup_codes", ["id"])
        op.create_index("ix_mfa_backup_codes_user_id", "mfa_backup_codes", ["user_id"])


def _revoke_legacy_links(bind) -> None:
    count = bind.execute(sa.text(
        "UPDATE minute_share_links SET revoked = :yes, envelope = '{}' "
        "WHERE id NOT IN (SELECT link_id FROM minute_share_contents)"
    ).bindparams(sa.bindparam("yes", True, sa.Boolean()))).rowcount
    if count:
        print(f"[migration 0026] {count} ancien(s) lien(s) de partage révoqué(s) : "
              "les PV concernés sont à partager à nouveau.")


def _reset_employee_rights(bind) -> None:
    rows = bind.execute(sa.text(
        "SELECT id, organization_id, module, level FROM role_permissions WHERE role_key = 'salarie'"
    )).fetchall()
    by_org: dict[int, list] = {}
    for row in rows:
        by_org.setdefault(row.organization_id, []).append(row)
    for org_rows in by_org.values():
        # Tout en lecture = défaut des profils délégué, enregistré en bloc.
        untouched_read = all(r.level == "read" for r in org_rows)
        for r in org_rows:
            if r.level == "write" or untouched_read:
                level = "read" if r.module in _EMPLOYEE_READ else "none"
                bind.execute(sa.text("UPDATE role_permissions SET level = :l WHERE id = :i"),
                             {"l": level, "i": r.id})


def _rehome_orphan_minutes(bind) -> None:
    meetings = sa.table(
        "meetings", sa.column("id", sa.Integer), sa.column("title", sa.String),
        sa.column("date", sa.DateTime), sa.column("status", sa.String),
        sa.column("direction_invited", sa.Boolean), sa.column("created_by_id", sa.Integer),
        sa.column("organization_id", sa.Integer), sa.column("created_at", sa.DateTime),
    )
    minutes = sa.table(
        "minutes", sa.column("id", sa.Integer), sa.column("meeting_id", sa.Integer),
        sa.column("organization_id", sa.Integer), sa.column("created_by_id", sa.Integer),
        sa.column("created_at", sa.DateTime), sa.column("updated_at", sa.DateTime),
    )
    rows = bind.execute(
        sa.select(
            minutes.c.id, minutes.c.organization_id, minutes.c.created_by_id, minutes.c.created_at,
            minutes.c.updated_at, meetings.c.id.label("mid"), meetings.c.created_at.label("mcreated"),
        ).select_from(minutes.outerjoin(meetings, minutes.c.meeting_id == meetings.c.id))
        .order_by(minutes.c.id)
    ).fetchall()

    next_id = max(
        bind.execute(sa.select(sa.func.max(meetings.c.id))).scalar() or 0,
        bind.execute(sa.select(sa.func.max(minutes.c.meeting_id))).scalar() or 0,
    ) + 1
    for r in rows:
        if r.mid is not None:
            # Un PV plus ancien que « sa » réunion appartenait à une réunion
            # supprimée, dont SQLite a réattribué le numéro.
            if not (r.created_at and r.mcreated and r.created_at < r.mcreated):
                continue
            if r.updated_at and r.updated_at >= r.mcreated:
                print(f"[migration 0026] ATTENTION : le PV n° {r.id} est plus ancien que sa réunion "
                      f"(n° {r.mid}) et a été modifié depuis. Il n'est pas déplacé : à vérifier.")
                continue
        bind.execute(meetings.insert().values(
            id=next_id, title=f"Réunion supprimée (PV n° {r.id} récupéré)",
            date=r.created_at, status="held", direction_invited=False,
            created_by_id=r.created_by_id, organization_id=r.organization_id, created_at=r.created_at,
        ))
        # updated_at conservé : la date du PV fait foi.
        bind.execute(minutes.update().where(minutes.c.id == r.id).values(
            meeting_id=next_id, updated_at=r.updated_at))
        print(f"[migration 0026] PV n° {r.id} : réunion supprimée, rattaché à la réunion n° {next_id}.")
        next_id += 1


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    _create_tables(tables)
    if "minute_share_links" in tables:
        _revoke_legacy_links(bind)
    if "role_permissions" in tables:
        _reset_employee_rights(bind)
    if {"minutes", "meetings"} <= tables and bind.dialect.name == "sqlite":
        # PostgreSQL refusait la suppression (clé étrangère) : rien à réparer.
        _rehome_orphan_minutes(bind)


def downgrade() -> None:
    # Les liens révoqués, les droits et les PV rattachés ne sont pas défaits.
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table in ("mfa_backup_codes", "minute_share_contents"):
        if table in tables:
            op.drop_table(table)
