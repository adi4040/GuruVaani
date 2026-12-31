from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import load_dotenv

_ROOT_ENV = Path(__file__).resolve().parents[4] / ".env"
_API_ENV = Path(__file__).resolve().parents[2] / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV)
if _API_ENV.exists():
    load_dotenv(_API_ENV)
load_dotenv()


def _parse_cors_origins(raw: str) -> tuple[str, ...]:
    origins = tuple(origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip())
    return origins or ("http://localhost:3000", "http://127.0.0.1:3000")

DEFAULT_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".mpeg", ".json", ".txt"}
)


@dataclass(frozen=True)
class Settings:
    """Application configuration loaded from environment variables."""

    app_name: str = os.getenv("APP_NAME", "GuruVaani Backend")
    api_v1_prefix: str = "/api/v1"
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: _parse_cors_origins(
            os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
        )
    )

    database_url: str = os.getenv("DATABASE_URL", "")

    # Supabase S3-compatible storage settings
    supabase_s3_endpoint: str = os.getenv("SUPABASE_S3_ENDPOINT", "")
    supabase_s3_region: str = os.getenv("SUPABASE_S3_REGION", "us-east-1")
    supabase_s3_access_key_id: str = os.getenv("SUPABASE_S3_ACCESS_KEY_ID", "")
    supabase_s3_secret_access_key: str = os.getenv("SUPABASE_S3_SECRET_ACCESS_KEY", "")
    supabase_s3_bucket: str = os.getenv("SUPABASE_S3_BUCKET", "")
    transcript_s3_bucket: str = os.getenv("TRANSCRIPT_S3_BUCKET", "transcripts")

    # Upload thresholds and constraints
    max_upload_size_bytes: int = int(os.getenv("MAX_UPLOAD_SIZE_MB", "1024")) * 1024 * 1024
    multipart_threshold_bytes: int = int(os.getenv("MULTIPART_THRESHOLD_MB", "25")) * 1024 * 1024
    multipart_part_size_bytes: int = int(os.getenv("MULTIPART_PART_SIZE_MB", "10")) * 1024 * 1024
    presigned_url_expiry_seconds: int = int(os.getenv("PRESIGNED_URL_EXPIRY_SECONDS", "3600"))
    allowed_extensions: frozenset[str] = field(default=DEFAULT_ALLOWED_EXTENSIONS)

    # Gemini, vector store, indexing, and RAG settings
    google_api_key: str = os.getenv("GOOGLE_API_KEY", "")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "gemini-embedding-2")
    embedding_dimensions: int = int(os.getenv("EMBEDDING_DIMENSIONS", "1536"))
    chat_model: str = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
    vector_table_name: str = os.getenv("VECTOR_TABLE_NAME", "guruvaani_documents")
    rag_top_k: int = int(os.getenv("RAG_TOP_K", "3"))
    indexing_batch_size: int = int(os.getenv("INDEXING_BATCH_SIZE", "50"))
    indexing_batch_sleep_seconds: float = float(os.getenv("INDEXING_BATCH_SLEEP_SECONDS", "35"))


settings = Settings()


def get_settings() -> Settings:
    """FastAPI dependency returning application settings."""
    return settings

