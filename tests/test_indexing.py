import json
import unittest
from unittest.mock import Mock, patch
import uuid

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.models import AudioAsset, Base, IngestionJob, IngestionJobStatus
from app.db.session import get_db
from app.main import app
from app.services.indexing import (
    build_documents,
    delete_asset_vectors,
    get_ingestion_job_for_asset,
    index_audio_asset,
    parse_transcript,
    resolve_transcript_location,
)
from app.services.s3_storage import SupabaseS3Client, get_s3_client


class FakeVectorStore:
    """In-memory mock of PGVectorStore recording delete and add_documents calls."""

    def __init__(self, fail_on_add: Exception | None = None) -> None:
        self.deleted_filters: list[dict] = []
        self.added_batches: list[list] = []
        self.fail_on_add = fail_on_add

    def delete(self, ids=None, filter=None):
        if filter is not None:
            self.deleted_filters.append(filter)
        return True

    def add_documents(self, documents):
        if self.fail_on_add is not None:
            raise self.fail_on_add
        self.added_batches.append(list(documents))
        return [doc.id for doc in documents]


class FakeTranscriptS3Client:
    """Fake S3 client returning configured transcript bytes or raising errors."""

    def __init__(self, objects: dict[tuple[str, str], bytes] | None = None) -> None:
        self.objects = objects or {}
        self.calls: list[tuple[str, str]] = []
        self.error: Exception | None = None

    def get_object_bytes(self, bucket: str, key: str) -> bytes:
        self.calls.append((bucket, key))
        if self.error is not None:
            raise self.error
        if (bucket, key) not in self.objects:
            raise HTTPException(status_code=404, detail="Transcript object not found in storage.")
        return self.objects[(bucket, key)]


