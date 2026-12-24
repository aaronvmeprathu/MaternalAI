"""SQLAlchemy session lifecycle and connection health helpers."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from .config import create_database_engine


def session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    selected_engine = engine or create_database_engine()
    return sessionmaker(bind=selected_engine, autoflush=False, expire_on_commit=False, class_=Session)


def get_db_session(engine: Engine | None = None) -> Generator[Session, None, None]:
    """Yield one request-scoped session and always close it."""
    session = session_factory(engine)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_request_db_session() -> Generator[Session, None, None]:
    """FastAPI-safe dependency wrapper; engine configuration is resolved inside the function."""
    yield from get_db_session()


@contextmanager
def session_scope(engine: Engine | None = None):
    """Context-manager form for jobs and tests outside FastAPI dependency injection."""
    yield from get_db_session(engine)


def check_database_connection(engine: Engine | None = None) -> bool:
    """Return whether the configured database accepts a trivial connection."""
    selected_engine = engine or create_database_engine()
    try:
        with selected_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False
