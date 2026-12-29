from pydantic import BaseModel, Field, field_validator


class RagQueryRequest(BaseModel):
    """Payload for querying indexed discourse transcripts via RAG."""

    question: str = Field(..., min_length=1, max_length=2000)
    k: int | None = Field(default=None, ge=1, le=10)
    language: str | None = None
    file: str | None = None

    @field_validator("question")
    @classmethod
    def _strip_non_empty_question(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Question must not be blank.")
        return stripped


class RagQueryResponse(BaseModel):
    """Structured RAG answer with optional source chunk citation."""

    answer: str
    doc_id: int | None = None
    file: str | None = None
    language: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
