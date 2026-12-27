from pydantic import BaseModel


class UploadResponse(BaseModel):
    """Metadata returned after a file is uploaded and saved."""

    filename: str
    saved_as: str
    content_type: str | None = None
    size_bytes: int
    stored_path: str
