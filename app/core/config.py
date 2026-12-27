from dataclasses import dataclass, field
from pathlib import Path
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
    upload_dir: Path = Path(os.getenv("UPLOAD_DIR", "uploads"))
    max_upload_size_bytes: int = int(os.getenv("MAX_UPLOAD_SIZE_MB", "100")) * 1024 * 1024
    allowed_extensions: frozenset[str] = field(default=DEFAULT_ALLOWED_EXTENSIONS)


settings = Settings()
