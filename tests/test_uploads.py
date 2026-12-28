from io import BytesIO
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.models import AudioAsset, Base, IngestionJob, IngestionJobStatus
from app.db.session import get_db
from app.main import app
from app.schemas.upload import CompletedPart, UploadPartURL
from app.services.s3_storage import get_s3_client


class FakeS3Client:
    """In-memory mock of SupabaseS3Client for unit testing."""

    def __init__(self) -> None:
        self.completed_calls: list[tuple[str, str, str, list[CompletedPart]]] = []
        self.aborted_calls: list[tuple[str, str, str]] = []
        self.next_head_size: int | None = None

    def generate_presigned_put_url(self, bucket: str, key: str, content_type: str, expires_in: int) -> str:
        return f"https://fake-s3.local/{bucket}/{key}?method=put&expires={expires_in}"

    def create_multipart_upload(self, bucket: str, key: str, content_type: str) -> str:
        return "fake-upload-id-123"

    def generate_presigned_part_urls(
        self,
        bucket: str,
        key: str,
        upload_id: str,
        num_parts: int,
        expires_in: int,
    ) -> list[UploadPartURL]:
        return [
            UploadPartURL(
                part_number=i,
                presigned_url=f"https://fake-s3.local/{bucket}/{key}?partNumber={i}&uploadId={upload_id}",
            )
            for i in range(1, num_parts + 1)
        ]

    def complete_multipart_upload(
        self,
        bucket: str,
        key: str,
        upload_id: str,
        parts: list[CompletedPart],
    ) -> None:
        self.completed_calls.append((bucket, key, upload_id, parts))

    def abort_multipart_upload(self, bucket: str, key: str, upload_id: str) -> None:
        self.aborted_calls.append((bucket, key, upload_id))

    def head_object(self, bucket: str, key: str) -> dict:
        return {"ContentLength": self.next_head_size or 0}


