from fastapi import APIRouter, File, UploadFile, status

from app.core.config import settings
from app.schemas.upload import UploadResponse
from app.services.storage import save_upload_file

router = APIRouter()


@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_file(file: UploadFile = File(...)) -> UploadResponse:
    """Upload a media or transcript file for backend processing."""
    return await save_upload_file(file=file, settings=settings)
