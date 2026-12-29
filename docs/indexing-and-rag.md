# Wiring Indexing and RAG into the GuruVaani Backend

This guide moves the hardcoded scripts in `experiments/` into the FastAPI backend:

- `experiments/indexing.py` -> `app/services/indexing.py`
- `experiments/rag.py` -> `app/services/rag.py`
- RAG API -> `app/api/routes/rag.py`
- Streamlit UI -> new "Ask GuruVaani" page in `frontend/app.py`

## Scope and Ownership

- `ingestion_jobs` is only for ingestion. It is already populated and finished by the Kaggle worker. Do not add columns, constraints, or new statuses to `ingestion_jobs`.
- The Kaggle worker updates `audio_assets.status` to `INGESTED` when transcription is complete.
- Indexing is driven by `audio_assets` rows in status `INGESTED`.
- For a given audio asset, the corresponding `ingestion_jobs` row is looked up by `(bucket_name, storage_path)` matching `audio_assets.(bucket_name, object_key)`.
- The transcript JSON location comes from that `ingestion_jobs` row (`bucket_name` and `storage_path`).
- Indexing progress is tracked on `audio_assets.status`: `INGESTED` -> `INDEXING` -> `INDEXED`, or `FAILED` on error.

## 1. Target Flow

```text
Audio upload -> audio_assets row -> ingestion_jobs row
                                      |
                                      v
                          Kaggle worker transcribes
                                      |
                                      v
                          audio_assets.status = INGESTED
                                      |
                                      v
                        app/services/indexing.py
                        - find ingestion_jobs row for audio_assets
                          (bucket_name + object_key == bucket_name + storage_path)
                        - download transcript JSON from that bucket/path
                        - parse .chunks[]
                        - embed in batches (Gemini)
                        - replace vectors for this asset
                        - set audio_assets.status INDEXING -> INDEXED / FAILED
                                      |
                                      v
                         guruvaani_documents
                         (PGVectorStore)
                                      |
                                      v
User question -> POST /api/v1/rag/query
              -> app/services/rag.py
              - retrieve top-k chunks
              - build context with doc_id + metadata
              - Gemini structured output
              - map doc_id back to file/timestamps
              -> answer + citation
```

The transcript JSON currently has this shape:

```json
{
  "file": "...",
  "language": "hi",
  "duration": 123.4,
  "config": {},
  "segments": [{ "start": 2.46, "end": 3.88, "text": "..." }],
  "chunks": [{ "start": 2.46, "end": 71.88, "text": "..." }]
}
```

Index `chunks`, not `segments`. Each chunk already has `start`, `end`, and `text`.

## 2. Decisions Before Coding

1. **Transcript lookup.**
   Use the `ingestion_jobs` row associated with the audio asset. The lookup key is:
   - `audio_assets.bucket_name == ingestion_jobs.bucket_name`
   - `audio_assets.object_key == ingestion_jobs.storage_path`

   The transcript bucket and path are read from `ingestion_jobs.bucket_name` and `ingestion_jobs.storage_path` through a single `resolve_transcript_location(job)` function. If your worker stores the transcript under a derived key (for example, alongside the audio path), keep that convention inside this one function.

2. **Status tracking.**
   Use `audio_assets.status` only:
   - `INGESTED` (set by the Kaggle worker)
   - `INDEXING` (set by the indexer before downloading/embedding)
   - `INDEXED` (set after all vector batches are stored)
   - `FAILED` (set if indexing fails)

   Do not modify `IngestionJobStatus` or `ingestion_jobs` rows.

3. **Vector metadata.**
   The experiment stores `file`, `language`, `start_sec`, `end_sec`. Add `asset_id` and `chunk_index` so re-indexing one asset is safe and citations can be traced. `PGVectorStore.delete(filter=...)` only works on `metadata_columns`, not on `langchain_metadata`.

4. **Idempotency.**
   Use deterministic document IDs (`uuid5` from `asset_id + chunk_index`). Before adding chunks for an asset, delete existing rows with `filter={"asset_id": str(asset.id)}`.

