from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from derecho.api import app
from derecho.legal_ai.search import LegalSearch


class LegalSearchTests(unittest.TestCase):
    def setUp(self):
        self.search = LegalSearch.__new__(LegalSearch)
        self.chunk = {"chunk_id": "evidence", "source_id": "source", "page": 2, "text": "Evidence text"}
        self.search.chunks = [self.chunk]
        self.search.sources = {"source": {
            "title": "Source title", "source_url": "https://example.org/source", "publication_date": None,
        }}
        self.search.bm25 = Mock()
        self.search.semantic = Mock()
        self.results = [{"chunk": self.chunk, "score": 0.02}]
        patcher = patch("derecho.legal_ai.search.search_hybrid", return_value=self.results)
        self.hybrid = patcher.start()
        self.addCleanup(patcher.stop)

    def test_spanish_uses_generated_english_query_and_keeps_original(self):
        question = "¿Puedo negarme a firmar el formulario I-213?"
        with patch("derecho.legal_ai.search.translate_text",
                   return_value="Can I refuse to sign Form I-213?") as translate:
            response = self.search.search(question, "es")
        translate.assert_called_once_with(question, "Spanish", "English")
        self.assertEqual(self.hybrid.call_args.args[3], question)
        self.assertEqual(self.hybrid.call_args.kwargs["translated_query"],
                         "Can I refuse to sign Form I-213?")
        self.assertEqual(response["language_code"], "es")
        self.assertIsNone(response["warning"])
        self.assertEqual(response["status"], "evidence_only")
        self.assertEqual(response["passages"][0]["page"], 2)
        self.assertEqual(response["passages"][0]["source_url"], "https://example.org/source")

    def test_english_does_not_call_translator(self):
        with patch("derecho.legal_ai.search.translate_text") as translate:
            self.search.search("A question?", "en")
        translate.assert_not_called()

    def test_translation_failure_falls_back_without_logging_question(self):
        with patch("derecho.legal_ai.search.translate_text",
                   side_effect=RuntimeError("private question in server response")):
            with self.assertLogs("uvicorn.error", level="WARNING") as logs:
                response = self.search.search("private question", "es")
        self.assertEqual(response["warning"], "query_translation_failed")
        self.assertIsNone(self.hybrid.call_args.kwargs["translated_query"])
        self.assertNotIn("private question", " ".join(logs.output))
        self.assertEqual(self.hybrid.call_args.args[3], "private question")

    def test_empty_translation_is_recoverable(self):
        for output in ["", "   ", None]:
            with self.subTest(output=output):
                with patch("derecho.legal_ai.search.translate_text", return_value=output):
                    with self.assertLogs("uvicorn.error", level="WARNING"):
                        self.assertEqual(self.search.search("¿Una pregunta?", "es")["warning"],
                                         "query_translation_failed")

    def test_invalid_language_and_blank_question_fail_before_models(self):
        with patch("derecho.legal_ai.search.translate_text") as translate:
            for question, language in [("question", "fr"), (" ", "es")]:
                with self.assertRaises(ValueError):
                    self.search.search(question, language)
        translate.assert_not_called()
        self.hybrid.assert_not_called()


    def test_malformed_server_json_falls_back_to_original_question(self):
        import io

        with patch("derecho.translation.gemma_client.urllib.request.urlopen",
                   return_value=io.BytesIO(b"invalid json")):
            with self.assertLogs("uvicorn.error", level="WARNING"):
                response = self.search.search("¿Una pregunta?", "es")
        self.assertEqual(response["warning"], "query_translation_failed")
        self.assertIsNone(self.hybrid.call_args.kwargs["translated_query"])


class LegalSearchApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_api_validates_language_question_and_result_limit(self):
        for body in [
            {"question": "Question", "language_code": "fr"},
            {"question": "", "language_code": "en"},
            {"question": "Question", "language_code": "es", "top_k": 11},
        ]:
            with self.subTest(body=body):
                response = self.client.post("/api/legal/search", json=body)
                self.assertEqual(response.status_code, 422)

    def test_api_reuses_service_and_returns_warning(self):
        service = Mock()
        service.search.return_value = {"status": "evidence_only", "warning": "query_translation_failed"}
        with patch("derecho.api._legal_search", service):
            response = self.client.post("/api/legal/search", json={"question": "¿Una pregunta?", "language_code": "es"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["warning"], "query_translation_failed")
        service.search.assert_called_once_with("¿Una pregunta?", "es", 5)

    def test_failed_initialization_can_be_retried(self):
        with patch("derecho.api._legal_search", None):
            with patch("derecho.legal_ai.search.LegalSearch", side_effect=OSError("missing index")):
                with self.assertLogs("uvicorn.error", level="WARNING"):
                    failed = self.client.post("/api/legal/search", json={"question": "Question", "language_code": "en"})
            service = Mock()
            service.search.return_value = {"status": "evidence_only", "passages": []}
            with patch("derecho.legal_ai.search.LegalSearch", return_value=service) as constructor:
                succeeded = self.client.post("/api/legal/search", json={"question": "Question", "language_code": "en"})
                repeated = self.client.post("/api/legal/search", json={"question": "Another question", "language_code": "en"})
            constructor.assert_called_once()
            self.assertEqual(Path(constructor.call_args.args[0]).name, "multilingual-e5-small")
        self.assertEqual(failed.status_code, 503)
        self.assertEqual(succeeded.status_code, 200)
        self.assertEqual(repeated.status_code, 200)


    def test_busy_pipeline_rejects_legal_request_before_model_work(self):
        from derecho.api import _operation_lock

        service = Mock()
        _operation_lock.acquire()
        try:
            with patch("derecho.api._legal_search", service):
                with self.assertLogs("uvicorn.error", level="WARNING"):
                    response = self.client.post("/api/legal/search",
                                                json={"question": "Question", "language_code": "en"})
        finally:
            _operation_lock.release()
        self.assertEqual(response.status_code, 409)
        service.search.assert_not_called()
