import unittest
from unittest.mock import patch
from derecho.legal_ai.answer import check_scope, review_support


class ModelJsonTests(unittest.TestCase):
    def test_fenced_scope_json_keeps_strict_validation(self):
        with patch('derecho.legal_ai.answer.complete_chat', return_value='```json\n{"in_scope":true}\n```'):
            self.assertTrue(check_scope('What are my immigration rights in America?', []))

    def test_fenced_review_json_is_accepted(self):
        with patch('derecho.legal_ai.answer.complete_chat', return_value='```json\n{"in_scope":true,"supported":true}\n```'):
            self.assertTrue(review_support('Question', [], [], []))

    def test_fences_do_not_make_invalid_decisions_valid(self):
        for content in ['```json\n{"in_scope":"true"}\n```',
                        'Here is the result: {"in_scope":true}',
                        '```python\n{"in_scope":true}\n```']:
            with self.subTest(content=content), patch('derecho.legal_ai.answer.complete_chat', return_value=content):
                with self.assertRaises(ValueError):
                    check_scope('Question', [])


class ModelTimeoutTests(unittest.TestCase):
    def test_direct_and_wrapped_timeouts_have_specific_safe_code(self):
        import urllib.error
        from derecho.translation.gemma_client import GemmaError, complete_chat
        for error in [TimeoutError('private request content'),
                      urllib.error.URLError(TimeoutError('private request content'))]:
            with self.subTest(error=type(error).__name__), \
                    patch('derecho.translation.gemma_client.urllib.request.urlopen', side_effect=error):
                with self.assertRaises(GemmaError) as caught:
                    complete_chat([])
                self.assertEqual(caught.exception.code, 'timeout')
                self.assertNotIn('private request content', str(caught.exception))