5. **Failure behavior.**
   Indexing failures set `audio_assets.status` to `FAILED` and log the exception. Re-running indexing through the manual endpoint or a retry loop should be safe.

## 3. Configuration

Extend `Settings` in `app/core/config.py`:

```python
@dataclass(frozen=True)
class Settings:
    # existing fields...

    google_api_key: str = os.getenv("GOOGLE_API_KEY", "")

    embedding_model: str = os.getenv("EMBEDDING_MODEL", "gemini-embedding-2")
    embedding_dimensions: int = int(os.getenv("EMBEDDING_DIMENSIONS", "1536"))
    chat_model: str = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")

    vector_table_name: str = os.getenv("VECTOR_TABLE_NAME", "guruvaani_documents")
    rag_top_k: int = int(os.getenv("RAG_TOP_K", "3"))

    indexing_batch_size: int = int(os.getenv("INDEXING_BATCH_SIZE", "50"))
    indexing_batch_sleep_seconds: float = float(os.getenv("INDEXING_BATCH_SLEEP_SECONDS", "35"))
```

Add the same keys to `.env.example`:

```dotenv
GOOGLE_API_KEY=your-google-api-key

EMBEDDING_MODEL=gemini-embedding-2
EMBEDDING_DIMENSIONS=1536
CHAT_MODEL=gemini-3.5-flash-lite

VECTOR_TABLE_NAME=guruvaani_documents
RAG_TOP_K=3
INDEXING_BATCH_SIZE=50
INDEXING_BATCH_SLEEP_SECONDS=35
```

No transcript bucket setting is needed: the transcript location is read from the `ingestion_jobs` row.

`requirements.txt` already contains `langchain-postgres`, `langchain-google-genai`, `langchain-core`, and `jq`. No new dependency is required if transcript JSON is parsed with the standard `json` module.

## 4. Database Migration

Create `sql/004_add_vector_metadata.sql`. This migration only adds metadata columns to the vector table. It does not touch `ingestion_jobs` and does not add any constraints.

```sql
ALTER TABLE public.guruvaani_documents
    ADD COLUMN IF NOT EXISTS asset_id TEXT,
    ADD COLUMN IF NOT EXISTS chunk_index INTEGER;

CREATE INDEX IF NOT EXISTS ix_guruvaani_documents_asset_id
    ON public.guruvaani_documents (asset_id);
```

If `guruvaani_documents` does not exist yet, create it with the same columns the experiment expects. The table must contain:

- `langchain_id` (UUID primary key)
- `content` (TEXT)
- `embedding` (vector(1536))
- `file` (TEXT)
- `language` (TEXT)
- `start_sec` (DOUBLE PRECISION)
- `end_sec` (DOUBLE PRECISION)
- `asset_id` (TEXT)
- `chunk_index` (INTEGER)
- `langchain_metadata` (JSONB, optional if using `PGVectorStore` default)

No ORM model changes are required for `IngestionJob`. `AudioAsset.status` is already a plain `str` column in `app/db/models.py`. If your deployed `audio_assets` table has a `CHECK` constraint on `status`, make sure it already permits the values your worker writes (`INGESTED`) and the values the indexer writes (`INDEXING`, `INDEXED`, `FAILED`). Do not change `ingestion_jobs`.

## 5. Download Transcripts from S3

Add one method to `SupabaseS3Client` in `app/services/s3_storage.py`. It follows the existing `head_object` error handling style.

```python
def get_object_bytes(self, bucket: str, key: str) -> bytes:
    client = self._get_client()
    try:
        response = client.get_object(Bucket=bucket, Key=key)
        return response["Body"].read()
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in {"404", "NoSuchKey", "NotFound"}:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Transcript object not found in storage.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to download transcript: {exc}",
        ) from exc
    except BotoCoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to download transcript: {exc}",
        ) from exc
```

## 6. Indexing Service

Create `app/services/indexing.py`. This replaces the hardcoded paths and metadata from `experiments/indexing.py` with values from `audio_assets`, `ingestion_jobs`, and the transcript JSON.

