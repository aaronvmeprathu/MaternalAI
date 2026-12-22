import io
import os
from pathlib import Path

import fitz
import pytesseract
from PIL import Image, ImageOps

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
MAX_FILE_SIZE = 15 * 1024 * 1024
MAX_PDF_PAGES = 10
PDF_DPI = 220

TESSERACT_PATH = os.getenv("TESSERACT_CMD") or r"C:\Program Files\Tesseract-OCR\tesseract.exe"
if os.path.exists(TESSERACT_PATH):
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH


class OCRValidationError(ValueError):
    """Raised when an uploaded report cannot be safely processed."""


def validate_upload(filename: str | None, content: bytes) -> str:
    if not filename:
        raise OCRValidationError("A filename is required.")
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise OCRValidationError("Unsupported file type. Please upload a PDF, JPG, JPEG, or PNG file.")
    if not content:
        raise OCRValidationError("The uploaded file is empty.")
    if len(content) > MAX_FILE_SIZE:
        raise OCRValidationError("File is too large. Maximum size is 15 MB.")
    return extension


def extract_image_text(image: Image.Image) -> str:
    oriented = ImageOps.exif_transpose(image).convert("RGB")
    try:
        return pytesseract.image_to_string(oriented, lang="eng", config="--psm 6").strip()
    except pytesseract.TesseractNotFoundError as exc:
        raise OCRValidationError(
            "Tesseract OCR is not available. Install Tesseract or set TESSERACT_CMD to its executable path."
        ) from exc
    except Exception as exc:
        raise OCRValidationError("Unable to run OCR on the uploaded report.") from exc
    finally:
        oriented.close()


def extract_pdf_text(data: bytes) -> tuple[str, int]:
    try:
        document = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise OCRValidationError("The PDF is invalid or cannot be opened.") from exc

    try:
        page_count = document.page_count
        if page_count == 0:
            raise OCRValidationError("The PDF contains no pages.")
        if page_count > MAX_PDF_PAGES:
            raise OCRValidationError(f"PDFs may contain at most {MAX_PDF_PAGES} pages.")

        page_texts: list[str] = []
        for page_number, page in enumerate(document, start=1):
            pixmap = page.get_pixmap(matrix=fitz.Matrix(PDF_DPI / 72, PDF_DPI / 72), alpha=False)
            with Image.open(io.BytesIO(pixmap.tobytes("png"))) as image:
                page_texts.append(f"--- Page {page_number} ---\n{extract_image_text(image)}")
        return "\n\n".join(page_texts), page_count
    finally:
        document.close()


def process_report(filename: str | None, content: bytes) -> dict[str, str | int | bool]:
    extension = validate_upload(filename, content)
    if extension == ".pdf":
        extracted_text, page_count = extract_pdf_text(content)
    else:
        try:
            with Image.open(io.BytesIO(content)) as image:
                extracted_text = extract_image_text(image)
        except OCRValidationError:
            raise
        except Exception as exc:
            raise OCRValidationError("The image is invalid or cannot be opened.") from exc
        page_count = 1

    return {
        "success": True,
        "filename": filename or "",
        "page_count": page_count,
        "character_count": len(extracted_text),
        "extracted_text": extracted_text,
    }
