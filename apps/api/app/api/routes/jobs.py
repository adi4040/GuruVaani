from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.models import IngestionJobStatus
from app.db.session import get_db
from app.schemas.upload import IngestionJobResponse
from app.services.storage import get_ingestion_job, list_ingestion_jobs

router = APIRouter(prefix="/ingestion-jobs")


@router.get(
    "",
    response_model=list[IngestionJobResponse],
    status_code=status.HTTP_200_OK,
)
def list_ingestion_jobs_endpoint(
    status_filter: IngestionJobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[IngestionJobResponse]:
    """List ingestion jobs ordered newest-first."""
    return list_ingestion_jobs(db=db, status_filter=status_filter, limit=limit)


@router.get(
    "/{job_id}",
    response_model=IngestionJobResponse,
    status_code=status.HTTP_200_OK,
)
def get_ingestion_job_endpoint(
    job_id: UUID,
    db: Session = Depends(get_db),
) -> IngestionJobResponse:
    """Fetch a single ingestion job by ID."""
    return get_ingestion_job(db=db, job_id=job_id)
