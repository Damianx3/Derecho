import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from derecho.api import app


class RequestDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_validation_failure_has_matching_log_and_browser_header(self):
        with self.assertLogs("uvicorn.error", level="WARNING") as logs:
            response = self.client.post(
                "/api/audio/volume", json={"volume": 101},
                headers={"Origin": "http://127.0.0.1:5173"},
            )
        self.assertEqual(response.status_code, 422)
        request_id = response.headers["X-Request-ID"]
        self.assertIn(f"id={request_id}", logs.output[0])
        self.assertIn("X-Request-ID", response.headers["access-control-expose-headers"])

    def test_unexpected_failure_has_id_without_returning_private_error(self):
        with patch("derecho.api.audio_state", side_effect=Exception("private transcript")):
            with self.assertLogs("uvicorn.error", level="WARNING") as logs:
                response = self.client.get("/api/audio")
        self.assertEqual(response.status_code, 500)
        self.assertIn("X-Request-ID", response.headers)
        self.assertNotIn("private transcript", response.text)
        self.assertNotIn("private transcript", " ".join(logs.output))
