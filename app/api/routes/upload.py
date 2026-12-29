from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.upload import (
    AudioAssetResponse,
    UploadAbortRequest,
    UploadCompleteRequest,
    UploadInitiateRequest,
    UploadInitiateResponse,
)
from app.services.indexing import index_audio_asset
from app.services.s3_storage import SupabaseS3Client, get_s3_client
from app.services.storage import (
    abort_upload,
    complete_upload,
    get_audio_asset,
    initiate_upload,
    list_audio_assets,
)

router = APIRouter(prefix="/uploads")


@router.get(
    "",
    response_model=list[AudioAssetResponse],
    status_code=status.HTTP_200_OK,
)
def list_uploads_endpoint(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[AudioAssetResponse]:
    """List audio assets ordered newest-first."""
    return list_audio_assets(db=db, status_filter=status_filter, limit=limit)


@router.post(
    "/initiate",
    response_model=UploadInitiateResponse,
    status_code=status.HTTP_201_CREATED,
)
def initiate_upload_endpoint(
    payload: UploadInitiateRequest,
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
    s3_client: SupabaseS3Client = Depends(get_s3_client),
) -> UploadInitiateResponse:
    """Initiate a direct (<= 25 MB) or multipart (> 25 MB) pre-signed S3 upload."""
    return initiate_upload(db=db, payload=payload, settings=app_settings, s3_client=s3_client)


@router.post(
    "/{asset_id}/complete",
    response_model=AudioAssetResponse,
    status_code=status.HTTP_200_OK,
)
def complete_upload_endpoint(
    asset_id: UUID,
    payload: UploadCompleteRequest,
    db: Session = Depends(get_db),
    s3_client: SupabaseS3Client = Depends(get_s3_client),
) -> AudioAssetResponse:
    """Complete and verify an uploaded object in Supabase S3."""
    return complete_upload(db=db, asset_id=asset_id, payload=payload, s3_client=s3_client)


@router.post(
    "/{asset_id}/abort",
    response_model=AudioAssetResponse,
    status_code=status.HTTP_200_OK,
)
def abort_upload_endpoint(
    asset_id: UUID,
    payload: UploadAbortRequest,
    db: Session = Depends(get_db),
    s3_client: SupabaseS3Client = Depends(get_s3_client),
) -> AudioAssetResponse:
    """Abort an in-progress upload and mark the audio_assets record aborted."""
    return abort_upload(db=db, asset_id=asset_id, payload=payload, s3_client=s3_client)


@router.get(
    "/{asset_id}",
    response_model=AudioAssetResponse,
    status_code=status.HTTP_200_OK,
)
def get_upload_endpoint(
    asset_id: UUID,
    db: Session = Depends(get_db),
) -> AudioAssetResponse:
    """Fetch the current audio_assets status and metadata."""
    return get_audio_asset(db=db, asset_id=asset_id)


@router.post(
    "/{asset_id}/index",
    response_model=AudioAssetResponse,
    status_code=status.HTTP_200_OK,
)
def index_audio_asset_endpoint(
    asset_id: UUID,
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
    s3_client: SupabaseS3Client = Depends(get_s3_client),
) -> AudioAssetResponse:
    """Download the ingested transcript for an asset and store chunk vectors."""
    asset = get_audio_asset(db=db, asset_id=asset_id)
    try:
        return index_audio_asset(
            db=db,
            asset=asset,
            settings=app_settings,
            s3_client=s3_client,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to index audio asset.",
        ) from exc
