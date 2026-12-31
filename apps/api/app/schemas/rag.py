from pydantic import BaseModel, Field, field_validator


class RagQueryRequest(BaseModel):
    """Payload for querying indexed discourse transcripts via RAG."""

    question: str = Field(..., min_length=1, max_length=2000)

    @field_validator("question")
    @classmethod
    def _strip_non_empty_question(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Question must not be blank.")
        return stripped


class RagSourceCitation(BaseModel):
    """Summary and source citation metadata for one retrieved chunk."""

    doc_id: int
    summary: str
    file: str | None = None
    language: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None


class RagQueryResponse(BaseModel):
    """Structured RAG response containing up to 3 cited source summaries."""

    answer: str | None = None
    sources: list[RagSourceCitation] = Field(default_factory=list, max_length=3)