```python
import asyncio
from functools import lru_cache
import json
import logging
import sys
import time
import uuid

from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_postgres import PGEngine, PGVectorStore
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import AudioAsset, IngestionJob
from app.db.session import normalize_database_url
from app.services.s3_storage import SupabaseS3Client

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_embeddings(settings: Settings) -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(
        model=settings.embedding_model,
        output_dimensionality=settings.embedding_dimensions,
        google_api_key=settings.google_api_key,
    )


@lru_cache(maxsize=1)
def get_pg_engine(settings: Settings) -> PGEngine:
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    return PGEngine.from_connection_string(url=normalize_database_url(settings.database_url))


@lru_cache(maxsize=1)
def get_vector_store(settings: Settings) -> PGVectorStore:
    return PGVectorStore.create_sync(
        engine=get_pg_engine(settings),
        embedding_service=get_embeddings(settings),
        table_name=settings.vector_table_name,
        id_column="langchain_id",
        content_column="content",
        embedding_column="embedding",
        metadata_columns=[
            "file",
            "language",
            "start_sec",
            "end_sec",
            "asset_id",
            "chunk_index",
        ],
    )


def get_ingestion_job_for_asset(db: Session, asset: AudioAsset) -> IngestionJob | None:
    stmt = select(IngestionJob).where(
        IngestionJob.bucket_name == asset.bucket_name,
        IngestionJob.storage_path == asset.object_key,
    )
    return db.scalar(stmt)


def resolve_transcript_location(job: IngestionJob) -> tuple[str, str]:
    return job.bucket_name, job.storage_path


def parse_transcript(payload: bytes) -> tuple[list[dict], dict]:
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Transcript is not valid UTF-8 JSON.") from exc

    chunks = data.get("chunks")
    if not isinstance(chunks, list) or not chunks:
        raise ValueError("Transcript has no chunks to index.")
    return chunks, data


def build_documents(
    asset: AudioAsset,
    job: IngestionJob,
    chunks: list[dict],
    transcript_data: dict,
) -> list[Document]:
    file_name = asset.original_filename or job.file_name or transcript_data.get("file") or "unknown"
    language = job.language or transcript_data.get("language") or "hi"
    documents: list[Document] = []

    for index, chunk in enumerate(chunks):
        text = str(chunk.get("text") or "").strip()
        if not text:
            continue

        start = float(chunk.get("start", 0.0))
        end = float(chunk.get("end", 0.0))
        doc_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"guruvaani:{asset.id}:{index}"))

        documents.append(
            Document(
                id=doc_id,
                page_content=text,
                metadata={
                    "file": file_name,
                    "language": language,
                    "start_sec": start,
                    "end_sec": end,
                    "asset_id": str(asset.id),
                    "chunk_index": index,
                },
            )
        )

    if not documents:
        raise ValueError("Transcript chunks contained no non-empty text.")
    return documents


def index_audio_asset(
    db: Session,
    asset: AudioAsset,
    settings: Settings,
    s3_client: SupabaseS3Client,
) -> AudioAsset:
    asset_id = asset.id
    if asset.status == "INDEXED":
        return asset

    asset.status = "INDEXING"
    db.commit()

    try:
        job = get_ingestion_job_for_asset(db, asset)
        if job is None:
            raise ValueError(
                f"No ingestion job found for asset_id={asset_id} "
                f"bucket={asset.bucket_name} key={asset.object_key}."
            )

        bucket, key = resolve_transcript_location(job)
        payload = s3_client.get_object_bytes(bucket=bucket, key=key)
        chunks, transcript_data = parse_transcript(payload)
        documents = build_documents(asset, job, chunks, transcript_data)

        store = get_vector_store(settings)
        store.delete(filter={"asset_id": str(asset_id)})

        for start_index in range(0, len(documents), settings.indexing_batch_size):
            batch = documents[start_index:start_index + settings.indexing_batch_size]
            store.add_documents(batch)
            if start_index + settings.indexing_batch_size < len(documents):
                time.sleep(settings.indexing_batch_sleep_seconds)

        asset.status = "INDEXED"
        db.commit()
        db.refresh(asset)
        logger.info("Indexed asset_id=%s chunks=%s", asset_id, len(documents))
        return asset
    except Exception:
        logger.exception("Indexing failed for asset_id=%s", asset_id)
        db.rollback()
        failed_asset = db.get(AudioAsset, asset_id)
        if failed_asset is not None:
            failed_asset.status = "FAILED"
            db.commit()
        raise


def delete_asset_vectors(asset_id: uuid.UUID, settings: Settings) -> None:
    get_vector_store(settings).delete(filter={"asset_id": str(asset_id)})
```

