from dataclasses import dataclass, field
import os

from dotenv import load_dotenv

load_dotenv()

DEFAULT_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".mpeg", ".json", ".txt"}
)


@dataclass(frozen=True)
class Settings:
    """Application configuration loaded from environment variables."""

    app_name: str = os.getenv("APP_NAME", "GuruVaani Backend")
    api_v1_prefix: str = "/api/v1"

    database_url: str = os.getenv("DATABASE_URL", "")

    # Supabase S3-compatible storage settings
    supabase_s3_endpoint: str = os.getenv("SUPABASE_S3_ENDPOINT", "")
    supabase_s3_region: str = os.getenv("SUPABASE_S3_REGION", "us-east-1")
    supabase_s3_access_key_id: str = os.getenv("SUPABASE_S3_ACCESS_KEY_ID", "")
    supabase_s3_secret_access_key: str = os.getenv("SUPABASE_S3_SECRET_ACCESS_KEY", "")
    supabase_s3_bucket: str = os.getenv("SUPABASE_S3_BUCKET", "")

    # Upload thresholds and constraints
    max_upload_size_bytes: int = int(os.getenv("MAX_UPLOAD_SIZE_MB", "1024")) * 1024 * 1024
    multipart_threshold_bytes: int = int(os.getenv("MULTIPART_THRESHOLD_MB", "25")) * 1024 * 1024
    multipart_part_size_bytes: int = int(os.getenv("MULTIPART_PART_SIZE_MB", "10")) * 1024 * 1024
    presigned_url_expiry_seconds: int = int(os.getenv("PRESIGNED_URL_EXPIRY_SECONDS", "3600"))
    allowed_extensions: frozenset[str] = field(default=DEFAULT_ALLOWED_EXTENSIONS)


settings = Settings()


def get_settings() -> Settings:
    """FastAPI dependency returning application settings."""
    return settings

