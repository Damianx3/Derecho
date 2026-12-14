import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from derecho.api import app

class TranslationReviewTests(unittest.TestCase):
    def test_release_only_transcribes(self):
        with patch('derecho.api._live',None),patch('derecho.api.stop_recording',return_value='input.wav'),patch('derecho.api.transcribe_audio',return_value='Hello'),patch('derecho.translation.gemma_client.translate_text') as translate,patch('derecho.api.speak_text') as speak:
            r=TestClient(app).post('/api/translation/transcribe',json={'source_language_code':'en'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['transcript'],'Hello')
        translate.assert_not_called();speak.assert_not_called()

    def test_confirmation_translates_edited_text_then_speaks(self):
        with patch('derecho.translation.gemma_client.translate_text',return_value='Hola') as translate,patch('derecho.api.speak_text') as speak,patch('derecho.api.stop_recording') as stop:
            r=TestClient(app).post('/api/translation/confirm',json={'transcript':'  Hello edited  ','source_language_code':'en','source_language_name':'English','target_language_name':'Spanish'})
        self.assertEqual(r.status_code,200)
        translate.assert_called_once_with('Hello edited','English','Spanish')
        speak.assert_called_once_with('Hola','Spanish');stop.assert_not_called()

    def test_invalid_requests_never_translate(self):
        base={'transcript':'Hello','source_language_code':'en','source_language_name':'English','target_language_name':'Spanish'}
        for changes in [{'transcript':' '},{'source_language_code':'es'},{'target_language_name':'English'},{'target_language_name':'Unknown'}]:
            with self.subTest(changes=changes),patch('derecho.translation.gemma_client.translate_text') as translate:
                r=TestClient(app).post('/api/translation/confirm',json={**base,**changes})
                self.assertEqual(r.status_code,400)
                translate.assert_not_called()
