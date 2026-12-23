# MaternalAI

This workspace contains Modules 1–4 of MaternalAI: antenatal report upload/OCR, rule-based clinical data extraction, clinical data processing, and a read-only dataset audit workflow.

## Structure

- `frontend/` - React app with file upload UI
- `backend/` - FastAPI OCR API and modular OCR service
- `backend/tools/` - read-only dataset audit and derived-data tooling
- `docs/` - module documentation and dataset audit decisions

## Run locally

### 1) Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

### 2) Frontend

```powershell
cd frontend
npm install
npm run dev -- --host 0.0.0.0
```

Then open the local Vite URL shown in the terminal and upload a synthetic or de-identified PDF/image report.

## Module 1 API

`POST /api/ocr` accepts a multipart `file` upload with PDF, PNG, JPG, or JPEG content. Files are limited to 15 MB and PDFs are limited to 10 pages. Uploaded files are processed in memory and are not permanently stored.

Successful responses include `success`, `filename`, `page_count`, `character_count`, and `extracted_text`. OCR text is unverified and must be reviewed by a qualified healthcare professional.

`POST /api/extraction` accepts `{ "extracted_text": "..." }` and returns supported clinical fields with their value, unit, source text, rule-match status, and verification status. Missing fields remain empty and are never invented.

## Module 3 API

`POST /api/processing` accepts extracted fields and an optional `record_id`. It preserves original values, applies unit and numeric standardisation, encodes supported categorical urine values, checks configurable ranges, detects missing/incomplete data and flags duplicate or inconsistent values for review. Unusual values are never deleted or silently corrected.

## Tests

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Module 4 dataset audit

The audit tool never modifies the source CSV. It can optionally write a JSON
report, an exclusion-reason log, and a derived model matrix with identifier
columns excluded:

```powershell
cd backend
python -m tools.audit_maternal_risk C:\path\to\Mathernal_Risk.csv --output-dir ..\work\module4-audit
```

The derived matrix is not approved for model training until the blocking items
in `docs/module4-dataset-audit.md` are resolved.
