import asyncio
from functools import lru_cache
import json
import logging
from pathlib import PurePosixPath
import sys
import time
import uuid

from fastapi import HTTPException, status
from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_postgres import PGEngine, PGVectorStore
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, settings as default_settings
from app.db.models import AudioAsset, IngestionJob
from app.db.session import normalize_database_url
from app.services.s3_storage import SupabaseS3Client

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_embeddings(settings: Settings) -> GoogleGenerativeAIEmbeddings:
    """Return a cached Gemini embeddings client configured from application settings."""
    if not settings.google_api_key:
        raise RuntimeError("GOOGLE_API_KEY is not configured.")
    return GoogleGenerativeAIEmbeddings(
        model=settings.embedding_model,
        output_dimensionality=settings.embedding_dimensions,
        google_api_key=settings.google_api_key,
    )


@lru_cache(maxsize=1)
def get_pg_engine(settings: Settings) -> PGEngine:
    """Return a cached PGEngine connected to PostgreSQL."""
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    return PGEngine.from_connection_string(
        url=normalize_database_url(settings.database_url),
        pool_pre_ping=True,
    )


@lru_cache(maxsize=1)
def get_vector_store(settings: Settings) -> PGVectorStore:
    """Return a cached PGVectorStore bound to the configured vector table."""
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
    """Find the ingestion_jobs row matching an audio_assets bucket and object key."""
    stmt = select(IngestionJob).where(
        IngestionJob.bucket_name == asset.bucket_name,
        IngestionJob.storage_path == asset.object_key,
    )
    return db.scalar(stmt)


def resolve_transcript_location(
    job: IngestionJob,
    settings: Settings | None = None,
) -> tuple[str, str]:
    """Resolve the (bucket, key) for the transcript JSON produced by ingestion."""
    active_settings = settings or default_settings
    transcript_bucket = active_settings.transcript_s3_bucket or "transcripts"
    if job.transcript_path:
        return transcript_bucket, job.transcript_path
    if job.checkpoint_path:
        parent = str(PurePosixPath(job.checkpoint_path).parent)
        derived_key = "transcript.json" if parent in ("", ".") else f"{parent}/transcript.json"
        return transcript_bucket, derived_key
    return job.bucket_name, job.storage_path


def parse_transcript(payload: bytes) -> tuple[list[dict], dict]:
    """Parse transcript JSON bytes and validate non-empty chunks."""
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Transcript is not valid UTF-8 JSON.") from exc

    if not isinstance(data, dict):
        raise ValueError("Transcript JSON must be an object.")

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
    """Convert transcript chunks into deterministic LangChain Documents with metadata."""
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
    """Download an ingested transcript, embed its chunks in batches, and store vectors."""
    asset_id = asset.id
    if asset.status.upper() == "INDEXED":
        return asset
    if asset.status.upper() == "INDEXING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Indexing is already in progress for this asset.",
        )

    locked_asset = db.scalar(
        select(AudioAsset)
        .where(AudioAsset.id == asset_id)
        .with_for_update(skip_locked=True)
    )
    if locked_asset is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Asset is currently locked for indexing.",
        )
    if locked_asset.status.upper() == "INDEXED":
        return locked_asset
    if locked_asset.status.upper() == "INDEXING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Indexing is already in progress for this asset.",
        )

    locked_asset.status = "INDEXING"
    db.commit()

    try:
        job = get_ingestion_job_for_asset(db, locked_asset)
        if job is None:
            raise ValueError(
                f"No ingestion job found for asset_id={asset_id} "
                f"bucket={locked_asset.bucket_name} key={locked_asset.object_key}."
            )

        bucket, key = resolve_transcript_location(job, settings)
        if not key.lower().endswith((".json", ".txt")):
            transcript_bucket = settings.transcript_s3_bucket or "transcripts"
            discovered_key = (
                s3_client.find_latest_object_key(transcript_bucket, f"{job.id}/")
                if hasattr(s3_client, "find_latest_object_key")
                else None
            )
            if not discovered_key:
                raise ValueError(
                    f"No transcript JSON location found for job_id={job.id} asset_id={asset_id}."
                )
            bucket, key = transcript_bucket, discovered_key

        payload = s3_client.get_object_bytes(bucket=bucket, key=key)
        chunks, transcript_data = parse_transcript(payload)
        documents = build_documents(locked_asset, job, chunks, transcript_data)

        store = get_vector_store(settings)
        store.delete(filter={"asset_id": str(asset_id)})

        batch_size = max(1, settings.indexing_batch_size)
        for start_index in range(0, len(documents), batch_size):
            batch = documents[start_index:start_index + batch_size]
            store.add_documents(batch)
            if start_index + batch_size < len(documents) and settings.indexing_batch_sleep_seconds > 0:
                time.sleep(settings.indexing_batch_sleep_seconds)

        locked_asset.status = "INDEXED"
        db.commit()
        db.refresh(locked_asset)
        logger.info("Indexed asset_id=%s chunks=%s", asset_id, len(documents))
        return locked_asset
    except Exception:
        logger.exception("Indexing failed for asset_id=%s", asset_id)
        db.rollback()
        failed_asset = db.get(AudioAsset, asset_id)
        if failed_asset is not None:
            failed_asset.status = "FAILED"
            db.commit()
        raise


def delete_asset_vectors(asset_id: uuid.UUID, settings: Settings) -> None:
    """Delete all vector rows associated with an audio asset."""
    get_vector_store(settings).delete(filter={"asset_id": str(asset_id)})
