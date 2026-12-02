"""Validation and safe persistence for user-uploaded artwork files.

Uploaded bytes are untrusted: we check the extension allowlist, the size limit,
the real file signature (magic bytes), that the content actually decodes, and
we store it under a sanitized, session-scoped filename inside the uploads dir.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from PIL import Image

from src.config import settings

ALLOWED_UPLOAD_SUFFIXES: dict[str, str] = {
    ".pdf": "pdf",
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
}

# Hard ceiling against decompression bombs (~ 16k x 16k px)
Image.MAX_IMAGE_PIXELS = 268_000_000


class UploadValidationError(ValueError):
    """Raised with a user-safe message when an upload is rejected."""


@dataclass
class ValidatedUpload:
    original_name: str
    safe_name: str
    kind: str  # "pdf" | "png" | "jpeg"
    size_bytes: int
    page_count: int
    pixel_size: tuple[int, int] | None = None
    warnings: list[str] = field(default_factory=list)


def sanitize_filename(raw_name: str, max_len: int = 80) -> str:
    """Strip directories and unsafe characters; keep a readable stem and allowed suffix."""
    base = Path(raw_name.replace("\\", "/")).name
    stem, suffix = Path(base).stem, Path(base).suffix.lower()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._") or "artwork"
    return f"{stem[:max_len]}{suffix}"


def _detect_kind(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    return None


def validate_upload(file_name: str, data: bytes) -> ValidatedUpload:
    """Validate an uploaded artwork file. Raises UploadValidationError with a safe message."""
    suffix = Path(file_name).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_SUFFIXES:
        raise UploadValidationError(
            f"Unsupported file type '{suffix or 'none'}'. Upload a PDF, PNG or JPG file."
        )

    size = len(data)
    if size == 0:
        raise UploadValidationError("The uploaded file is empty.")
    limit = int(settings.max_upload_mb * 1024 * 1024)
    if size > limit:
        raise UploadValidationError(
            f"File is {size / 1_048_576:.1f} MB; the limit is {settings.max_upload_mb:g} MB."
        )

    kind = _detect_kind(data)
    expected = ALLOWED_UPLOAD_SUFFIXES[suffix]
    if kind is None or kind != expected:
        raise UploadValidationError(
            "File contents do not match its extension. Re-export the artwork as a real PDF, PNG or JPG."
        )

    warnings: list[str] = []
    page_count = 1
    pixel_size: tuple[int, int] | None = None

    if kind == "pdf":
        try:
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass:
                    raise UploadValidationError("Password-protected PDFs are not supported.")
                page_count = doc.page_count
                if page_count == 0:
                    raise UploadValidationError("The PDF contains no pages.")
                first = doc[0].rect
                pixel_size = (int(first.width), int(first.height))
                has_text = any(page.get_text("text").strip() for page in doc)
        except UploadValidationError:
            raise
        except Exception as exc:
            raise UploadValidationError("The PDF could not be opened; it may be corrupted.") from exc
        if page_count > settings.max_pdf_pages:
            raise UploadValidationError(
                f"PDF has {page_count} pages; the limit is {settings.max_pdf_pages}. Upload only the artwork pages."
            )
        if not has_text:
            warnings.append(
                "No embedded vector text found; extraction will rely on vision OCR (fine print may be less exact)."
            )
    else:
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
            with Image.open(io.BytesIO(data)) as img:
                pixel_size = img.size
        except Image.DecompressionBombError as exc:
            raise UploadValidationError("Image dimensions are too large to process safely.") from exc
        except Exception as exc:
            raise UploadValidationError("The image could not be decoded; it may be corrupted.") from exc
        if pixel_size and min(pixel_size) < 600:
            warnings.append(
                f"Low resolution ({pixel_size[0]}x{pixel_size[1]} px). Fine print such as ingredients may be unreadable."
            )

    return ValidatedUpload(
        original_name=Path(file_name.replace("\\", "/")).name,
        safe_name=sanitize_filename(file_name),
        kind=kind,
        size_bytes=size,
        page_count=page_count,
        pixel_size=pixel_size,
        warnings=warnings,
    )


def save_validated_upload(upload: ValidatedUpload, data: bytes, thread_id: str) -> Path:
    """Persist validated bytes under storage/uploads with a session-scoped, sanitized name."""
    settings.ensure_directories()
    safe_tid = re.sub(r"[^A-Za-z0-9_-]+", "_", thread_id)[:40] or "session"
    target = (settings.uploads_dir / f"{safe_tid}_{upload.safe_name}").resolve()
    uploads_root = settings.uploads_dir.resolve()
    if uploads_root not in target.parents:
        raise UploadValidationError("Invalid upload path.")
    target.write_bytes(data)
    return target
