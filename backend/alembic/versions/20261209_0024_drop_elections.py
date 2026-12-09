"""drop the social-elections module (tables, permissions, module flag)

Revision ID: 20261209_0024_drop_elections
Revises: 20261125_0001_encrypt_smtp_password
Create Date: 2026-12-09

Le module « Élections » (scrutin électronique) est retiré de Delegatum :
les instructions de l'ITM imposent un scrutin secret à l'urne pour les
élections sociales (L.413-1 à L.413-6), et le secret du vote électronique
n'a jamais été validé par un audit indépendant.

Cette migration :
- supprime les tables election_vote_tallies, election_votes (héritée),
  election_ballots, election_candidates et elections, dans l'ordre des
  clés étrangères ;
- supprime le type ENUM PostgreSQL « electionstatus » ;
- retire le module « elections » de la matrice role_permissions et de la
  liste organizations.enabled_modules.

Idempotente : chaque étape vérifie l'existence de l'objet avant d'agir.

⚠️ Les données d'élection sont DÉFINITIVEMENT supprimées. Le downgrade
recrée des tables vides (schéma de 20261124_0023) mais ne restaure aucune
donnée : faire une sauvegarde de la base avant la mise à jour si ces
données doivent être conservées.
"""

import json

import sqlalchemy as sa

from alembic import op

revision = "20261209_0024_drop_elections"
down_revision = "20261125_0001_encrypt_smtp_password"
branch_labels = None
depends_on = None

# Ordre compatible avec les clés étrangères (enfants d'abord).
_ELECTION_TABLES = (
    "election_vote_tallies",
    "election_votes",
    "election_ballots",
    "election_candidates",
    "elections",
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _strip_elections_module(bind) -> None:
    """Retire « elections » des listes JSON organizations.enabled_modules."""
    rows = bind.execute(sa.text(
        "SELECT id, enabled_modules FROM organizations WHERE enabled_modules IS NOT NULL"
    )).fetchall()
    for org_id, raw in rows:
        try:
            mods = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(mods, list) or "elections" not in mods:
            continue
        mods = [m for m in mods if m != "elections"]
        bind.execute(
            sa.text("UPDATE organizations SET enabled_modules = :mods WHERE id = :id"),
            {"mods": json.dumps(mods), "id": org_id},
        )


def upgrade() -> None:
    bind = op.get_bind()
    existing = _tables()

    for table in _ELECTION_TABLES:
        if table in existing:
            op.drop_table(table)

    if bind.dialect.name == "postgresql":
        op.execute("DROP TYPE IF EXISTS electionstatus")

    if "role_permissions" in existing:
        bind.execute(sa.text("DELETE FROM role_permissions WHERE module = 'elections'"))

    if "organizations" in existing:
        _strip_elections_module(bind)


def downgrade() -> None:
    """Recrée des tables vides — les données supprimées ne sont pas restaurées."""
    existing = _tables()
    status_enum = sa.Enum("announced", "voting", "closed", name="electionstatus")

    if "elections" not in existing:
        op.create_table(
            "elections",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("election_date", sa.DateTime(timezone=True), nullable=False),
            sa.Column("candidate_deadline", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", status_enum, nullable=False),
            sa.Column("derogation_motivated", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("derogation_reason", sa.String(length=2000), nullable=True),
            sa.Column("notes", sa.String(length=1000), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_elections_organization_id", "elections", ["organization_id"])
    if "election_candidates" not in existing:
        op.create_table(
            "election_candidates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("election_id", sa.Integer(), sa.ForeignKey("elections.id"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("full_name", sa.String(length=200), nullable=False),
            sa.Column("list_label", sa.String(length=200), nullable=False),
            sa.Column("birth_date", sa.DateTime(timezone=True), nullable=True),
            sa.Column("hire_date", sa.DateTime(timezone=True), nullable=True),
            sa.Column("declared_not_excluded", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_election_candidates_election_id", "election_candidates", ["election_id"])
    if "election_ballots" not in existing:
        op.create_table(
            "election_ballots",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("election_id", sa.Integer(), sa.ForeignKey("elections.id"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("cast_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("election_id", "user_id", name="uq_ballots_election_user"),
        )
        op.create_index("ix_election_ballots_election_id", "election_ballots", ["election_id"])
        op.create_index("ix_election_ballots_user_id", "election_ballots", ["user_id"])
    if "election_vote_tallies" not in existing:
        op.create_table(
            "election_vote_tallies",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("election_id", sa.Integer(), sa.ForeignKey("elections.id"), nullable=False),
            sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("election_candidates.id"),
                      nullable=False, unique=True),
            sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
        )
        op.create_index("ix_election_vote_tallies_election_id", "election_vote_tallies", ["election_id"])
