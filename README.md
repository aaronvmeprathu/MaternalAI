# MaternalAI

This workspace contains Module 1 of MaternalAI: antenatal report upload and OCR.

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

## Tests

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
