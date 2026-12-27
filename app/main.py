from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import api_router, health
from app.core.config import settings


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize required runtime directories on application startup."""
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.include_router(health.router)
app.include_router(api_router, prefix=settings.api_v1_prefix)
