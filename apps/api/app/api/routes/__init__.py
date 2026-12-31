from fastapi import APIRouter

from app.api.routes import jobs, rag, upload

api_router = APIRouter()
api_router.include_router(upload.router, tags=["uploads"])
api_router.include_router(jobs.router, tags=["ingestion-jobs"])
api_router.include_router(rag.router, tags=["rag"])
