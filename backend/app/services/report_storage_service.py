"""Private storage and content validation for persisted medical reports.

This module is intentionally independent from the HTTP and database layers. It
accepts a filename plus a byte stream, validates the complete file, and stores
it under an opaque server-generated key. No caller receives an absolute path.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable

import fitz
from PIL import Image

from .ocr_service import ALLOWED_EXTENSIONS, MAX_FILE_SIZE, MAX_PDF_PAGES


class ReportStorageError(ValueError):
    """Base error for safe report storage and validation failures."""


class ReportStorageConfigurationError(ReportStorageError):
    """Raised when storage configuration is invalid."""


class ReportUploadValidationError(ReportStorageError):
    """Raised when an upload is unsupported, malformed, or too large."""


@dataclass(frozen=True)
class StoredReport:
    """Safe metadata returned after a report is stored.

    ``storage_key`` is opaque and is not a filesystem path. The service never
    returns its private storage directory.
    """

    original_filename: str
    extension: str
    media_type: str
    storage_key: str
    sha256: str
    size_bytes: int
    page_count: int


_STORAGE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}/[0-9a-f]{32}\.(pdf|png|jpg|jpeg)$")
_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
_SIGNATURES = {
    ".pdf": lambda header: header.startswith(b"%PDF-"),
    ".png": lambda header: header.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda header: header.startswith(b"\xff\xd8\xff"),
    ".jpeg": lambda header: header.startswith(b"\xff\xd8\xff"),
}
_CHUNK_SIZE = 1024 * 1024


def _configured_storage_dir() -> Path:
    configured = os.getenv("MATERNALAI_REPORT_STORAGE_DIR")
    if configured:
        path = Path(configured)
        if not path.is_absolute():
            raise ReportStorageConfigurationError(
                "MATERNALAI_REPORT_STORAGE_DIR must be an absolute private directory."
            )
        return path
    # The default is outside the repository and frontend public directories.
    return Path(tempfile.gettempdir()) / "maternalai-private-reports"


def _configured_max_size() -> int:
    configured = os.getenv("MATERNALAI_MAX_UPLOAD_SIZE_BYTES")
    if not configured:
        return MAX_FILE_SIZE
    try:
        value = int(configured)
    except ValueError as exc:
        raise ReportStorageConfigurationError(
            "MATERNALAI_MAX_UPLOAD_SIZE_BYTES must be a positive integer."
        ) from exc
    if value <= 0:
        raise ReportStorageConfigurationError(
            "MATERNALAI_MAX_UPLOAD_SIZE_BYTES must be a positive integer."
        )
    return value


def _safe_display_filename(filename: str | None) -> str:
    if not filename or "\x00" in filename:
        raise ReportUploadValidationError("A filename is required.")
    # Treat both Windows and POSIX separators as path separators. This value is
    # metadata only and is never used to construct a storage path.
    display_name = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not display_name or display_name in {".", ".."}:
        raise ReportUploadValidationError("A filename is required.")
    return display_name


def _iter_chunks(source: bytes | bytearray | BinaryIO | Iterable[bytes]) -> Iterable[bytes]:
    if isinstance(source, (bytes, bytearray)):
        for offset in range(0, len(source), _CHUNK_SIZE):
            yield bytes(source[offset : offset + _CHUNK_SIZE])
        return
    read = getattr(source, "read", None)
    if callable(read):
        while True:
            chunk = read(_CHUNK_SIZE)
            if chunk == b"":
                return
            yield chunk
        
    else:
        yield from source


class ReportStorageService:
    """Store validated reports in a private directory with opaque keys."""

    def __init__(self, storage_dir: str | Path | None = None, max_size_bytes: int | None = None):
        self.storage_dir = Path(storage_dir) if storage_dir is not None else _configured_storage_dir()
        if not self.storage_dir.is_absolute():
            raise ReportStorageConfigurationError("The report storage directory must be absolute.")
        self.max_size_bytes = max_size_bytes if max_size_bytes is not None else _configured_max_size()
        if self.max_size_bytes <= 0:
            raise ReportStorageConfigurationError("The maximum upload size must be positive.")
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._restrict_permissions(self.storage_dir)

    @staticmethod
    def _restrict_permissions(path: Path) -> None:
        try:
            path.chmod(0o700)
        except OSError:
            # Windows ACLs are managed by the hosting environment. Do not hide
            # a storage failure; permission hardening is best effort there.
            if os.name != "nt":
                raise

    def _temporary_path(self) -> Path:
        fd, name = tempfile.mkstemp(prefix=".report-", suffix=".tmp", dir=self.storage_dir)
        os.close(fd)
        path = Path(name)
        try:
            path.chmod(0o600)
        except OSError:
            if os.name != "nt":
                raise
        return path

    def _new_storage_key(self, extension: str) -> str:
        return f"{secrets.token_hex(16)}/{secrets.token_hex(16)}{extension}"

    def _safe_path(self, storage_key: str) -> Path:
        if not _STORAGE_KEY_PATTERN.fullmatch(storage_key):
            raise ReportStorageError("Invalid storage key.")
        root = self.storage_dir.resolve()
        candidate = (self.storage_dir / storage_key).resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ReportStorageError("Invalid storage key.") from exc
        return candidate

    def _validate_content(self, path: Path, extension: str, header: bytes) -> int:
        if not _SIGNATURES[extension](header):
            raise ReportUploadValidationError("The file signature does not match the selected file type.")
        if extension == ".pdf":
            try:
                document = fitz.open(filename=str(path))
            except Exception as exc:
                raise ReportUploadValidationError("The PDF is invalid or cannot be opened.") from exc
            try:
                page_count = document.page_count
                if page_count == 0:
                    raise ReportUploadValidationError("The PDF contains no pages.")
                if page_count > MAX_PDF_PAGES:
                    raise ReportUploadValidationError(
                        f"PDFs may contain at most {MAX_PDF_PAGES} pages."
                    )
                return page_count
            finally:
                document.close()

        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                image.load()
        except Exception as exc:
            raise ReportUploadValidationError("The image is invalid or cannot be decoded.") from exc
        return 1

    def _finalize(self, temporary_path: Path, extension: str) -> tuple[str, Path]:
        # O_EXCL prevents an existing key from ever being overwritten. A new
        # randomized key is selected if a collision occurs.
        for _ in range(10):
            storage_key = self._new_storage_key(extension)
            final_path = self._safe_path(storage_key)
            final_path.parent.mkdir(parents=True, exist_ok=True)
            self._restrict_permissions(final_path.parent)
            try:
                fd = os.open(final_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            except FileExistsError:
                continue
            try:
                with os.fdopen(fd, "wb") as destination, temporary_path.open("rb") as source:
                    while True:
                        chunk = source.read(_CHUNK_SIZE)
                        if not chunk:
                            break
                        destination.write(chunk)
                try:
                    final_path.chmod(0o600)
                except OSError:
                    if os.name != "nt":
                        raise
                temporary_path.unlink(missing_ok=True)
                return storage_key, final_path
            except Exception:
                final_path.unlink(missing_ok=True)
                raise
        raise ReportStorageError("Unable to allocate a unique report storage key.")

    def store(self, filename: str | None, source: bytes | bytearray | BinaryIO | Iterable[bytes]) -> StoredReport:
        display_name = _safe_display_filename(filename)
        extension = Path(display_name).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise ReportUploadValidationError("Unsupported file type. Please upload a PDF, JPG, JPEG, or PNG file.")

        temporary_path: Path | None = None
        try:
            temporary_path = self._temporary_path()
            digest = hashlib.sha256()
            total = 0
            header = b""
            with temporary_path.open("wb") as destination:
                for chunk in _iter_chunks(source):
                    if not isinstance(chunk, bytes):
                        raise ReportUploadValidationError("Upload content must be bytes.")
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > self.max_size_bytes:
                        raise ReportUploadValidationError("File is too large for the configured upload limit.")
                    if len(header) < 16:
                        header += chunk[: 16 - len(header)]
                    digest.update(chunk)
                    destination.write(chunk)
            if total == 0:
                raise ReportUploadValidationError("The uploaded file is empty.")
            page_count = self._validate_content(temporary_path, extension, header)
            storage_key, _ = self._finalize(temporary_path, extension)
            temporary_path = None
            return StoredReport(
                original_filename=display_name,
                extension=extension,
                media_type=_MEDIA_TYPES[extension],
                storage_key=storage_key,
                sha256=digest.hexdigest(),
                size_bytes=total,
                page_count=page_count,
            )
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def open_for_read(self, storage_key: str) -> BinaryIO:
        """Open a stored report after validating its opaque key."""
        path = self._safe_path(storage_key)
        try:
            return path.open("rb")
        except FileNotFoundError as exc:
            raise ReportStorageError("Stored report was not found.") from exc

    def delete(self, storage_key: str) -> None:
        """Delete one validated storage key for controlled cleanup/retention jobs."""
        path = self._safe_path(storage_key)
        try:
            path.unlink()
        except FileNotFoundError:
            return


def get_report_storage_service() -> ReportStorageService:
    """Build the service from the current environment."""
    return ReportStorageService()