Notes:

- `lru_cache` receives `Settings`, which is hashable because it is a frozen dataclass. Keep using the shared `settings` singleton from `app.core.config`.
- `PGVectorStore` and `PGEngine` are process-wide clients. Do not create a new store per request.
- On Windows the selector event loop policy is set before the cached engine is created, matching the experiments.
- `start_sec`/`end_sec` are stored as floats and map directly to the existing metadata columns.
- The deterministic UUIDs plus delete-by-`asset_id` make retries safe.
- Batch size and sleep are configurable so Gemini rate limits can be tuned without code changes.
- `ingestion_jobs` is only read to find the transcript bucket/path. It is never updated by indexing.

## 7. Trigger Indexing After Ingestion

In the uploaded documents section, the user is able to see the status of the file already, if the status is ingested, then only a button "Index" will be shown to the user. CLicking on that button, the indexing will be triggered for that particular file.

If multiple indexer processes may run at once, claim each asset with `SELECT ... FOR UPDATE SKIP LOCKED` on `audio_assets` before setting `INDEXING`. Do not change `ingestion_jobs`.

Do not mark an asset `INDEXED` anywhere except after all vector batches are stored.

## 8. RAG Service

Create `app/services/rag.py`. This keeps the LCEL shape from `experiments/rag.py`, but replaces hardcoded configuration with settings and adds metadata filters.

```python
import asyncio
from functools import lru_cache
import logging
import sys
from typing import Literal

from langchain_core.prompts import PromptTemplate
from langchain_core.runnables import (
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
    return [
        {
            "doc_id": index,
            "content": doc.page_content,
            "metadata": doc.metadata,
        }
        for index, doc in enumerate(documents, start=1)
    ]


def metadata_extraction(documents) -> list[dict]:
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
    model = ChatGoogleGenerativeAI(
        model=settings.chat_model,
        google_api_key=settings.google_api_key,
    )
    return model.with_structured_output(Summary)


def mapping_meta_with_llmresponse(data: dict) -> Summary:
    response: Summary = data["response"]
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
    return response


def build_rag_chain(settings: Settings):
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

    generation_chain = (
        RunnableLambda(lambda data: {"context": data["context"], "query": data["query"]})
        | PROMPT
        | get_structured_model(settings)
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
    chain = build_rag_chain(settings)
    return chain.invoke(
        {
            "question": question,
            "k": k or settings.rag_top_k,
            "language": language,
            "file": file,
        }
    )
```

Notes:

- The experiment used `VectorStoreRetriever`; `similarity_search(..., filter=...)` is used here so per-request `language`/`file` filters are explicit.
- `Summary` carries `file` and `language` in addition to timestamps so the API can return a useful citation.
- Keep the prompt instruction strict; the model should return `IDK` instead of hallucinating when retrieval returns unrelated chunks.
- If you want multiple citations, return `metadata` from the chain and map all retrieved chunks, rather than only the LLM-selected `doc_id`.

## 9. RAG Schemas and Route

Create `app/schemas/rag.py`:

```python
from pydantic import BaseModel, Field


class RagQueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    k: int | None = Field(default=None, ge=1, le=10)
    language: str | None = None
    file: str | None = None


class RagQueryResponse(BaseModel):
    answer: str
    doc_id: int | None = None
    file: str | None = None
    language: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
```

Create `app/api/routes/rag.py`:

```python
from fastapi import APIRouter, Depends, status

from app.core.config import Settings, get_settings
from app.schemas.rag import RagQueryRequest, RagQueryResponse
from app.services.rag import answer_question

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
    result = answer_question(
        question=payload.question,
        settings=app_settings,
        k=payload.k,
        language=payload.language,
        file=payload.file,
    )
    return RagQueryResponse(
        answer=result.summary,
        doc_id=result.doc_id,
        file=result.file,
        language=result.language,
        start_sec=result.start_sec,
        end_sec=result.end_sec,
    )
```

