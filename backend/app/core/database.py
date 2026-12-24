from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from app.core.config import get_settings

settings = get_settings()

# SQLite needs check_same_thread=False for FastAPI
connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _stamp_head() -> None:
    """Marque une base neuve comme étant à jour pour Alembic.

    create_all vient de créer le schéma complet : sans cette marque, la
    première mise à jour rejouerait les migrations depuis le début et
    échouerait sur « table organizations already exists »."""
    scripts = Path(__file__).resolve().parents[2] / "alembic"
    if not (scripts / "versions").is_dir():
        return  # application de bureau : pas de migrations embarquées
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    with engine.begin() as conn:
        MigrationContext.configure(conn).stamp(ScriptDirectory(str(scripts)), "head")


def init_db():
    from app.models.user import User  # noqa
    from app.models.organization import Organization  # noqa
    from app.models.invitation import Invitation  # noqa
    from app.models.meeting import Meeting, MeetingPoint, MeetingInvitee  # noqa
    from app.models.time_entry import TimeEntry  # noqa
    from app.models.minute import Minute, MinuteSection  # noqa
    from app.models.vault_key import VaultKey  # noqa
    from app.models.update_config import UpdateConfig  # noqa
    fresh = not inspect(engine).get_table_names()
    Base.metadata.create_all(bind=engine)
    if fresh:
        _stamp_head()
