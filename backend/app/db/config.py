"""Environment-based database configuration."""

from __future__ import annotations

import os

from sqlalchemy import Engine, create_engine


class DatabaseConfigurationError(RuntimeError):
    """Raised when the application cannot determine a database URL."""


def database_url(*, required: bool = True) -> str | None:
    """Return the configured database URL without embedding credentials in code."""
    configured = os.getenv("MATERNALAI_DATABASE_URL") or os.getenv("DATABASE_URL")
    if configured:
        return configured
    if required:
        raise DatabaseConfigurationError(
            "MATERNALAI_DATABASE_URL is not configured. Set it to a PostgreSQL SQLAlchemy URL."
        )
    return None


def create_database_engine(url: str | None = None, *, echo: bool = False) -> Engine:
    """Create an engine with safe defaults for PostgreSQL and isolated SQLite tests."""
    configured = url or database_url()
    connect_args = {"check_same_thread": False} if configured.startswith("sqlite") else {}
    return create_engine(configured, echo=echo, future=True, pool_pre_ping=True, pool_recycle=1800, connect_args=connect_args)
