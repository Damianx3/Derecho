import json
import threading
import unittest
from unittest.mock import Mock, patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from derecho.api import app
from derecho.legal_ai.answer import answer_question


class LegalCancellationTests(unittest.TestCase):
    def test_cancel_endpoint_does_not_wait_for_operation_lock(self):
        event = threading.Event()
        with patch('derecho.api._legal_jobs', {'a' * 32: event}), \
                patch('derecho.api._operation_lock', threading.Lock()) as lock:
            lock.acquire()
            response = TestClient(app).post('/api/legal/cancel', json={'job_id': 'a' * 32})
            lock.release()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(event.is_set())

    def test_cancellation_after_scope_prevents_retrieval(self):
        search = Mock()
        calls = []
        def checkpoint(stage):
            calls.append(stage)
            if len(calls) == 2:
                raise HTTPException(409, 'Legal request cancelled')
        with patch('derecho.legal_ai.answer.complete_chat', return_value=json.dumps({'in_scope': True})):
            with self.assertRaises(HTTPException):
                answer_question(search, 'What are my immigration rights?', 'en', [], checkpoint)
        search.search.assert_not_called()

    def test_out_of_scope_does_not_load_embedding_model(self):
        factory = lambda: self.fail('Embedding model should not load')
        with patch('derecho.legal_ai.answer.complete_chat', return_value=json.dumps({'in_scope': False})):
            result = answer_question(factory, 'Write a recipe', 'en', [])
        self.assertEqual(result['status'], 'out_of_scope')

    def test_cancelled_answer_is_never_cached(self):
        client = TestClient(app)
        def answer(*args, checkpoint):
            client.post('/api/legal/cancel', json={'job_id': 'b' * 32})
            checkpoint('generation')
        with patch('derecho.api._legal_answers', {}) as cache, \
                patch('derecho.legal_ai.answer.answer_question', side_effect=answer):
            response = client.post('/api/legal/answer', json={
                'job_id': 'b' * 32, 'question': 'What are my rights?', 'language_code': 'en'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(cache, {})

    def test_cancel_arriving_before_answer_skips_model_work(self):
        client = TestClient(app)
        with patch('derecho.api._legal_cancelled', {}) as pending, \
                patch('derecho.legal_ai.answer.complete_chat') as model:
            client.post('/api/legal/cancel', json={'job_id': 'c' * 32})
            response = client.post('/api/legal/answer', json={
                'job_id': 'c' * 32, 'question': 'What are my rights?', 'language_code': 'en'})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(pending)
        model.assert_not_called()

    def test_active_model_call_is_cancelled_before_search_and_lock_is_released(self):
        client = TestClient(app)
        entered, release = threading.Event(), threading.Event()
        responses = []
        def model(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError('Test did not release model call')
            return '{"in_scope":true}'
        with patch('derecho.legal_ai.answer.complete_chat', side_effect=model), \
                patch('derecho.api.get_legal_search') as load:
            worker = threading.Thread(target=lambda: responses.append(client.post('/api/legal/answer', json={
                'job_id': 'd' * 32, 'question': 'What are my rights?', 'language_code': 'en'})))
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                response = client.post('/api/legal/cancel', json={'job_id': 'd' * 32})
                self.assertEqual(response.status_code, 200)
            finally:
                release.set()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(responses[0].status_code, 409)
            load.assert_not_called()
        with patch('derecho.legal_ai.answer.check_scope', return_value=False):
            retry = client.post('/api/legal/answer', json={
                'question': 'Write a recipe', 'language_code': 'en'})
        self.assertEqual(retry.status_code, 200)
