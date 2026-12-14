import unittest
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from derecho.api import app


class LegalRecordingTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_spanish_capture_is_transcribed_without_translation_or_speech(self):
        with patch("derecho.api._live", None), patch("derecho.api.stop_recording", return_value="input.wav"), \
                patch("derecho.api.transcribe_audio", return_value="¿Cuáles son mis derechos?") as transcribe, \
                patch("derecho.api.process_audio") as translate, patch("derecho.api.speak_text") as speak:
            result = self.client.post("/api/legal/transcribe", json={"language_code": "es"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["transcript"], "¿Cuáles son mis derechos?")
        transcribe.assert_called_once_with("input.wav", "es")
        translate.assert_not_called()
        speak.assert_not_called()

    def test_preview_is_finalized_and_cancelled(self):
        preview = Mock(language_code="en")
        preview.finalize.return_value = "What are my rights?"
        with patch("derecho.api._live", preview), patch("derecho.api.stop_recording"), \
                patch("derecho.api.transcribe_audio") as transcribe:
            result = self.client.post("/api/legal/transcribe", json={"language_code": "en"})
        self.assertEqual(result.status_code, 200)
        preview.finalize.assert_called_once()
        preview.cancel.assert_called_once()
        transcribe.assert_not_called()

    def test_unsupported_language_never_stops_recording(self):
        with patch("derecho.api.stop_recording") as stop:
            result = self.client.post("/api/legal/transcribe", json={"language_code": "fr"})
        self.assertEqual(result.status_code, 422)
        stop.assert_not_called()

    def test_cancel_stops_capture_and_preview_without_transcribing(self):
        preview = Mock()
        with patch("derecho.api._live", preview), patch("derecho.api.stop_recording") as stop, \
                patch("derecho.api.transcribe_audio") as transcribe:
            result = self.client.post("/api/record/cancel", json={})
        self.assertEqual(result.status_code, 200)
        stop.assert_called_once()
        preview.cancel.assert_called_once()
        transcribe.assert_not_called()