class UploadFlowTests(unittest.TestCase):
    """Tests for direct vs multipart pre-signed upload routing and DB state."""

    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.fake_s3 = FakeS3Client()
        self.test_settings = Settings(
            database_url="",
            supabase_s3_bucket="guruvaani-test-bucket",
            multipart_threshold_bytes=25 * 1024 * 1024,
            multipart_part_size_bytes=10 * 1024 * 1024,
            max_upload_size_bytes=1024 * 1024 * 1024,
        )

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

    def test_exact_25mb_uses_direct_upload_and_completes(self) -> None:
        size = 25 * 1024 * 1024
        init_resp = self.client.post(
            "/api/v1/uploads/initiate",
            json={
                "filename": "lecture.mp3",
                "content_type": "audio/mpeg",
                "expected_size_bytes": size,
            },
        )
        self.assertEqual(init_resp.status_code, 201)
        data = init_resp.json()
        self.assertEqual(data["strategy"], "direct")
        self.assertIsNotNone(data["presigned_url"])
        self.assertIsNone(data["upload_id"])
        self.assertEqual(data["parts"], [])

        # Job is not created until upload completes
        pre_jobs = self.client.get("/api/v1/ingestion-jobs")
        self.assertEqual(pre_jobs.status_code, 200)
        self.assertEqual(pre_jobs.json(), [])

        self.fake_s3.next_head_size = size
        complete_resp = self.client.post(
            f"/api/v1/uploads/{data['asset_id']}/complete",
            json={"checksum": "abc123"},
        )
        self.assertEqual(complete_resp.status_code, 200)
        asset = complete_resp.json()
        self.assertEqual(asset["status"], "uploaded")
        self.assertEqual(asset["actual_size_bytes"], size)
        self.assertEqual(asset["checksum"], "abc123")

        jobs_after = self.client.get(f"/api/v1/ingestion-jobs?status={IngestionJobStatus.PENDING.value}")
        self.assertEqual(jobs_after.status_code, 200)
        self.assertEqual(len(jobs_after.json()), 1)
        job = jobs_after.json()[0]
        self.assertEqual(job["status"], "PENDING")
        self.assertEqual(job["file_name"], "lecture.mp3")
        self.assertEqual(job["bucket_name"], data["bucket_name"])
        self.assertEqual(job["storage_path"], data["object_key"])
        self.assertEqual(job["language"], "hi")
        self.assertIsNone(job["error_message"])

        job_by_id = self.client.get(f"/api/v1/ingestion-jobs/{job['id']}")
        self.assertEqual(job_by_id.status_code, 200)
        self.assertEqual(job_by_id.json()["id"], job["id"])

    def test_above_25mb_uses_multipart_upload_and_completes(self) -> None:
        size = 25 * 1024 * 1024 + 1
        init_resp = self.client.post(
            "/api/v1/uploads/initiate",
            json={
                "filename": "long_discourse.wav",
                "content_type": "audio/wav",
                "expected_size_bytes": size,
            },
        )
        self.assertEqual(init_resp.status_code, 201)
        data = init_resp.json()
        self.assertEqual(data["strategy"], "multipart")
        self.assertEqual(data["upload_id"], "fake-upload-id-123")
        self.assertEqual(data["part_size_bytes"], 10 * 1024 * 1024)
        self.assertEqual(len(data["parts"]), 3)

        parts = [{"part_number": p["part_number"], "etag": f'"etag-{p["part_number"]}"'} for p in data["parts"]]
        self.fake_s3.next_head_size = size
        complete_resp = self.client.post(
            f"/api/v1/uploads/{data['asset_id']}/complete",
            json={"upload_id": data["upload_id"], "parts": parts, "language": "en"},
        )
        self.assertEqual(complete_resp.status_code, 200)
        self.assertEqual(complete_resp.json()["status"], "uploaded")
        self.assertEqual(len(self.fake_s3.completed_calls), 1)

        jobs_after = self.client.get(f"/api/v1/ingestion-jobs?status={IngestionJobStatus.PENDING.value}")
        self.assertEqual(len(jobs_after.json()), 1)
        self.assertEqual(jobs_after.json()[0]["bucket_name"], data["bucket_name"])
        self.assertEqual(jobs_after.json()[0]["storage_path"], data["object_key"])
        self.assertEqual(jobs_after.json()[0]["language"], "en")

    def test_size_mismatch_marks_asset_failed(self) -> None:
        init_resp = self.client.post(
            "/api/v1/uploads/initiate",
            json={
                "filename": "sample.mp3",
                "content_type": "audio/mpeg",
                "expected_size_bytes": 1024,
            },
        )
        asset_id = init_resp.json()["asset_id"]
        self.fake_s3.next_head_size = 512

        complete_resp = self.client.post(f"/api/v1/uploads/{asset_id}/complete", json={})
        self.assertEqual(complete_resp.status_code, 400)

        get_resp = self.client.get(f"/api/v1/uploads/{asset_id}")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["status"], "failed")
        self.assertEqual(get_resp.json()["actual_size_bytes"], 512)

        list_resp = self.client.get("/api/v1/ingestion-jobs")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(list_resp.json(), [])

    def test_abort_marks_asset_aborted_and_calls_s3(self) -> None:
        size = 120 * 1024 * 1024
        init_resp = self.client.post(
            "/api/v1/uploads/initiate",
            json={
                "filename": "aborted.mp3",
                "content_type": "audio/mpeg",
                "expected_size_bytes": size,
            },
        )
        data = init_resp.json()
        abort_resp = self.client.post(
            f"/api/v1/uploads/{data['asset_id']}/abort",
            json={"upload_id": data["upload_id"], "reason": "test abort"},
        )
        self.assertEqual(abort_resp.status_code, 200)
        self.assertEqual(abort_resp.json()["status"], "aborted")
        self.assertEqual(len(self.fake_s3.aborted_calls), 1)

        list_resp = self.client.get("/api/v1/ingestion-jobs")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(list_resp.json(), [])

    def test_direct_abort_logs_reason_and_marks_aborted(self) -> None:
        init_resp = self.client.post(
            "/api/v1/uploads/initiate",
            json={
                "filename": "direct_abort.mp3",
                "content_type": "audio/mpeg",
                "expected_size_bytes": 2048,
            },
        )
        asset_id = init_resp.json()["asset_id"]
        with self.assertLogs("app.services.storage", level="WARNING") as logs:
            abort_resp = self.client.post(
                f"/api/v1/uploads/{asset_id}/abort",
                json={"upload_id": None, "reason": "S3 direct upload failed (403): SignatureDoesNotMatch"},
            )
        self.assertEqual(abort_resp.status_code, 200)
        self.assertEqual(abort_resp.json()["status"], "aborted")
        self.assertEqual(len(self.fake_s3.aborted_calls), 0)
        self.assertTrue(
            any("Aborting direct upload" in line and "SignatureDoesNotMatch" in line for line in logs.output)
        )

    def test_devanagari_filename_uses_uuid_object_key_and_preserves_original(self) -> None:
        devanagari_name = "अपनी_स्थिति_बनाओ.mp3"
        init_resp = self.client.post(
            "/api/v1/uploads/initiate",
            json={
                "filename": devanagari_name,
                "content_type": "audio/mpeg",
                "expected_size_bytes": 4096,
            },
        )
        self.assertEqual(init_resp.status_code, 201)
        data = init_resp.json()
        self.assertTrue(data["object_key"].isascii())
        self.assertTrue(data["object_key"].endswith(f"{data['asset_id']}.mp3"))
        self.assertNotIn(devanagari_name, data["object_key"])

        get_resp = self.client.get(f"/api/v1/uploads/{data['asset_id']}")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["original_filename"], devanagari_name)

    def test_rejects_unsupported_extension(self) -> None:
        resp = self.client.post(
            "/api/v1/uploads/initiate",
            json={
                "filename": "malware.exe",
                "content_type": "application/octet-stream",
                "expected_size_bytes": 1024,
            },
        )
        self.assertEqual(resp.status_code, 400)
        with self.SessionLocal() as db:
            self.assertEqual(db.query(AudioAsset).count(), 0)
            self.assertEqual(db.query(IngestionJob).count(), 0)

    def test_progress_file_reader_reports_length_and_progress(self) -> None:
        from frontend.app import ProgressFileReader

        updates: list[tuple[int, int]] = []
        buf = BytesIO(b"abcdefghij")
        reader = ProgressFileReader(buf, 10, lambda sent, total: updates.append((sent, total)))
        self.assertEqual(len(reader), 10)
        self.assertEqual(reader.read(4), b"abcd")
        self.assertEqual(reader.read(6), b"efghij")
        self.assertEqual(updates, [(4, 10), (10, 10)])

    def test_fetch_uploaded_documents_returns_jobs_and_handles_errors(self) -> None:
        from frontend.app import _fetch_uploaded_documents

        mock_resp = Mock(ok=True)
        mock_resp.json.return_value = [{"id": "1", "file_name": "a.wav", "status": "PENDING"}]
        with patch("frontend.app.requests.get", return_value=mock_resp) as mock_get:
            docs, err = _fetch_uploaded_documents("http://127.0.0.1:8000", status_filter="PENDING")
        self.assertIsNone(err)
        self.assertEqual(len(docs), 1)
        mock_get.assert_called_once_with(
            "http://127.0.0.1:8000/api/v1/ingestion-jobs",
            params={"limit": 50, "status": "PENDING"},
            timeout=5,
        )

        import requests as req

        with patch("frontend.app.requests.get", side_effect=req.RequestException("refused")):
            docs_err, err_msg = _fetch_uploaded_documents("http://127.0.0.1:8000", status_filter="All")
        self.assertEqual(docs_err, [])
        self.assertIn("Backend unreachable", err_msg)


if __name__ == "__main__":
    unittest.main()
