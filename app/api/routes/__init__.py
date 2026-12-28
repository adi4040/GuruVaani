from fastapi import APIRouter

from app.api.routes import jobs, upload

api_router = APIRouter()
api_router.include_router(upload.router, tags=["uploads"])
api_router.include_router(jobs.router, tags=["ingestion-jobs"])
