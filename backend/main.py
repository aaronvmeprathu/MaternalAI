import os
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from app.schemas.ocr import OCRResponse
from app.schemas.extraction import ExtractionRequest, ExtractionResponse, ProcessingRequest, ProcessingResponse
from app.services.extraction_service import extract_fields
from app.services.ocr_service import OCRValidationError, process_report
from app.services.processing_service import process_fields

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
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

@app.get("/")
def home():
    return {
        "module": "MaternalAI Module 1",
        "message": "Report Upload and OCR API is running",
    }


@app.get("/health")
def health():
    return {"status": "ok"}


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


@app.post("/upload", response_model=OCRResponse, include_in_schema=False)
async def upload_report_compatibility(file: UploadFile = File(...)) -> OCRResponse:
    """Temporary compatibility alias for the original Module 1 endpoint."""
    return await _process_upload(file)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
