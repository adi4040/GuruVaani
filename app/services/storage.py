from datetime import datetime, timezone
import logging
import math
from pathlib import Path
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import AudioAsset
from app.schemas.upload import (
    UploadAbortRequest,
    UploadCompleteRequest,
    UploadInitiateRequest,
    UploadInitiateResponse,
)
from app.services.s3_storage import SupabaseS3Client

MIN_S3_PART_SIZE_BYTES = 5 * 1024 * 1024
MAX_S3_PARTS = 10_000
logger = logging.getLogger(__name__)


def _validate_upload_request(
    payload: UploadInitiateRequest,
    settings: Settings,
) -> tuple[str, str]:
    """Validate filename, extension, and size limits; return (filename, suffix)."""
    filename = Path(payload.filename).name
    if not filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A non-empty filename is required.",
        )

    suffix = Path(filename).suffix.lower()
    if settings.allowed_extensions and suffix not in settings.allowed_extensions:
        allowed = ", ".join(sorted(settings.allowed_extensions))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{suffix}'. Allowed types: {allowed}",
        )

    if payload.expected_size_bytes > settings.max_upload_size_bytes:
        raise HTTPException(
            status_code=413,
            detail="File size exceeds the maximum allowed upload limit.",
        )

    if not settings.supabase_s3_bucket:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="SUPABASE_S3_BUCKET is not configured.",
        )

    return filename, suffix


def _compute_part_size(total_bytes: int, configured_part_size: int) -> int:
    """Compute a valid S3 part size (>= 5 MB and <= 10,000 parts)."""
    min_required = math.ceil(total_bytes / MAX_S3_PARTS)
    return max(configured_part_size, MIN_S3_PART_SIZE_BYTES, min_required)


def _get_asset_or_404(db: Session, asset_id: uuid.UUID) -> AudioAsset:
    """Fetch an AudioAsset row by ID or raise HTTP 404."""
    asset = db.get(AudioAsset, asset_id)
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audio asset '{asset_id}' not found.",
        )
    return asset


def initiate_upload(
    db: Session,
    payload: UploadInitiateRequest,
    settings: Settings,
    s3_client: SupabaseS3Client,
) -> UploadInitiateResponse:
    """Create an audio_assets record and generate direct or multipart pre-signed URLs."""
    filename, suffix = _validate_upload_request(payload, settings)
    asset_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    safe_suffix = suffix if suffix.isascii() else ""
    object_key = f"audio/{now:%Y}/{now:%m}/{asset_id}{safe_suffix}"

    asset = AudioAsset(
        id=asset_id,
        bucket_name=settings.supabase_s3_bucket,
        object_key=object_key,
        original_filename=filename,
        content_type=payload.content_type,
        expected_size_bytes=payload.expected_size_bytes,
        checksum=payload.checksum,
        status="uploading",
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)

    try:
        if payload.expected_size_bytes > settings.multipart_threshold_bytes:
            part_size = _compute_part_size(
                payload.expected_size_bytes,
                settings.multipart_part_size_bytes,
            )
            num_parts = math.ceil(payload.expected_size_bytes / part_size)
            upload_id = s3_client.create_multipart_upload(
                bucket=asset.bucket_name,
                key=asset.object_key,
                content_type=asset.content_type,
            )
            parts = s3_client.generate_presigned_part_urls(
                bucket=asset.bucket_name,
                key=asset.object_key,
                upload_id=upload_id,
                num_parts=num_parts,
                expires_in=settings.presigned_url_expiry_seconds,
            )
            return UploadInitiateResponse(
                asset_id=asset.id,
                bucket_name=asset.bucket_name,
                object_key=asset.object_key,
                strategy="multipart",
                upload_id=upload_id,
                part_size_bytes=part_size,
                parts=parts,
            )

        presigned_url = s3_client.generate_presigned_put_url(
            bucket=asset.bucket_name,
            key=asset.object_key,
            content_type=asset.content_type,
            expires_in=settings.presigned_url_expiry_seconds,
        )
        return UploadInitiateResponse(
            asset_id=asset.id,
            bucket_name=asset.bucket_name,
            object_key=asset.object_key,
            strategy="direct",
            presigned_url=presigned_url,
        )
    except Exception:
        asset.status = "failed"
        db.commit()
        raise


def complete_upload(
    db: Session,
    asset_id: uuid.UUID,
    payload: UploadCompleteRequest,
    s3_client: SupabaseS3Client,
) -> AudioAsset:
    """Finalize S3 upload (if multipart), verify object size, and mark asset uploaded."""
    asset = _get_asset_or_404(db, asset_id)
    if asset.status == "aborted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot complete an aborted upload.",
        )

    if payload.upload_id:
        if not payload.parts:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Multipart completion requires uploaded part ETags.",
            )
        s3_client.complete_multipart_upload(
            bucket=asset.bucket_name,
            key=asset.object_key,
            upload_id=payload.upload_id,
            parts=payload.parts,
        )

    head = s3_client.head_object(bucket=asset.bucket_name, key=asset.object_key)
    actual_size = int(head["ContentLength"])
    asset.actual_size_bytes = actual_size

    if payload.checksum:
        asset.checksum = payload.checksum

    if actual_size != asset.expected_size_bytes:
        asset.status = "failed"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Uploaded size mismatch: expected {asset.expected_size_bytes} bytes, "
                f"got {actual_size} bytes."
            ),
        )

    asset.status = "uploaded"
    db.commit()
    db.refresh(asset)
    return asset


def abort_upload(
    db: Session,
    asset_id: uuid.UUID,
    payload: UploadAbortRequest,
    s3_client: SupabaseS3Client,
) -> AudioAsset:
    """Abort an in-progress S3 multipart upload (if applicable) and mark asset aborted."""
    asset = _get_asset_or_404(db, asset_id)
    upload_mode = "multipart" if payload.upload_id else "direct"
    logger.warning(
        "Aborting %s upload for asset_id=%s (object_key=%s): %s",
        upload_mode,
        asset.id,
        asset.object_key,
        payload.reason or "No reason provided",
    )
    if payload.upload_id:
        s3_client.abort_multipart_upload(
            bucket=asset.bucket_name,
            key=asset.object_key,
            upload_id=payload.upload_id,
        )

    asset.status = "aborted"
    db.commit()
    db.refresh(asset)
    return asset


def get_audio_asset(db: Session, asset_id: uuid.UUID) -> AudioAsset:
    """Retrieve an audio_assets record by ID."""
    return _get_asset_or_404(db, asset_id)
