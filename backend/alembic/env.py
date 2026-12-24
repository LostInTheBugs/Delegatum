from logging.config import fileConfig

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import engine_from_config, inspect
from sqlalchemy import pool

from alembic import context

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# ── Import our models and config ──────────────────────────────────
from app.core.database import Base
from app.core.config import get_settings

# Import all models so autogenerate sees them
from app.models.user import User                  # noqa
from app.models.organization import Organization   # noqa
from app.models.invitation import Invitation       # noqa
from app.models.meeting import Meeting, MeetingPoint, MeetingInvitee  # noqa
from app.models.time_entry import TimeEntry        # noqa
from app.models.minute import Minute, MinuteSection  # noqa
from app.models.vault_key import VaultKey          # noqa

target_metadata = Base.metadata

# Override sqlalchemy.url from SD_DATABASE_URL
settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


# Révision à partir de laquelle toutes les migrations sont idempotentes.
_FIRST_IDEMPOTENT = "20261125_0001_encrypt_smtp_password"


def _adopt_unversioned_database(connection) -> None:
    """Base créée par l'application (create_all) et jamais passée par Alembic.

    Toutes les installations antérieures à 2026.12.003 sont dans ce cas si
    elles n'ont jamais été migrées. Leur schéma est complet : on part de la
    première révision idempotente au lieu de recréer les tables."""
    command = getattr(getattr(config, "cmd_opts", None), "cmd", None)
    if not command or command[0].__name__ != "upgrade":
        return
    migration = MigrationContext.configure(connection)
    inspector = inspect(connection)
    if migration.get_current_heads() or "organizations" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("email_configs")} \
        if "email_configs" in inspector.get_table_names() else set()
    if "_smtp_password" not in columns:
        raise RuntimeError(
            "Base sans historique de migrations, créée par une version trop ancienne pour être "
            "reconnue automatiquement. Voir la section Upgrade du README."
        )
    print(f"[alembic] base sans historique : reprise à partir de {_FIRST_IDEMPOTENT}")
    migration.stamp(ScriptDirectory.from_config(config), _FIRST_IDEMPOTENT)
    connection.commit()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    # Connexion à part : une transaction déjà ouverte empêcherait Alembic de
    # valider les siennes.
    with connectable.connect() as connection:
        _adopt_unversioned_database(connection)

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
