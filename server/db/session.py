"""Database engine, session factory, and FastAPI dependency.

Uses a synchronous SQLAlchemy session for simplicity in the MVP. The engine
is created from ``settings.database_url`` (SQLite by default).
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from server.core.config import get_settings
from server.models.db_models import Base

_settings = get_settings()

# check_same_thread is a SQLite-specific flag; harmless to pass only when needed.
_connect_args = (
    {"check_same_thread": False} if _settings.database_url.startswith("sqlite") else {}
)

engine = create_engine(_settings.database_url, connect_args=_connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    """Create tables. For the MVP we use create_all; Part B switches to Alembic."""
    Base.metadata.create_all(bind=engine)


def get_session() -> Iterator[Session]:
    """FastAPI dependency that yields a session and always closes it."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
