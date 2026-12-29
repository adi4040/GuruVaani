import asyncio
from functools import lru_cache
import logging
import sys
from typing import Literal

from langchain_core.prompts import PromptTemplate
from langchain_core.runnables import (
    RunnableBranch,
    RunnableLambda,
    RunnableParallel,
    RunnablePassthrough,
)
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.services.indexing import get_vector_store

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = logging.getLogger(__name__)


class Summary(BaseModel):
    """Structured LLM answer referencing a retrieved chunk."""

    doc_id: int | None = Field(
        default=None,
        description="Integer id assigned to the chunk used for the answer.",
    )
    summary: str | Literal["IDK"] = Field(
        description="Answer to the query using only the provided context.",
    )
    file: str | None = None
    language: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None


PROMPT = PromptTemplate(
    template="""
    You are a helpful AI assistant for GuruVaani.
    Context: {context}
    Query: {query}

    Answer using only the provided context. Do not invent anything new.
    Set doc_id to the id of the most relevant context chunk.
    If the context does not contain the answer, return summary as 'IDK'.
    Always start with "Swamiji says .." only when the answer is not 'IDK'.
    """,
    input_variables=["context", "query"],
)


def assign_ids(documents) -> list[dict]:
    """Attach sequential 1-based doc_id integers to retrieved documents."""
    return [
        {
            "doc_id": index,
            "content": doc.page_content,
            "metadata": doc.metadata,
        }
        for index, doc in enumerate(documents, start=1)
    ]


def metadata_extraction(documents) -> list[dict]:
    """Extract chunk metadata keyed by sequential 1-based doc_id."""
    return [
        {"doc_id": index, **doc.metadata}
        for index, doc in enumerate(documents, start=1)
    ]


def retrieve_documents(
    question: str,
    k: int,
    settings: Settings,
    language: str | None = None,
    file: str | None = None,
):
    """Retrieve top-k similar transcript chunks with optional language/file filters."""
    filters: dict[str, str] = {}
    if language:
        filters["language"] = language
    if file:
        filters["file"] = file

    store = get_vector_store(settings)
    if filters:
        return store.similarity_search(question, k=k, filter=filters)
    return store.similarity_search(question, k=k)


@lru_cache(maxsize=1)
def get_structured_model(settings: Settings):
    """Return a cached Gemini chat model configured for structured Summary output."""
    if not settings.google_api_key:
        raise RuntimeError("GOOGLE_API_KEY is not configured.")
    model = ChatGoogleGenerativeAI(
        model=settings.chat_model,
        google_api_key=settings.google_api_key,
    )
    return model.with_structured_output(Summary)


def mapping_meta_with_llmresponse(data: dict) -> Summary:
    """Attach citation metadata from the selected doc_id unless the answer is IDK."""
    response: Summary = data["response"]
    if response.summary == "IDK" or response.doc_id is None:
        response.doc_id = None
        response.file = None
        response.language = None
        response.start_sec = None
        response.end_sec = None
        return response

    metadata = data["metadata"]
    matched = next(
        (meta for meta in metadata if meta["doc_id"] == response.doc_id),
        None,
    )
    if matched:
        response.file = matched.get("file")
        response.language = matched.get("language")
        response.start_sec = matched.get("start_sec")
        response.end_sec = matched.get("end_sec")
    else:
        response.file = None
        response.language = None
        response.start_sec = None
        response.end_sec = None
    return response


def build_rag_chain(settings: Settings):
    """Build the LCEL retrieval, structured generation, and citation mapping chain."""
    retrieval_chain = RunnableParallel(
        docs=RunnableLambda(
            lambda payload: retrieve_documents(
                question=payload["question"],
                k=payload["k"],
                settings=settings,
                language=payload.get("language"),
                file=payload.get("file"),
            )
        ),
        question=RunnableLambda(lambda payload: payload["question"]),
    )

    processing_chain = RunnableParallel(
        context=RunnableLambda(lambda data: assign_ids(data["docs"])),
        metadata=RunnableLambda(lambda data: metadata_extraction(data["docs"])),
        query=RunnableLambda(lambda data: data["question"]),
    )

    llm_generation_chain = (
        RunnableLambda(lambda data: {"context": data["context"], "query": data["query"]})
        | PROMPT
        | RunnableLambda(lambda prompt_value: get_structured_model(settings).invoke(prompt_value))
    )

    generation_chain = RunnableBranch(
        (
            lambda data: not data["context"],
            RunnableLambda(lambda _: Summary(doc_id=None, summary="IDK")),
        ),
        llm_generation_chain,
    )

    return (
        retrieval_chain
        | processing_chain
        | RunnablePassthrough.assign(response=generation_chain)
        | RunnableLambda(mapping_meta_with_llmresponse)
    )


def answer_question(
    question: str,
    settings: Settings,
    k: int | None = None,
    language: str | None = None,
    file: str | None = None,
) -> Summary:
    """Run the RAG pipeline and return the structured answer with citation metadata."""
    chain = build_rag_chain(settings)
    return chain.invoke(
        {
            "question": question,
            "k": k or settings.rag_top_k,
            "language": language,
            "file": file,
        }
    )
