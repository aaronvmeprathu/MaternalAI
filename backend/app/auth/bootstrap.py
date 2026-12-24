"""One-time administrator bootstrap command; credentials come only from environment variables."""

from __future__ import annotations

import os

from app.auth.service import bootstrap_admin
from app.db.config import create_database_engine
from app.db.session import session_scope


def run_bootstrap() -> None:
    email = os.getenv("MATERNALAI_BOOTSTRAP_ADMIN_EMAIL")
    password = os.getenv("MATERNALAI_BOOTSTRAP_ADMIN_PASSWORD")
    if not email or not password:
        raise RuntimeError(
            "Set MATERNALAI_BOOTSTRAP_ADMIN_EMAIL and MATERNALAI_BOOTSTRAP_ADMIN_PASSWORD for the one-time bootstrap."
        )
    engine = create_database_engine()
    try:
        with session_scope(engine) as session:
            bootstrap_admin(session, email=email, password=password, display_name="Initial administrator")
    finally:
        engine.dispose()
    print("Administrator bootstrap completed.")


if __name__ == "__main__":
    run_bootstrap()
