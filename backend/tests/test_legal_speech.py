from collections import OrderedDict
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from derecho.api import app


class LegalSpeechApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.cache = OrderedDict([("saved", ("Respuesta aprobada.", "es"))])
        patcher = patch("derecho.api._legal_answers", self.cache)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_speaks_cached_answer_in_its_own_language(self):
        with patch("derecho.api.speak_text") as speak:
            response = self.client.post("/api/legal/speak", json={"answer_id": "saved"})
        self.assertEqual(response.status_code, 200)
        speak.assert_called_once_with("Respuesta aprobada.", "Spanish", keep_for_replay=False)

    def test_arbitrary_text_and_unknown_ids_are_rejected(self):
        with patch("derecho.api.speak_text") as speak:
            with self.assertLogs("uvicorn.error", level="WARNING"):
                extra = self.client.post("/api/legal/speak",
                                         json={"answer_id": "saved", "text": "arbitrary text"})
                missing = self.client.post("/api/legal/speak", json={"answer_id": "unknown"})
        self.assertEqual(extra.status_code, 422)
        self.assertEqual(missing.status_code, 404)
        speak.assert_not_called()

    def test_speaker_failure_is_reported_without_answer_text(self):
        with patch("derecho.api.speak_text", side_effect=OSError("private text")):
            with self.assertLogs("uvicorn.error", level="WARNING") as logs:
                response = self.client.post("/api/legal/speak", json={"answer_id": "saved"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private text", response.text)
        self.assertNotIn("private text", " ".join(logs.output))
        self.assertIn("X-Request-ID", response.headers)

    def test_speech_cache_is_bounded(self):
        result = {"status": "answered", "answer": "Cached answer", "claims": [], "citations": []}
        with patch("derecho.api.get_legal_search", return_value=Mock()):
            with patch("derecho.legal_ai.answer.answer_question", return_value=result):
                ids = []
                for _ in range(21):
                    response = self.client.post("/api/legal/answer",
                                                json={"question": "Question", "language_code": "en"})
                    ids.append(response.json()["answer_id"])
        self.assertEqual(len(self.cache), 20)
        self.assertNotIn(ids[0], self.cache)
        self.assertIn(ids[-1], self.cache)
