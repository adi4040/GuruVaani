import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from app.core.config import Settings, get_settings
from app.main import app
from app.services.rag import Summary, answer_question, retrieve_documents


class FakeSearchVectorStore:
    """In-memory mock of PGVectorStore for similarity search tests."""

    def __init__(self, docs: list[Document]) -> None:
        self.docs = docs
        self.calls: list[tuple[str, int, dict | None]] = []

    def similarity_search(self, query: str, k: int = 3, filter: dict | None = None):
        self.calls.append((query, k, filter))
        return self.docs


class RagTests(unittest.TestCase):
    """Tests for RAG retrieval filtering, structured citation mapping, and API validation."""

    def setUp(self) -> None:
        self.test_settings = Settings(
            database_url="sqlite://",
            google_api_key="test-key",
            rag_top_k=3,
        )
        app.dependency_overrides[get_settings] = lambda: self.test_settings
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

    def test_retrieve_documents_passes_optional_filters(self) -> None:
        sample_doc = Document(
            page_content="Swamiji speaks about dhyan.",
            metadata={"file": "a.mp3", "language": "hi", "start_sec": 12.5, "end_sec": 45.0},
        )
        fake_store = FakeSearchVectorStore([sample_doc])

        with patch("app.services.rag.get_vector_store", return_value=fake_store):
            docs_unfiltered = retrieve_documents("dhyan", k=4, settings=self.test_settings)
            docs_filtered = retrieve_documents(
                "dhyan",
                k=2,
                settings=self.test_settings,
                language="hi",
                file="a.mp3",
            )

        self.assertEqual(len(docs_unfiltered), 1)
        self.assertEqual(len(docs_filtered), 1)
        self.assertEqual(
            fake_store.calls,
            [
                ("dhyan", 4, None),
                ("dhyan", 2, {"language": "hi", "file": "a.mp3"}),
            ],
        )

    def test_answer_question_maps_doc_id_to_citation_metadata(self) -> None:
        docs = [
            Document(
                page_content="First chunk",
                metadata={"file": "first.mp3", "language": "hi", "start_sec": 2.0, "end_sec": 10.0},
            ),
            Document(
                page_content="Second chunk about gurukrupa medium.",
                metadata={"file": "second.mp3", "language": "mr", "start_sec": 55.2, "end_sec": 92.4},
            ),
        ]
        fake_store = FakeSearchVectorStore(docs)
        fake_llm = RunnableLambda(
            lambda _: Summary(doc_id=2, summary="Swamiji says .. gurukrupa medium is selfless service.")
        )

        with (
            patch("app.services.rag.get_vector_store", return_value=fake_store),
            patch("app.services.rag.get_structured_model", return_value=fake_llm),
        ):
            result = answer_question("What is gurukrupa medium?", settings=self.test_settings)

        self.assertEqual(result.doc_id, 2)
        self.assertEqual(result.summary, "Swamiji says .. gurukrupa medium is selfless service.")
        self.assertEqual(result.file, "second.mp3")
        self.assertEqual(result.language, "mr")
        self.assertEqual(result.start_sec, 55.2)
        self.assertEqual(result.end_sec, 92.4)

    def test_idk_response_has_no_timestamps_when_no_chunk_matches(self) -> None:
        # Case 1: retrieval returns empty list
        empty_store = FakeSearchVectorStore([])
        with (
            patch("app.services.rag.get_vector_store", return_value=empty_store),
            patch("app.services.rag.get_structured_model") as mock_llm,
        ):
            result_empty = answer_question("Unrelated question?", settings=self.test_settings)
        mock_llm.assert_not_called()
        self.assertEqual(result_empty.summary, "IDK")
        self.assertIsNone(result_empty.doc_id)
        self.assertIsNone(result_empty.start_sec)
        self.assertIsNone(result_empty.end_sec)

        # Case 2: retrieval finds chunks, but LLM decides context does not answer -> IDK
        docs = [
            Document(
                page_content="Unrelated transcript text.",
                metadata={"file": "first.mp3", "language": "hi", "start_sec": 2.0, "end_sec": 10.0},
            ),
        ]
        non_empty_store = FakeSearchVectorStore(docs)
        idk_llm = RunnableLambda(lambda _: Summary(doc_id=1, summary="IDK"))
        with (
            patch("app.services.rag.get_vector_store", return_value=non_empty_store),
            patch("app.services.rag.get_structured_model", return_value=idk_llm),
        ):
            result_idk = answer_question("What is quantum physics?", settings=self.test_settings)

        self.assertEqual(result_idk.summary, "IDK")
        self.assertIsNone(result_idk.doc_id)
        self.assertIsNone(result_idk.file)
        self.assertIsNone(result_idk.start_sec)
        self.assertIsNone(result_idk.end_sec)

    def test_rag_query_endpoint_validation_and_response(self) -> None:
        empty_resp = self.client.post("/api/v1/rag/query", json={"question": ""})
        self.assertEqual(empty_resp.status_code, 422)

        blank_resp = self.client.post("/api/v1/rag/query", json={"question": "   "})
        self.assertEqual(blank_resp.status_code, 422)

        low_k_resp = self.client.post("/api/v1/rag/query", json={"question": "Hello?", "k": 0})
        self.assertEqual(low_k_resp.status_code, 422)

        high_k_resp = self.client.post("/api/v1/rag/query", json={"question": "Hello?", "k": 11})
        self.assertEqual(high_k_resp.status_code, 422)

        mocked_summary = Summary(
            doc_id=1,
            summary="Swamiji says .. meditation connects the soul.",
            file="discourse.mp3",
            language="hi",
            start_sec=10.5,
            end_sec=42.0,
        )
        with patch("app.api.routes.rag.answer_question", return_value=mocked_summary) as mock_ans:
            ok_resp = self.client.post(
                "/api/v1/rag/query",
                json={"question": "What does Swamiji say about meditation?", "k": 5, "language": "hi"},
            )

        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(
            ok_resp.json(),
            {
                "answer": "Swamiji says .. meditation connects the soul.",
                "doc_id": 1,
                "file": "discourse.mp3",
                "language": "hi",
                "start_sec": 10.5,
                "end_sec": 42.0,
            },
        )
        mock_ans.assert_called_once_with(
            question="What does Swamiji say about meditation?",
            settings=self.test_settings,
            k=5,
            language="hi",
            file=None,
        )

    def test_rag_query_endpoint_sanitizes_provider_errors(self) -> None:
        with patch("app.api.routes.rag.answer_question", side_effect=Exception("secret api_key=123")):
            resp = self.client.post("/api/v1/rag/query", json={"question": "Test?"})
        self.assertEqual(resp.status_code, 502)
        self.assertNotIn("secret", resp.json()["detail"])

    def test_frontend_asset_and_index_helpers(self) -> None:
        from frontend.app import _fetch_audio_assets, _trigger_asset_indexing

        mock_get_resp = Mock(ok=True)
        mock_get_resp.json.return_value = [{"id": "asset-1", "status": "INGESTED"}]
        with patch("frontend.app.requests.get", return_value=mock_get_resp) as mock_get:
            assets, err = _fetch_audio_assets("http://127.0.0.1:8000")
        self.assertIsNone(err)
        self.assertEqual(assets, [{"id": "asset-1", "status": "INGESTED"}])
        mock_get.assert_called_once_with(
            "http://127.0.0.1:8000/api/v1/uploads",
            params={"limit": 200},
            timeout=5,
        )

        mock_post_resp = Mock(ok=True)
        mock_post_resp.json.return_value = {"id": "asset-1", "status": "INDEXED"}
        with patch("frontend.app.requests.post", return_value=mock_post_resp) as mock_post:
            updated, post_err = _trigger_asset_indexing("http://127.0.0.1:8000", "asset-1")
        self.assertIsNone(post_err)
        self.assertEqual(updated["status"], "INDEXED")
        mock_post.assert_called_once_with(
            "http://127.0.0.1:8000/api/v1/uploads/asset-1/index",
            timeout=600,
        )

    def test_can_index_document_requires_transcribed_and_not_indexed(self) -> None:
        from frontend.app import _can_index_document

        self.assertTrue(_can_index_document({"status": "TRANSCRIBED"}, {"id": "1", "status": "uploaded"}))
        self.assertTrue(_can_index_document({"status": "TRANSCRIBED"}, {"id": "1", "status": "INGESTED"}))
        self.assertTrue(_can_index_document({"status": "TRANSCRIBED"}, {"id": "1", "status": "FAILED"}))
        self.assertFalse(_can_index_document({"status": "TRANSCRIBED"}, {"id": "1", "status": "INDEXING"}))
        self.assertFalse(_can_index_document({"status": "TRANSCRIBED"}, {"id": "1", "status": "INDEXED"}))
        self.assertFalse(_can_index_document({"status": "PENDING"}, {"id": "1", "status": "uploaded"}))
        self.assertFalse(_can_index_document({"status": "TRANSCRIBED"}, None))


if __name__ == "__main__":
    unittest.main()
