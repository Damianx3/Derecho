import unittest
from unittest.mock import Mock, patch

from derecho.legal_ai.evaluate import run_evaluation, citation_references_valid

CHUNK = {"chunk_id": "a", "source_id": "source", "page": 1, "text": "Supporting passage text."}
ANSWER = {
    "status": "answered", "answer": "A response.",
    "claims": [{"text": "A response.", "citation_ids": [1]}],
    "citations": [{"id": 1, "chunk_id": "a", "source_id": "source", "page": 1,
                   "quote": "Supporting passage text."}],
}


class LiveEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.case = {"id": "supported_en", "question": "Question", "language": "en",
                     "relevant_chunk_ids": ["a"]}

    def test_reference_check_does_not_claim_legal_accuracy(self):
        answer = Mock(return_value=ANSWER)
        report = run_evaluation([self.case], [CHUNK], answer)
        self.assertTrue(report["functional_checks_passed"])
        self.assertTrue(report["cases"][0]["labeled_evidence_cited"])
        self.assertTrue(report["human_review_required"])

    def test_answering_unsupported_control_fails_check(self):
        control = {**self.case, "relevant_chunk_ids": []}
        report = run_evaluation([control], [CHUNK], Mock(return_value=ANSWER))
        self.assertFalse(report["functional_checks_passed"])
        self.assertEqual(report["summary"]["unsupported_controls_answered"], 1)

    def test_outage_stops_run_and_records_incomplete_report(self):
        answer = Mock(side_effect=RuntimeError("private text"))
        report = run_evaluation([self.case, self.case], [CHUNK], answer)
        answer.assert_called_once()
        self.assertFalse(report["complete"])
        self.assertEqual(report["summary"]["completed_cases"], 0)
        self.assertNotIn("private text", str(report))

    def test_changed_quote_or_page_fails_reference_check(self):
        for citation in [{**ANSWER["citations"][0], "quote": "Invented text"},
                         {**ANSWER["citations"][0], "page": 2}]:
            with self.subTest(citation=citation):
                result = {**ANSWER, "citations": [citation]}
                self.assertFalse(citation_references_valid(result, [CHUNK]))


    def test_unverified_generation_does_not_pass_functional_checks(self):
        result = {"status": "unverified_answer", "answer": "Try again.", "claims": [], "citations": []}
        report = run_evaluation([self.case], [CHUNK], Mock(return_value=result))
        self.assertFalse(report["functional_checks_passed"])

    def test_missing_service_is_detected_before_sending_questions(self):
        import contextlib
        import io
        import urllib.error
        from derecho.legal_ai.evaluate import main

        with patch("sys.argv", ["evaluate", "--limit", "2"]):
            with patch("derecho.legal_ai.evaluate.urllib.request.urlopen",
                       side_effect=urllib.error.URLError("offline")):
                with patch("derecho.legal_ai.evaluate.request_answer") as answer:
                    with contextlib.redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit) as raised:
                            main()
        self.assertEqual(raised.exception.code, 2)
        answer.assert_not_called()

    def test_live_client_uses_existing_api_and_no_saved_conversation(self):
        import io
        import json
        from derecho.legal_ai.evaluate import request_answer

        with patch("derecho.legal_ai.evaluate.urllib.request.urlopen",
                   return_value=io.BytesIO(json.dumps(ANSWER).encode())) as send:
            result = request_answer("http://127.0.0.1:8000/api", "Question", "en")
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8000/api/legal/answer")
        self.assertEqual(json.loads(request.data)["history"], [])
        self.assertEqual(result["status"], "answered")

    def test_invalid_api_response_is_rejected(self):
        import io
        from derecho.legal_ai.evaluate import request_answer

        with patch("derecho.legal_ai.evaluate.urllib.request.urlopen",
                   return_value=io.BytesIO(b'{"status":"answered"}')):
            with self.assertRaises(ValueError):
                request_answer("http://127.0.0.1:8000/api", "Question", "en")


    def test_known_off_topic_control_can_be_declined(self):
        result = {"status": "out_of_scope", "answer": "Ask about immigration rights.", "claims": [], "citations": []}
        case = {**self.case, "relevant_chunk_ids": [], "expected_scope": "out_of_scope"}
        report = run_evaluation([case], [CHUNK], Mock(return_value=result))
        self.assertTrue(report["functional_checks_passed"])

    def test_rejecting_known_in_scope_question_fails_evaluation(self):
        result = {"status": "out_of_scope", "answer": "Ask about immigration rights.", "claims": [], "citations": []}
        case = {**self.case, "expected_scope": "in_scope"}
        report = run_evaluation([case], [CHUNK], Mock(return_value=result))
        self.assertFalse(report["functional_checks_passed"])
        self.assertEqual(report["summary"]["in_scope_questions_rejected"], 1)

    def test_unclear_scope_does_not_pass_live_checks(self):
        result = {"status": "scope_unverified", "answer": "Rephrase.", "claims": [], "citations": []}
        report = run_evaluation([self.case], [CHUNK], Mock(return_value=result))
        self.assertFalse(report["functional_checks_passed"])
