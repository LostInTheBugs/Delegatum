"""safety register chain: one successor per link (organization_id, prev_hash)

Revision ID: 20261210_0025_register_chain_unique_link
Revises: 20261209_0024_drop_elections
Create Date: 2026-12-10

Audit CODE-02 : sur PostgreSQL ou avec plusieurs workers, deux ajouts
simultanés au registre sécurité/santé pouvaient lire le même dernier maillon
et créer une branche dans la chaîne d'intégrité. L'index unique
(organization_id, prev_hash) rend cette situation impossible : le second
ajout concurrent échoue au lieu de corrompre la chaîne.

Idempotente. Si la base contient DÉJÀ une branche (deux événements avec le
même prev_hash dans une organisation), l'index ne peut pas être créé : la
migration le signale et continue sans lui, car la chaîne existante ne doit
jamais être réécrite. Le rapport d'intégrité montre alors la rupture.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261210_0025_register_chain_unique_link"
down_revision = "20261209_0024_drop_elections"
branch_labels = None
depends_on = None

_TABLE = "safety_register_events"
_INDEX = "uq_safety_register_events_org_prev"


def _index_exists(bind) -> bool:
    return any(ix["name"] == _INDEX for ix in sa.inspect(bind).get_indexes(_TABLE))


def upgrade() -> None:
    bind = op.get_bind()
    if _TABLE not in sa.inspect(bind).get_table_names() or _index_exists(bind):
        return
    forks = bind.execute(sa.text(
        f"SELECT organization_id, prev_hash, COUNT(*) FROM {_TABLE} "
        "GROUP BY organization_id, prev_hash HAVING COUNT(*) > 1"
    )).fetchall()
    if forks:
        print(f"[migration 0025] ATTENTION : {len(forks)} branche(s) existante(s) dans la chaîne du "
              "registre — index unique NON créé. Vérifiez /api/safety-register/integrity.")
        return
    op.create_index(_INDEX, _TABLE, ["organization_id", "prev_hash"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    if _TABLE in sa.inspect(bind).get_table_names() and _index_exists(bind):
        op.drop_index(_INDEX, table_name=_TABLE)
