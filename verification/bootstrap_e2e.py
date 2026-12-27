"""Create isolated synthetic fixtures for the live browser workflow."""

import os
from pathlib import Path

import fitz
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.auth.service import bootstrap_admin
from app.db.config import create_database_engine
from app.models import ClinicalRecord, MedicalReport, Patient, User


def main() -> None:
    raw_url = os.environ["MATERNALAI_DATABASE_URL"]
    prefix = os.environ["E2E_PREFIX"]
    database_url = make_url(raw_url)
    if database_url.get_backend_name() != "postgresql":
        raise RuntimeError("E2E target must be PostgreSQL.")
    if database_url.database != "maternalai_test_phase5d4d2":
        raise RuntimeError("E2E target is not the authorized disposable database.")
    if database_url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("E2E database must be local.")

    engine = create_database_engine(raw_url)
    try:
        with engine.connect() as connection:
            revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
            if revision != "8f3b4e7c1a2d":
                raise RuntimeError("Disposable database migration revision is unexpected.")
        with Session(engine) as session:
            for model in (User, Patient, MedicalReport, ClinicalRecord):
                if (session.scalar(select(func.count()).select_from(model)) or 0) != 0:
                    raise RuntimeError("Disposable database contains records; refusing to bootstrap fixtures.")
            bootstrap_admin(
                session,
                email=os.environ["E2E_ADMIN_EMAIL"],
                password=os.environ["E2E_ADMIN_PASSWORD"],
                display_name="Synthetic E2E Administrator",
            )
            session.commit()

        fixture_dir = Path(os.environ["E2E_FIXTURE_DIR"])
        fixture_dir.mkdir(parents=True, exist_ok=False)
        complete_lines = [
            "SYNTHETIC ANTENATAL REPORT - TEST ONLY",
            "Age: 28 years",
            "Blood pressure: 120/70 mmHg",
            "Pulse: 82 bpm",
            "Temperature: 36.8 C",
            "Fasting blood glucose: 88 mg/dL",
            "BMI: 24.5 kg/m2",
            "HbA1c: 5.9%",
            "Hemoglobin: 11.2 g/dL",
        ]
        incomplete_lines = [line for line in complete_lines if not line.startswith(("BMI:", "HbA1c:"))]

        def write_pdf(path: str, lines: list[str]) -> None:
            document = fitz.open()
            page = document.new_page(width=595, height=842)
            for index, line in enumerate(lines):
                page.insert_text((72, 80 + index * 38), line, fontsize=14)
            document.save(path)
            document.close()

        write_pdf(os.environ["E2E_COMPLETE_PDF"], complete_lines)
        write_pdf(os.environ["E2E_INCOMPLETE_PDF"], incomplete_lines)
        Image.new("RGB", (8, 8), (214, 164, 151)).save(os.environ["E2E_PNG"], format="PNG")
        Image.new("RGB", (8, 8), (156, 129, 172)).save(os.environ["E2E_JPEG"], format="JPEG")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
