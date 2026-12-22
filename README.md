# MaternalAI

This workspace contains Modules 1 and 2 of MaternalAI: antenatal report upload/OCR and rule-based clinical data extraction.

## Structure

- `frontend/` - React app with file upload UI
- `backend/` - FastAPI OCR API and modular OCR service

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
