import io

import fitz
import pytest
from PIL import Image

from app.services import report_storage_service as storage_module
from app.services.report_storage_service import (
    ReportStorageService,
    ReportStorageError,
    ReportStorageConfigurationError,
    ReportUploadValidationError,
)


def make_pdf() -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Synthetic MaternalAI report")
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


def make_image(format_name: str) -> bytes:
    image = Image.new("RGB", (16, 16), "white")
    output = io.BytesIO()
    image.save(output, format=format_name)
    image.close()
    return output.getvalue()


@pytest.fixture
def service(tmp_path):
    return ReportStorageService(tmp_path / "private-reports")


@pytest.mark.parametrize(
    ("filename", "content", "media_type"),
    [
        ("synthetic.pdf", make_pdf(), "application/pdf"),
        ("synthetic.png", make_image("PNG"), "image/png"),
        ("synthetic.jpg", make_image("JPEG"), "image/jpeg"),
    ],
)
def test_valid_files_are_stored_and_can_be_retrieved(service, filename, content, media_type):
    stored = service.store(filename, io.BytesIO(content))

    assert stored.media_type == media_type
    assert stored.size_bytes == len(content)
    assert stored.sha256
    assert stored.storage_key != filename
    assert ".." not in stored.storage_key
    with service.open_for_read(stored.storage_key) as saved:
        assert saved.read() == content


def test_invalid_extension_is_rejected_without_creating_a_file(service):
    with pytest.raises(ReportUploadValidationError, match="Unsupported file type"):
        service.store("report.txt", b"not a report")
    assert list(service.storage_dir.rglob("*")) == []


def test_signature_mismatch_is_rejected(service):
    with pytest.raises(ReportUploadValidationError, match="signature"):
        service.store("report.pdf", b"not a PDF")
    assert list(service.storage_dir.rglob("*")) == []


def test_malformed_pdf_and_image_are_rejected(service):
    with pytest.raises(ReportUploadValidationError, match="PDF is invalid"):
        service.store("report.pdf", b"%PDF-1.7\nmalformed")
    with pytest.raises(ReportUploadValidationError, match="image is invalid"):
        service.store("report.png", b"\x89PNG\r\n\x1a\nnot-an-image")
    assert not list(service.storage_dir.glob(".report-*.tmp"))


def test_empty_and_oversized_uploads_are_rejected(service):
    with pytest.raises(ReportUploadValidationError, match="empty"):
        service.store("empty.png", b"")
    small_service = ReportStorageService(service.storage_dir / "small", max_size_bytes=10)
    with pytest.raises(ReportUploadValidationError, match="too large"):
        small_service.store("large.pdf", make_pdf())
    assert not list(small_service.storage_dir.glob(".report-*.tmp"))


def test_path_traversal_filename_is_metadata_only(service):
    stored = service.store("..\\..\\private\\synthetic.png", make_image("PNG"))

    assert stored.original_filename == "synthetic.png"
    assert stored.storage_key.count("/") == 1
    assert not (service.storage_dir / ".." / ".." / "private").exists()


def test_storage_keys_are_random_and_collisions_are_handled(service, monkeypatch):
    values = iter(["a" * 32, "b" * 32, "a" * 32, "b" * 32, "c" * 32, "d" * 32])
    monkeypatch.setattr(storage_module.secrets, "token_hex", lambda _: next(values))

    first = service.store("one.png", make_image("PNG"))
    second = service.store("two.png", make_image("PNG"))

    assert first.storage_key != second.storage_key
    assert first.storage_key == "a" * 32 + "/" + "b" * 32 + ".png"
    assert second.storage_key == "c" * 32 + "/" + "d" * 32 + ".png"


def test_storage_key_cannot_escape_private_root(service):
    with pytest.raises(ReportStorageError):
        service.open_for_read("../../outside.pdf")


def test_relative_configured_storage_directory_is_rejected(monkeypatch):
    monkeypatch.setenv("MATERNALAI_REPORT_STORAGE_DIR", "relative/reports")
    with pytest.raises(ReportStorageConfigurationError):
        ReportStorageService()


def test_storage_is_not_created_in_repository_or_frontend(tmp_path, service):
    stored = service.store("report.jpg", make_image("JPEG"))

    assert stored.storage_key
    assert service.storage_dir != tmp_path / "frontend" / "public"
    assert not (tmp_path / "frontend" / "public" / stored.storage_key).exists()
