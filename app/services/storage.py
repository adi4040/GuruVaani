from pathlib import Path
import uuid

from fastapi import HTTPException, UploadFile, status

from app.core.config import Settings
from app.schemas.upload import UploadResponse

CHUNK_SIZE_BYTES = 1024 * 1024


def _validate_filename(raw_filename: str | None, allowed_extensions: frozenset[str]) -> tuple[str, str]:
    """Return a sanitized filename and lowercase suffix, or raise HTTP 400."""
    filename = Path(raw_filename or "").name
    if not filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A non-empty filename is required.",
        )

    suffix = Path(filename).suffix.lower()
    if allowed_extensions and suffix not in allowed_extensions:
        allowed = ", ".join(sorted(allowed_extensions))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{suffix}'. Allowed types: {allowed}",
        )

    return filename, suffix


async def save_upload_file(file: UploadFile, settings: Settings) -> UploadResponse:
    """Validate and stream an uploaded file to the configured upload directory."""
    original_name, suffix = _validate_filename(file.filename, settings.allowed_extensions)

    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    saved_name = f"{uuid.uuid4().hex}{suffix}"
    destination = settings.upload_dir / saved_name

    total_bytes = 0
    try:
        with destination.open("wb") as buffer:
            while chunk := await file.read(CHUNK_SIZE_BYTES):
                total_bytes += len(chunk)
                if total_bytes > settings.max_upload_size_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail="Uploaded file exceeds the maximum allowed size.",
                    )
                buffer.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    return UploadResponse(
        filename=original_name,
        saved_as=saved_name,
        content_type=file.content_type,
        size_bytes=total_bytes,
        stored_path=destination.as_posix(),
    )
