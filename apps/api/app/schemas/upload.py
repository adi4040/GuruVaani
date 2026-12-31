from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class UploadInitiateRequest(BaseModel):
    """Payload to initiate a direct or multipart pre-signed upload."""

    filename: str = Field(..., min_length=1)
    content_type: str = Field(default="application/octet-stream", min_length=1)
    expected_size_bytes: int = Field(..., gt=0)
    checksum: str | None = None


class UploadPartURL(BaseModel):
    """Pre-signed URL assigned to a single multipart upload part."""

    part_number: int
    presigned_url: str


class UploadInitiateResponse(BaseModel):
    """Response containing strategy details and pre-signed upload URL(s)."""

    asset_id: UUID
    bucket_name: str
    object_key: str
    strategy: Literal["direct", "multipart"]
    presigned_url: str | None = None
    upload_id: str | None = None
    part_size_bytes: int | None = None
    parts: list[UploadPartURL] = Field(default_factory=list)


class CompletedPart(BaseModel):
    """Part number and ETag returned by S3 after uploading a part."""

    part_number: int = Field(..., ge=1)
    etag: str = Field(..., min_length=1)


class UploadCompleteRequest(BaseModel):
    """Payload sent after client finishes uploading to S3."""

    upload_id: str | None = None
    parts: list[CompletedPart] = Field(default_factory=list)
    checksum: str | None = None
    language: str = Field(default="hi", min_length=1)


class UploadAbortRequest(BaseModel):
    """Payload sent to abort an in-progress or failed upload."""

    upload_id: str | None = None
    reason: str | None = None


class AudioAssetResponse(BaseModel):
    """Serialized audio_assets database record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    bucket_name: str
    object_key: str
    original_filename: str
    content_type: str
    expected_size_bytes: int
    actual_size_bytes: int | None = None
    checksum: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class IngestionJobResponse(BaseModel):
    """Serialized ingestion_jobs database record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_name: str
    bucket_name: str
    storage_path: str
    language: str
    status: str
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
