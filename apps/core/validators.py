"""File upload validators and safe randomized upload paths."""

from __future__ import annotations

import os
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible
from PIL import Image, UnidentifiedImageError

ALLOWED_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
ALLOWED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
MAX_IMAGE_SIZE_BYTES = 2 * 1024 * 1024  # 2 MB

ALLOWED_PDF_EXTENSIONS = frozenset({".pdf"})
MAX_PDF_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


@deconstructible
class SafeUploadPath:
    """Generate collision-free randomized storage paths preserving safe lowercase extension."""

    def __init__(self, subdir: str):
        self.subdir = subdir.strip("/")

    def __call__(self, instance, filename: str) -> str:
        _, ext = os.path.splitext(os.path.basename(filename or ""))
        safe_ext = ext.lower()
        return f"{self.subdir}/{uuid4().hex}{safe_ext}"


def _validate_size_and_extension(file_obj, allowed_exts: frozenset[str], max_bytes: int, label: str) -> str:
    name = getattr(file_obj, "name", "") or ""
    _, ext = os.path.splitext(os.path.basename(name))
    ext = ext.lower()
    if ext not in allowed_exts:
        allowed_list = ", ".join(sorted(allowed_exts))
        raise ValidationError(f"Unsupported {label} file extension '{ext}'. Allowed: {allowed_list}.")

    size = getattr(file_obj, "size", None)
    if size is None or size <= 0:
        raise ValidationError(f"Uploaded {label} file cannot be empty.")
    if size > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ValidationError(f"Uploaded {label} file exceeds maximum size of {max_mb} MB.")
    return ext


def validate_image_upload(file_obj) -> None:
    """Validate extension, size (<= 2 MB), and actual raster image content via Pillow."""
    _validate_size_and_extension(file_obj, ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE_BYTES, "image")
    try:
        file_obj.seek(0)
        with Image.open(file_obj) as img:
            img_format = (img.format or "").upper()
            img.verify()
        if img_format not in ALLOWED_IMAGE_FORMATS:
            raise ValidationError(f"Unsupported image format '{img_format}'.")
    except ValidationError:
        raise
    except (UnidentifiedImageError, OSError, Exception) as exc:
        raise ValidationError("Uploaded file is not a valid image.") from exc
    finally:
        try:
            file_obj.seek(0)
        except Exception:
            pass


def validate_pdf_upload(file_obj) -> None:
    """Validate .pdf extension, size (<= 10 MB), and %PDF- magic header."""
    _validate_size_and_extension(file_obj, ALLOWED_PDF_EXTENSIONS, MAX_PDF_SIZE_BYTES, "PDF")
    try:
        file_obj.seek(0)
        header = file_obj.read(5)
        if header != b"%PDF-":
            raise ValidationError("Uploaded file does not have a valid PDF signature (%PDF-).")
    finally:
        try:
            file_obj.seek(0)
        except Exception:
            pass