Register it in `app/api/routes/__init__.py`:

```python
from fastapi import APIRouter

from app.api.routes import jobs, rag, upload

api_router = APIRouter()
api_router.include_router(upload.router, tags=["uploads"])
api_router.include_router(jobs.router, tags=["ingestion-jobs"])
api_router.include_router(rag.router, tags=["rag"])
```

Add a manual reindex endpoint to `app/api/routes/upload.py`. This is useful for backfilling existing `INGESTED` assets and for retrying `FAILED` assets.

```python
from app.core.config import Settings, get_settings
from app.services.indexing import index_audio_asset
from app.services.s3_storage import SupabaseS3Client, get_s3_client


@router.post(
    "/{asset_id}/index",
    response_model=AudioAssetResponse,
    status_code=status.HTTP_200_OK,
)
def index_audio_asset_endpoint(
    asset_id: UUID,
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
    s3_client: SupabaseS3Client = Depends(get_s3_client),
) -> AudioAssetResponse:
    asset = get_audio_asset(db=db, asset_id=asset_id)
    return index_audio_asset(
        db=db,
        asset=asset,
        settings=app_settings,
        s3_client=s3_client,
    )
```

Resulting endpoints:

- `POST /api/v1/rag/query`
- `POST /api/v1/uploads/{asset_id}/index`
- Existing `GET /api/v1/uploads/{asset_id}` now reflects `INGESTED`, `INDEXING`, `INDEXED`, and `FAILED`.
- `GET /api/v1/ingestion-jobs` remains unchanged and continues to show ingestion history only.

## 10. Streamlit Frontend

Update `frontend/app.py`:

1. Add an "Ask GuruVaani" navigation button in the sidebar using the existing `active_page` pattern.
2. Add a renderer that calls `POST /api/v1/rag/query`.

The existing "Documents Uploaded" page reads `ingestion_jobs` and shows ingestion statuses; leave it as the ingestion history view. If you want indexing status visible in the UI, add a separate audio-assets list endpoint later.

Minimal page function:

```python
def _render_ask_page(backend_url: str) -> None:
    st.subheader("Ask GuruVaani")
    question = st.text_area("Your question", placeholder="What is Swamiji talking about?")
    col_lang, col_k = st.columns(2)
    with col_lang:
        language = st.selectbox("Filter language", options=["All", "hi", "en", "gu", "mr", "sa"])
    with col_k:
        k = st.slider("Context chunks", min_value=1, max_value=10, value=3)

    if not st.button("Ask", type="primary"):
        return
    if not question.strip():
        st.warning("Enter a question.")
        return

    payload = {
        "question": question.strip(),
        "k": k,
        "language": None if language == "All" else language,
    }

    try:
        resp = requests.post(
            f"{backend_url}/api/v1/rag/query",
            json=payload,
            timeout=120,
        )
        if not resp.ok:
            st.error(f"Query failed ({resp.status_code}): {_extract_error_detail(resp)}")
            return
        data = resp.json()
        st.markdown(data["answer"])
        if data.get("doc_id") is not None:
            st.caption(
                f"Citation: {data.get('file') or '-'} | "
                f"{data.get('language') or '-'} | "
                f"{data.get('start_sec')}s - {data.get('end_sec')}s"
            )
    except requests.RequestException as exc:
        st.error(f"Backend unreachable: {exc}")
```

Wire it in `main()`:

```python
if st.button("Ask GuruVaani", use_container_width=True):
    if st.session_state["active_page"] != "ask":
        st.session_state["active_page"] = "ask"
        st.rerun()

if st.session_state["active_page"] == "ask":
    _render_ask_page(backend_url)
elif st.session_state["active_page"] == "documents":
    _render_uploaded_documents_page(backend_url)
else:
    _render_upload_page(backend_url, compute_checksum)
```

## 11. Tests

Follow the existing `unittest` + `TestClient` style in `tests/test_uploads.py`.

