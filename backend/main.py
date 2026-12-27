import os
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from app.schemas.ocr import OCRResponse
from app.schemas.extraction import ExtractionRequest, ExtractionResponse, ProcessingRequest, ProcessingResponse
from app.schemas.benchmark import BenchmarkExplainResponse, BenchmarkPredictRequest, BenchmarkPredictResponse
from app.services.extraction_service import extract_fields
from app.services.ocr_service import OCRValidationError, process_report
from app.services.processing_service import process_fields
from app.services.benchmark_inference_service import (
    BenchmarkArtifactError,
    BenchmarkInferenceError,
    explain_benchmark,
    configured_model_path,
    load_compatible_model,
    predict_benchmark,
)
from app.db.config import create_database_engine, database_url
from app.db.session import check_database_connection
from app.api.auth import router as auth_router
from app.api.admin import router as admin_router
from app.api.patients import router as patients_router
from app.api.reports import router as reports_router
from app.api.clinical_records import router as clinical_records_router
from app.api.predictions import router as predictions_router

app = FastAPI(
    title="MaternalAI OCR API",
    description="Module 1: Antenatal report upload and OCR",
    version="1.1.0",
)

allowed_origins = {
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    os.getenv("FRONTEND_ORIGIN", "http://localhost:5173"),
}

app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(allowed_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(patients_router)
app.include_router(reports_router)
app.include_router(clinical_records_router)
app.include_router(predictions_router)


@app.on_event("startup")
async def validate_configured_benchmark_artifact() -> None:
    """Validate the configured artifact when benchmark inference is enabled."""
    model_path = configured_model_path()
    if os.getenv("MATERNALAI_MODEL_PATH") or model_path.is_file():
        load_compatible_model(model_path)

@app.get("/")
def home():
    return {
        "module": "MaternalAI Module 1",
        "message": "Report Upload and OCR API is running",
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def database_health():
    """Report database connectivity without exposing the configured URL."""
    configured = database_url(required=False)
    if not configured:
        return {"status": "not_configured"}
    engine = create_database_engine(configured)
    try:
        if not check_database_connection(engine):
            raise HTTPException(status_code=503, detail="Database is unavailable.")
        return {"status": "ok"}
    finally:
        engine.dispose()


async def _process_upload(file: UploadFile) -> OCRResponse:
    try:
        content = await file.read()
        return OCRResponse(**process_report(file.filename, content))
    except OCRValidationError as exc:
        status_code = 413 if "too large" in str(exc).lower() else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Unable to process the uploaded report.") from exc
    finally:
        await file.close()


@app.post("/api/ocr", response_model=OCRResponse)
async def ocr_report(file: UploadFile = File(...)) -> OCRResponse:
    return await _process_upload(file)


@app.post("/api/extraction", response_model=ExtractionResponse)
def extract_report(request: ExtractionRequest) -> ExtractionResponse:
    return ExtractionResponse(**extract_fields(request.extracted_text))


@app.post("/api/processing", response_model=ProcessingResponse)
def process_clinical_data(request: ProcessingRequest) -> ProcessingResponse:
    fields = [field.model_dump() for field in request.fields]
    return ProcessingResponse(**process_fields(fields, request.record_id))


@app.post("/api/benchmark/predict", response_model=BenchmarkPredictResponse)
def benchmark_predict(request: BenchmarkPredictRequest) -> BenchmarkPredictResponse:
    try:
        return BenchmarkPredictResponse(**predict_benchmark(request.features, request.units))
    except BenchmarkInferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except BenchmarkArtifactError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/benchmark/explain", response_model=BenchmarkExplainResponse)
def benchmark_explain(request: BenchmarkPredictRequest) -> BenchmarkExplainResponse:
    try:
        return BenchmarkExplainResponse(**explain_benchmark(request.features, request.units))
    except BenchmarkInferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except BenchmarkArtifactError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/upload", response_model=OCRResponse, include_in_schema=False)
async def upload_report_compatibility(file: UploadFile = File(...)) -> OCRResponse:
    """Temporary compatibility alias for the original Module 1 endpoint."""
    return await _process_upload(file)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
