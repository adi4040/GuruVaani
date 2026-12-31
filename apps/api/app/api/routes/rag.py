import logging

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import Settings, get_settings
from app.schemas.rag import RagQueryRequest, RagQueryResponse, RagSourceCitation
from app.services.rag import answer_question

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/rag")


@router.post(
    "/query",
    response_model=RagQueryResponse,
    status_code=status.HTTP_200_OK,
)
def rag_query_endpoint(
    payload: RagQueryRequest,
    app_settings: Settings = Depends(get_settings),
) -> RagQueryResponse:
    """Answer a question over indexed discourse transcripts with up to 3 source summaries."""
    try:
        result = answer_question(
            question=payload.question,
            settings=app_settings,
        )
    except HTTPException:
        raise
    except RuntimeError as exc:
        logger.error("RAG configuration error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.error("RAG query execution failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to generate answer from RAG pipeline.",
        ) from exc

    return RagQueryResponse(
        answer=result.answer,
        sources=[
            RagSourceCitation(
                doc_id=source.doc_id,
                summary=source.summary,
                file=source.file,
                language=source.language,
                start_sec=source.start_sec,
                end_sec=source.end_sec,
            )
            for source in result.sources
        ],
    )
