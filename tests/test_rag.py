import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from app.core.config import Settings, get_settings
from app.main import app
from app.services.rag import (
    LlmRagOutput,
    RagAnswer,
    SourceCitation,
    SourceSummary,
    answer_question,
    mapping_meta_with_llmresponse,
    retrieve_documents,
)


class FakeSearchVectorStore:
    """In-memory mock of PGVectorStore for similarity search tests."""

    def __init__(self, docs: list[Document]) -> None:
        self.docs = docs
        self.calls: list[tuple[str, int]] = []

    def similarity_search(self, query: str, k: int = 3):
        self.calls.append((query, k))
        return self.docs


class RagTests(unittest.TestCase):
    """Tests for multi-source RAG retrieval, citation mapping, API validation, and UI helpers."""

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

    def test_retrieve_documents_uses_configured_top_k(self) -> None:
        sample_doc = Document(
            page_content="Swamiji speaks about dhyan.",
            metadata={"file": "a.mp3", "language": "hi", "start_sec": 12.5, "end_sec": 45.0},
        )
        fake_store = FakeSearchVectorStore([sample_doc])

        with patch("app.services.rag.get_vector_store", return_value=fake_store):
            docs = retrieve_documents("dhyan", settings=self.test_settings)

        self.assertEqual(len(docs), 1)
        self.assertEqual(fake_store.calls, [("dhyan", 3)])

    def test_answer_question_maps_multiple_doc_ids_to_citation_metadata(self) -> None:
        docs = [
            Document(
                page_content="First chunk",
                metadata={"file": "first.mp3", "language": "hi", "start_sec": 2.0, "end_sec": 10.0},
            ),
            Document(
                page_content="Second chunk about gurukrupa medium.",
                metadata={"file": "second.mp3", "language": "mr", "start_sec": 55.2, "end_sec": 92.4},
            ),
            Document(
                page_content="Third chunk about meditation.",
                metadata={"file": "third.mp3", "language": "hi", "start_sec": 100.0, "end_sec": 145.5},
            ),
        ]
        fake_store = FakeSearchVectorStore(docs)
        fake_llm = RunnableLambda(
            lambda _: LlmRagOutput(
                sources=[
                    SourceSummary(doc_id=2, summary="Swamiji says .. gurukrupa medium is selfless service."),
                    SourceSummary(doc_id=3, summary="Swamiji says .. meditation deepens devotion."),
                ]
            )
        )

        with (
            patch("app.services.rag.get_vector_store", return_value=fake_store),
            patch("app.services.rag.get_structured_model", return_value=fake_llm),
        ):
            result = answer_question("What is gurukrupa medium?", settings=self.test_settings)

        self.assertIsNone(result.answer)
        self.assertEqual(len(result.sources), 2)
        self.assertEqual(
            result.sources[0],
            SourceCitation(
                doc_id=2,
                summary="Swamiji says .. gurukrupa medium is selfless service.",
                file="second.mp3",
                language="mr",
                start_sec=55.2,
                end_sec=92.4,
            ),
        )
        self.assertEqual(
            result.sources[1],
            SourceCitation(
                doc_id=3,
                summary="Swamiji says .. meditation deepens devotion.",
                file="third.mp3",
                language="hi",
                start_sec=100.0,
                end_sec=145.5,
            ),
        )

    def test_mapping_caps_at_three_deduplicates_and_filters_invalid_sources(self) -> None:
        metadata = [
            {"doc_id": 1, "file": "f1.mp3", "language": "hi", "start_sec": 0.0, "end_sec": 10.0},
            {"doc_id": 2, "file": "f2.mp3", "language": "hi", "start_sec": 10.0, "end_sec": 20.0},
            {"doc_id": 3, "file": "f3.mp3", "language": "hi", "start_sec": 20.0, "end_sec": 30.0},
            {"doc_id": 4, "file": "f4.mp3", "language": "hi", "start_sec": 30.0, "end_sec": 40.0},
        ]
        # Construct bypassing Pydantic max_length to verify runtime cap enforcement
        raw_output = LlmRagOutput.model_construct(
            sources=[
                SourceSummary(doc_id=99, summary="Swamiji says .. nonexistent."),
                SourceSummary(doc_id=1, summary="IDK"),
                SourceSummary(doc_id=1, summary="   "),
                SourceSummary(doc_id=1, summary="Swamiji says .. one."),
                SourceSummary(doc_id=1, summary="Swamiji says .. duplicate one."),
                SourceSummary(doc_id=2, summary="Swamiji says .. two."),
                SourceSummary(doc_id=3, summary="Swamiji says .. three."),
                SourceSummary(doc_id=4, summary="Swamiji says .. four."),
            ]
        )

        result = mapping_meta_with_llmresponse({"response": raw_output, "metadata": metadata})
        self.assertIsNone(result.answer)
        self.assertEqual([s.doc_id for s in result.sources], [1, 2, 3])
        self.assertEqual([s.file for s in result.sources], ["f1.mp3", "f2.mp3", "f3.mp3"])

    def test_idk_response_when_empty_retrieval_or_all_sources_invalid(self) -> None:
        # Case 1: retrieval returns empty list -> LLM is never called
        empty_store = FakeSearchVectorStore([])
        with (
            patch("app.services.rag.get_vector_store", return_value=empty_store),
            patch("app.services.rag.get_structured_model") as mock_llm,
        ):
            result_empty = answer_question("Unrelated question?", settings=self.test_settings)
        mock_llm.assert_not_called()
        self.assertEqual(result_empty.answer, "IDK")
        self.assertEqual(result_empty.sources, [])

        # Case 2: retrieval finds chunks, but LLM returns only invalid/empty/IDK entries
        docs = [
            Document(
                page_content="Unrelated transcript text.",
                metadata={"file": "first.mp3", "language": "hi", "start_sec": 2.0, "end_sec": 10.0},
            ),
        ]
        non_empty_store = FakeSearchVectorStore(docs)
        idk_llm = RunnableLambda(
            lambda _: LlmRagOutput(
                sources=[
                    SourceSummary(doc_id=1, summary="IDK"),
                    SourceSummary(doc_id=42, summary="Swamiji says .. hallucinated doc."),
                ]
            )
        )
        with (
            patch("app.services.rag.get_vector_store", return_value=non_empty_store),
            patch("app.services.rag.get_structured_model", return_value=idk_llm),
        ):
            result_idk = answer_question("What is quantum physics?", settings=self.test_settings)

        self.assertEqual(result_idk.answer, "IDK")
        self.assertEqual(result_idk.sources, [])

    def test_rag_query_endpoint_validation_and_response(self) -> None:
        empty_resp = self.client.post("/api/v1/rag/query", json={"question": ""})
        self.assertEqual(empty_resp.status_code, 422)

        blank_resp = self.client.post("/api/v1/rag/query", json={"question": "   "})
        self.assertEqual(blank_resp.status_code, 422)

        mocked_answer = RagAnswer(
            answer=None,
            sources=[
                SourceCitation(
                    doc_id=1,
                    summary="Swamiji says .. meditation connects the soul.",
                    file="discourse.mp3",
                    language="hi",
                    start_sec=10.5,
                    end_sec=42.0,
                ),
                SourceCitation(
                    doc_id=2,
                    summary="Swamiji says .. selfless service purifies the mind.",
                    file="discourse2.mp3",
                    language="mr",
                    start_sec=75.0,
                    end_sec=130.0,
                ),
            ],
        )
        with patch("app.api.routes.rag.answer_question", return_value=mocked_answer) as mock_ans:
            ok_resp = self.client.post(
                "/api/v1/rag/query",
                json={"question": "What does Swamiji say about meditation?"},
            )

        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(
            ok_resp.json(),
            {
                "answer": None,
                "sources": [
                    {
                        "doc_id": 1,
                        "summary": "Swamiji says .. meditation connects the soul.",
                        "file": "discourse.mp3",
                        "language": "hi",
                        "start_sec": 10.5,
                        "end_sec": 42.0,
                    },
                    {
                        "doc_id": 2,
                        "summary": "Swamiji says .. selfless service purifies the mind.",
                        "file": "discourse2.mp3",
                        "language": "mr",
                        "start_sec": 75.0,
                        "end_sec": 130.0,
                    },
                ],
            },
        )
        mock_ans.assert_called_once_with(
            question="What does Swamiji say about meditation?",
            settings=self.test_settings,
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

    def test_format_citation_timing(self) -> None:
        from frontend.app import _format_citation_timing

        self.assertEqual(_format_citation_timing(None, None), "-")
        self.assertEqual(_format_citation_timing(65.0, None), "01:05 - ?")
        self.assertEqual(_format_citation_timing(None, 125.0), "? - 02:05")
        self.assertEqual(
            _format_citation_timing(2.46, 71.88),
            "00:02 - 01:12 (duration: 69.4s)",
        )
        self.assertEqual(
            _format_citation_timing(3599.0, 3665.0),
            "59:59 - 1:01:05 (duration: 66.0s)",
        )


if __name__ == "__main__":
    unittest.main()