### `tests/test_indexing.py`

Cover:

- `get_ingestion_job_for_asset` finds the job by matching `bucket_name` and `storage_path` to `object_key`.
- `resolve_transcript_location` returns the job's bucket and path.
- `parse_transcript` accepts valid JSON with `chunks`.
- `parse_transcript` rejects invalid JSON and empty/missing `chunks`.
- `build_documents` produces one `Document` per non-empty chunk with the expected metadata (`asset_id`, `chunk_index`, `file`, `language`, `start_sec`, `end_sec`).
- Empty chunk text is skipped.
- Document IDs are deterministic for the same `asset_id` and chunk index.
- `index_audio_asset` sets status `INGESTED` -> `INDEXING` -> `INDEXED`.
- Existing vectors are deleted with `filter={"asset_id": str(asset.id)}` before adding.
- Batches respect `indexing_batch_size`.
- A missing ingestion job, download error, or embedding error sets status `FAILED`.
- Re-indexing an already `INDEXED` asset returns early.

Use a fake vector store with `delete`/`add_documents` recording calls, a fake S3 client with `get_object_bytes`, and a SQLite in-memory `AudioAsset` + `IngestionJob` pair, similar to `FakeS3Client` in the existing upload tests.

### `tests/test_rag.py`

Cover:

- `retrieve_documents` passes `language` and `file` filters to the vector store.
- `answer_question` maps the structured response `doc_id` to `file`, `language`, `start_sec`, and `end_sec`.
- `IDK` responses are returned without inventing timestamps when no chunk matches.
- `POST /api/v1/rag/query` validates empty questions and `k` bounds.
- Endpoint returns `answer` and citation fields.

Patch `app.services.rag.get_vector_store`, `get_structured_model`, or `app.api.routes.rag.answer_question` so tests never call Gemini or Supabase.

Run the suite with:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 12. Rollout Checklist

1. Apply `sql/004_add_vector_metadata.sql` to Supabase.
2. Add the new environment variables to the backend deployment.
3. Deploy the backend with `app/services/indexing.py`, `app/services/rag.py`, and the new route.
4. Confirm the Kaggle worker updates `audio_assets.status` to `INGESTED` after uploading the transcript.
5. Start the indexer loop or call `index_audio_asset` after ingestion.
6. Backfill existing assets by calling `POST /api/v1/uploads/{asset_id}/index` for assets in `INGESTED` or `FAILED`.
7. Verify rows in `guruvaani_documents` have `asset_id`, `file`, `language`, `start_sec`, and `end_sec`.
8. Smoke test `POST /api/v1/rag/query` with a known question from the indexed discourse.
9. Open the new Streamlit page and verify the answer and citation timestamps.

## 13. Pitfalls to Avoid

- **Do not modify `ingestion_jobs`.** It is a finished ingestion record; indexing only reads it to locate the transcript.
- **Do not index `segments`.** The experiment indexes `chunks`; keep that behavior unless you intentionally change chunking.
- **Do not let `init_db()` manage `guruvaani_documents`.** `PGVectorStore` owns that table, and `create_all()` will not add the new metadata columns.
- **Do not create a new `PGEngine` per request.** It starts a background event loop thread and opens a connection pool.
- **Do not change `EMBEDDING_DIMENSIONS` on an existing table.** The `vector(1536)` column dimension must match; changing it requires a new table or re-embedding all rows.
- **Do not log transcript text or API keys.** Log asset IDs, chunk counts, and error messages only.
- **Do not return raw provider errors to the frontend.** Convert them to sanitized HTTP errors in the route/service layer.
- **Do not rely on `file` alone for re-indexing.** Multiple assets can share a filename; always filter by `asset_id`.
- **Keep transcript path conventions in one place.** If the worker stores the transcript under a derived key, implement it only in `resolve_transcript_location`.
- **Keep Gemini rate limits in mind.** The 50-doc batch and 35-second pause come from the experiment; tune via settings if you upgrade the API quota.
- **Add authentication before exposing `/api/v1/rag/query` publicly.** The current upload and job endpoints are unauthenticated as well.
