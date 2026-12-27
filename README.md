# MaternalAI

MaternalAI is an academic functional prototype for antenatal report handling and review. It combines private report management, OCR, rule-based clinical field extraction, human review, persistence, and an experimental dataset-label benchmark.

**It is not a clinically validated diagnostic system and does not predict specific pregnancy complications.** Its Random Forest reproduces the existing Low/Mid/High labels in one dataset. Model probabilities are outputs of that model, not clinical probabilities. SHAP describes model behavior, not medical causation or recommendations.

## Season 1 scope

- React/Vite frontend with in-memory bearer-token session handling.
- FastAPI backend with registration, login, token refresh and role-based access control.
- PostgreSQL persistence with SQLAlchemy 2.x and Alembic.
- Patient and private PDF, PNG and JPEG report management.
- OCR attempts, extraction and clinical-field normalization.
- Persisted clinical records, human corrections, correction history and finalization.
- Experimental benchmark predictions and saved SHAP explanations.
- Synthetic integration and regression tests.

Use synthetic or properly de-identified reports only. Do not enter real patient data into this academic prototype.

## Architecture

    Browser (React/Vite)
       └── authenticated JSON and multipart API requests
           └── FastAPI routes and authorization
               ├── PostgreSQL via SQLAlchemy and Alembic
               ├── private report storage
               ├── OCR via Tesseract, PyMuPDF and Pillow
               └── benchmark inference and SHAP from the approved local artifact

Journey: sign in → select/create patient → upload report → run OCR → choose an OCR attempt → extract and review fields → save corrections → verify/finalize a clinical record → optionally run benchmark classification and view SHAP/history.

## Repository map

- backend/app/api and backend/app/services: API and services
- backend/app/models and backend/alembic: database models and migrations
- backend/tools: dataset audit, preprocessing, split, training and SHAP tooling
- backend/test_*.py: backend unit, API and integration tests
- backend/models/maternal-risk-v1: model metadata and local ignored binary
- frontend/src: React application, API client and tests
- frontend/e2e: Playwright workflow test
- docs: dataset, model, SHAP, architecture and verification records
- verification: synthetic PostgreSQL/browser workflow helpers

## Requirements

- Python 3.13 (approved model trained with Python 3.13.0)
- Node.js 22.12 or newer (Vite 8)
- PostgreSQL 16, local or with Docker
- Tesseract OCR on PATH for OCR; set TESSERACT_CMD if it is elsewhere
- PowerShell commands below; equivalent shell environment-variable commands work elsewhere

## Setup

### PostgreSQL

Copy the root .env.example to .env, replace its placeholder password with a local-only password, then start:

    docker compose up -d db

The service binds only to localhost. Do not commit .env. A locally installed PostgreSQL server also works.

### Backend

    cd backend
    py -3.13 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt -r requirements-dev.txt

The backend reads process environment variables; it does not load .env automatically. Configure database and JWT values in the current shell. Example shapes only:

    $env:MATERNALAI_DATABASE_URL = 'postgresql+psycopg://maternalai_user:<local-password>@127.0.0.1:5432/maternalai'
    $env:MATERNALAI_JWT_SECRET = '<at-least-32-random-characters>'

Migrate and start:

    alembic upgrade head
    python -m uvicorn main:app --host 127.0.0.1 --port 8000

Current Alembic head is 8f3b4e7c1a2d. Bootstrap the first administrator only through the existing one-time flow: set MATERNALAI_BOOTSTRAP_ADMIN_EMAIL and MATERNALAI_BOOTSTRAP_ADMIN_PASSWORD in the process environment, run python -m app.auth.bootstrap, then remove those variables. Public registration never grants privileged roles.

### Approved model artifact

The approved Random Forest binary is not committed. It is excluded because it is derived from health data and has not had a model privacy assessment. An authorized local copy is required for prediction and SHAP.

Place it at:

    backend/models/maternal-risk-v1/random_forest.joblib

The adjacent feature_schema.json is required. Verify the binary against model_artifact_manifest.json before use. MATERNALAI_MODEL_PATH can override the default; a relative override is resolved from the backend directory. Without the binary, the API starts, but benchmark endpoints report the artifact unavailable.

Feature order: age, temperature, pulse, systolic blood pressure, diastolic blood pressure, BMI, HbA1c, fasting blood glucose. Canonical units: years, °C, beats/min, mmHg, mmHg, kg/m², %, mg/dL. The service maps saved-model class order to the API's Low/Mid/High order.

### Frontend

In another terminal:

    cd frontend
    npm ci
    npm run dev

Default API base URL is http://localhost:8000. Set VITE_API_BASE_URL before starting Vite to use another backend. Access tokens are kept in memory and use the existing refresh flow; they are not stored in localStorage or sessionStorage.

## Dataset and model provenance

The approved model was trained against Mathernal_Risk.csv, described at Mendeley Data (DOI 10.17632/ckhgtgdg4f.1; CC BY 4.0). The dataset contains names and patient identifiers, so it is not included despite the stated license. Obtain it only from the publisher under its terms and follow privacy safeguards.

The approved source hash is recorded in model_artifact_manifest.json. Saved test accuracy and macro F1 are approximately 0.9956; High Risk label recall is 1.0; macro one-vs-rest ROC-AUC is approximately 0.99835. These are benchmark label-reproduction results, not clinical accuracy. The label-generation rubric is not fully reproducible from reviewed material. Strong performance can be consistent with feature-derived rules or highly structured labels, but does not prove how labels were generated.

The separate 1,014-row UCI Maternal Health Risk dataset is a candidate considered for distinction, not the approved model source. Dataset - Updated.csv was found locally but its provenance and redistribution terms were not verified; it was not used. See docs/module4-dataset-audit.md and docs/season1-artifact-inventory.md.

## Verification

Backend tests (SQLite unit/API fixtures; PostgreSQL-specific tests require a configured disposable PostgreSQL database):

    cd backend
    python -m pytest -q

Frontend tests, lint and production build:

    cd frontend
    npm test
    npm run lint
    npm run build

Playwright is separate and exercises the live browser workflow; it is not a complete browser regression suite:

    npm run test:e2e

Optional verification/run_live_e2e.ps1 requires Docker, an already-created disposable database named maternalai_test_phase5d4d2, local Python/Node dependencies, and the local model artifact. It refuses SQLite and does not target the regular maternalai database. Review it before running.

## Privacy, security and limitations

Never commit .env files, credentials, database dumps, private reports, identifiable records, restricted data, patient-level split assignments or individual SHAP outputs. Reports belong in private storage outside frontend public/static directories. Use synthetic or de-identified data for development. OCR can be incomplete or wrong; human review is required and missing values are never filled in automatically.

Season 1 is an academic prototype. A manual browser walkthrough was recorded, but comprehensive automated browser verification has not been completed. Stale revision handling, SHAP class-basis/aggregation labels, browser correction and incomplete-report scenarios, mobile/accessibility work and final demonstration preparation remain open for Season 2. See docs/season2-backlog.md. No clinical deployment or medical decision use is supported.
