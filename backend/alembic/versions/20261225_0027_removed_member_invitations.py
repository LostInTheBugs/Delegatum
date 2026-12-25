"""cancel pending invitations of removed members

Revision ID: 20261225_0027_removed_member_invitations
Revises: 20261224_0026_share_snapshots_mfa_backup
Create Date: 2026-12-25

Une invitation réactive désormais le compte d'un membre retiré. Celles qui
étaient en attente avant cette version peuvent dater d'avant le retrait : elles
sont annulées, avec leur enveloppe de coffre. Idempotente.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261225_0027_removed_member_invitations"
down_revision = "20261224_0026_share_snapshots_mfa_backup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if not {"users", "invitations"} <= tables:
        return
    yes, no = (sa.bindparam(k, v, sa.Boolean()) for k, v in (("yes", True), ("no", False)))
    ids = [r.id for r in bind.execute(sa.text(
        "SELECT i.id FROM invitations i JOIN users u "
        "ON u.organization_id = i.organization_id AND lower(u.email) = lower(i.email) "
        "WHERE i.is_used = :no AND u.is_active = :no"
    ).bindparams(no))]
    for invitation_id in ids:
        if "vault_keys" in tables:
            bind.execute(sa.text("DELETE FROM vault_keys WHERE invitation_id = :i"), {"i": invitation_id})
        bind.execute(sa.text("UPDATE invitations SET is_used = :yes WHERE id = :i").bindparams(yes),
                     {"i": invitation_id})
    if ids:
        print(f"[migration 0027] {len(ids)} invitation(s) de membres retirés annulée(s).")


def downgrade() -> None:
    # Les invitations annulées ne sont pas rétablies.
    pass