class IndexingTests(unittest.TestCase):
    """Tests for transcript parsing, document building, vector indexing, and API endpoints."""

    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.test_settings = Settings(
            database_url="sqlite://",
            supabase_s3_bucket="guruvaani-audio",
            transcript_s3_bucket="transcripts",
            google_api_key="test-key",
            indexing_batch_size=2,
            indexing_batch_sleep_seconds=0.0,
        )
        self.fake_s3 = FakeTranscriptS3Client()

        def override_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_settings] = lambda: self.test_settings
        app.dependency_overrides[get_s3_client] = lambda: self.fake_s3
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def _seed_asset_and_job(
        self,
        *,
        asset_status: str = "INGESTED",
        transcript_path: str | None = "job-1/attempts/1/transcript.json",
        create_job: bool = True,
    ) -> tuple[uuid.UUID, uuid.UUID | None]:
        asset_id = uuid.uuid4()
        object_key = f"audio/2026/12/{asset_id}.mp3"
        job_id = None
        with self.SessionLocal() as db:
            asset = AudioAsset(
                id=asset_id,
                bucket_name="guruvaani-audio",
                object_key=object_key,
                original_filename="discourse.mp3",
                content_type="audio/mpeg",
                expected_size_bytes=1024,
                actual_size_bytes=1024,
                status=asset_status,
            )
            db.add(asset)
            if create_job:
                job_id = uuid.uuid4()
                job = IngestionJob(
                    id=job_id,
                    file_name="discourse.mp3",
                    bucket_name="guruvaani-audio",
                    storage_path=object_key,
                    language="hi",
                    status=IngestionJobStatus.TRANSCRIBED.value,
                    transcript_path=transcript_path,
                )
                db.add(job)
            db.commit()
        return asset_id, job_id

    def test_get_ingestion_job_for_asset_and_resolve_location(self) -> None:
        asset_id, job_id = self._seed_asset_and_job(transcript_path="abc/transcript.json")
        with self.SessionLocal() as db:
            asset = db.get(AudioAsset, asset_id)
            job = get_ingestion_job_for_asset(db, asset)
            self.assertIsNotNone(job)
            self.assertEqual(job.id, job_id)
            self.assertEqual(
                resolve_transcript_location(job, self.test_settings),
                ("transcripts", "abc/transcript.json"),
            )

            job.transcript_path = None
            job.checkpoint_path = "job-1/attempts/attempt-1/transcript.partial-00220.json"
            self.assertEqual(
                resolve_transcript_location(job, self.test_settings),
                ("transcripts", "job-1/attempts/attempt-1/transcript.json"),
            )

            job.checkpoint_path = None
            self.assertEqual(
                resolve_transcript_location(job, self.test_settings),
                ("guruvaani-audio", asset.object_key),
            )

    def test_parse_transcript_valid_and_invalid(self) -> None:
        payload = json.dumps(
            {
                "file": "x.mp3",
                "language": "hi",
                "chunks": [{"start": 1.0, "end": 5.0, "text": "hello"}],
            }
        ).encode("utf-8")
        chunks, data = parse_transcript(payload)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(data["language"], "hi")

        with self.assertRaises(ValueError):
            parse_transcript(b"not-json")
        with self.assertRaises(ValueError):
            parse_transcript(b'{"chunks": []}')
        with self.assertRaises(ValueError):
            parse_transcript(b'{"segments": []}')

    def test_build_documents_deterministic_ids_and_skips_empty_text(self) -> None:
        asset_id, _ = self._seed_asset_and_job()
        with self.SessionLocal() as db:
            asset = db.get(AudioAsset, asset_id)
            job = get_ingestion_job_for_asset(db, asset)
            chunks = [
                {"start": 0.0, "end": 10.0, "text": "  First chunk  "},
                {"start": 10.0, "end": 15.0, "text": "   "},
                {"start": 15.0, "end": 25.0, "text": "Third chunk"},
            ]
            docs_a = build_documents(asset, job, chunks, {"file": "ignored", "language": "hi"})
            docs_b = build_documents(asset, job, chunks, {"file": "ignored", "language": "hi"})

        self.assertEqual(len(docs_a), 2)
        self.assertEqual(docs_a[0].id, docs_b[0].id)
        self.assertEqual(docs_a[1].id, docs_b[1].id)
        self.assertNotEqual(docs_a[0].id, docs_a[1].id)
        self.assertEqual(docs_a[0].page_content, "First chunk")
        self.assertEqual(
            docs_a[0].metadata,
            {
                "file": "discourse.mp3",
                "language": "hi",
                "start_sec": 0.0,
                "end_sec": 10.0,
                "asset_id": str(asset_id),
                "chunk_index": 0,
            },
        )
        self.assertEqual(docs_a[1].metadata["chunk_index"], 2)

        with self.assertRaises(ValueError):
            build_documents(asset, job, [{"start": 0, "end": 1, "text": ""}], {})

    def test_index_audio_asset_batches_deletes_old_vectors_and_updates_status(self) -> None:
        asset_id, _ = self._seed_asset_and_job(asset_status="INGESTED")
        transcript_bytes = json.dumps(
            {
                "file": "discourse.mp3",
                "language": "hi",
                "chunks": [
                    {"start": 0.0, "end": 5.0, "text": "Chunk 1"},
                    {"start": 5.0, "end": 10.0, "text": "Chunk 2"},
                    {"start": 10.0, "end": 15.0, "text": "Chunk 3"},
                ],
            }
        ).encode("utf-8")
        self.fake_s3.objects[("transcripts", "job-1/attempts/1/transcript.json")] = transcript_bytes
        fake_store = FakeVectorStore()

        statuses_seen: list[str] = []
        original_delete = fake_store.delete

        def capture_status_on_delete(**kwargs):
            with self.SessionLocal() as check_db:
                statuses_seen.append(check_db.get(AudioAsset, asset_id).status)
            return original_delete(**kwargs)

        fake_store.delete = capture_status_on_delete

        with patch("app.services.indexing.get_vector_store", return_value=fake_store):
            with self.SessionLocal() as db:
                asset = db.get(AudioAsset, asset_id)
                updated = index_audio_asset(db, asset, self.test_settings, self.fake_s3)

        self.assertEqual(statuses_seen, ["INDEXING"])
        self.assertEqual(updated.status, "INDEXED")
        self.assertEqual(fake_store.deleted_filters, [{"asset_id": str(asset_id)}])
        self.assertEqual(len(fake_store.added_batches), 2)
        self.assertEqual(len(fake_store.added_batches[0]), 2)
        self.assertEqual(len(fake_store.added_batches[1]), 1)
        self.assertEqual(self.fake_s3.calls, [("transcripts", "job-1/attempts/1/transcript.json")])

    def test_index_audio_asset_returns_early_when_already_indexed(self) -> None:
        asset_id, _ = self._seed_asset_and_job(asset_status="INDEXED")
        fake_store = FakeVectorStore()
        with patch("app.services.indexing.get_vector_store", return_value=fake_store):
            with self.SessionLocal() as db:
                asset = db.get(AudioAsset, asset_id)
                result = index_audio_asset(db, asset, self.test_settings, self.fake_s3)

        self.assertEqual(result.status, "INDEXED")
        self.assertEqual(self.fake_s3.calls, [])
        self.assertEqual(fake_store.added_batches, [])

    def test_index_audio_asset_rejects_in_progress_indexing_with_409(self) -> None:
        asset_id, _ = self._seed_asset_and_job(asset_status="INDEXING")
        resp = self.client.post(f"/api/v1/uploads/{asset_id}/index")
        self.assertEqual(resp.status_code, 409)
        with self.SessionLocal() as db:
            self.assertEqual(db.get(AudioAsset, asset_id).status, "INDEXING")

    def test_index_audio_asset_derives_transcript_from_checkpoint_or_prefix(self) -> None:
        asset_id, job_id = self._seed_asset_and_job(asset_status="FAILED", transcript_path=None)
        with self.SessionLocal() as db:
            job = db.get(IngestionJob, job_id)
            job.checkpoint_path = f"{job_id}/attempts/att-1/transcript.partial-00220.json"
            db.commit()

        self.fake_s3.objects[("transcripts", f"{job_id}/attempts/att-1/transcript.json")] = json.dumps(
            {"chunks": [{"start": 0.0, "end": 5.0, "text": "Recovered from checkpoint"}]}
        ).encode("utf-8")
        fake_store = FakeVectorStore()
        with patch("app.services.indexing.get_vector_store", return_value=fake_store):
            with self.SessionLocal() as db:
                updated = index_audio_asset(db, db.get(AudioAsset, asset_id), self.test_settings, self.fake_s3)

        self.assertEqual(updated.status, "INDEXED")
        self.assertEqual(len(fake_store.added_batches), 1)
        self.assertEqual(self.fake_s3.calls, [("transcripts", f"{job_id}/attempts/att-1/transcript.json")])

        # Also verify prefix discovery fallback when both transcript_path and checkpoint_path are None
        asset_id_2, job_id_2 = self._seed_asset_and_job(asset_status="INGESTED", transcript_path=None)
        discovered_key = f"{job_id_2}/attempts/att-2/transcript.json"
        self.fake_s3.objects[("transcripts", discovered_key)] = json.dumps(
            {"chunks": [{"start": 1.0, "end": 4.0, "text": "Discovered by prefix"}]}
        ).encode("utf-8")
        self.fake_s3.calls.clear()
        self.fake_s3.find_latest_object_key = Mock(return_value=discovered_key)
        fake_store_2 = FakeVectorStore()
        with patch("app.services.indexing.get_vector_store", return_value=fake_store_2):
            with self.SessionLocal() as db:
                updated_2 = index_audio_asset(db, db.get(AudioAsset, asset_id_2), self.test_settings, self.fake_s3)

        self.assertEqual(updated_2.status, "INDEXED")
        self.fake_s3.find_latest_object_key.assert_called_once_with("transcripts", f"{job_id_2}/")

    def test_index_audio_asset_marks_failed_on_missing_job_download_or_embed_error(self) -> None:
        # 1. Missing ingestion job
        asset_no_job, _ = self._seed_asset_and_job(asset_status="INGESTED", create_job=False)
        with self.SessionLocal() as db:
            with self.assertRaises(ValueError):
                index_audio_asset(db, db.get(AudioAsset, asset_no_job), self.test_settings, self.fake_s3)
            self.assertEqual(db.get(AudioAsset, asset_no_job).status, "FAILED")

        # 2. Download error
        asset_dl_err, _ = self._seed_asset_and_job(asset_status="INGESTED")
        self.fake_s3.error = HTTPException(status_code=404, detail="Not found")
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException):
                index_audio_asset(db, db.get(AudioAsset, asset_dl_err), self.test_settings, self.fake_s3)
            self.assertEqual(db.get(AudioAsset, asset_dl_err).status, "FAILED")

        # 3. Embedding/vector store error
        self.fake_s3.error = None
        asset_emb_err, _ = self._seed_asset_and_job(asset_status="INGESTED")
        self.fake_s3.objects[("transcripts", "job-1/attempts/1/transcript.json")] = json.dumps(
            {"chunks": [{"start": 0, "end": 1, "text": "hello"}]}
        ).encode("utf-8")
        failing_store = FakeVectorStore(fail_on_add=RuntimeError("quota exceeded"))
        with patch("app.services.indexing.get_vector_store", return_value=failing_store):
            with self.SessionLocal() as db:
                with self.assertRaises(RuntimeError):
                    index_audio_asset(db, db.get(AudioAsset, asset_emb_err), self.test_settings, self.fake_s3)
                self.assertEqual(db.get(AudioAsset, asset_emb_err).status, "FAILED")

    def test_delete_asset_vectors_uses_asset_id_filter(self) -> None:
        asset_id = uuid.uuid4()
        fake_store = FakeVectorStore()
        with patch("app.services.indexing.get_vector_store", return_value=fake_store):
            delete_asset_vectors(asset_id, self.test_settings)
        self.assertEqual(fake_store.deleted_filters, [{"asset_id": str(asset_id)}])

    def test_upload_list_and_index_endpoints(self) -> None:
        asset_id, _ = self._seed_asset_and_job(asset_status="INGESTED")
        self._seed_asset_and_job(asset_status="uploaded")

        list_all = self.client.get("/api/v1/uploads")
        self.assertEqual(list_all.status_code, 200)
        self.assertEqual(len(list_all.json()), 2)

        list_ingested = self.client.get("/api/v1/uploads?status=ingested")
        self.assertEqual(list_ingested.status_code, 200)
        self.assertEqual(len(list_ingested.json()), 1)
        self.assertEqual(list_ingested.json()[0]["id"], str(asset_id))

        self.fake_s3.objects[("transcripts", "job-1/attempts/1/transcript.json")] = json.dumps(
            {"chunks": [{"start": 0.0, "end": 5.0, "text": "Swamiji discourse"}]}
        ).encode("utf-8")
        fake_store = FakeVectorStore()
        with patch("app.services.indexing.get_vector_store", return_value=fake_store):
            resp = self.client.post(f"/api/v1/uploads/{asset_id}/index")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "INDEXED")

        missing_resp = self.client.post(f"/api/v1/uploads/{uuid.uuid4()}/index")
        self.assertEqual(missing_resp.status_code, 404)

    def test_s3_client_get_object_bytes_handles_success_and_errors(self) -> None:
        s3 = SupabaseS3Client(self.test_settings)
        mock_boto = Mock()
        mock_body = Mock()
        mock_body.read.return_value = b'{"chunks": []}'
        mock_boto.get_object.return_value = {"Body": mock_body}
        s3._client = mock_boto

        self.assertEqual(s3.get_object_bytes("transcripts", "a.json"), b'{"chunks": []}')

        mock_boto.get_object.side_effect = ClientError(
            {"Error": {"Code": "NoSuchKey", "Message": "Missing"}},
            "GetObject",
        )
        with self.assertRaises(HTTPException) as ctx_404:
            s3.get_object_bytes("transcripts", "missing.json")
        self.assertEqual(ctx_404.exception.status_code, 404)

        mock_boto.get_object.side_effect = BotoCoreError()
        with self.assertRaises(HTTPException) as ctx_502:
            s3.get_object_bytes("transcripts", "err.json")
        self.assertEqual(ctx_502.exception.status_code, 502)


if __name__ == "__main__":
    unittest.main()
