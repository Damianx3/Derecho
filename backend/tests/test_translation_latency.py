import threading
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import derecho.api as api

BODY = {'transcript':'Hello', 'source_language_code':'en',
        'source_language_name':'English', 'target_language_name':'Spanish', 'defer_audio':True}

class TranslationLatencyTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)

    def translated(self):
        with patch('derecho.translation.gemma_client.translate_text', return_value='Hola'), patch('derecho.api.speak_text') as speak:
            response = self.client.post('/api/translation/confirm', json=BODY)
        self.assertEqual(response.status_code,200)
        speak.assert_not_called()
        self.assertEqual(response.json()['translation'],'Hola')
        return response.json()['speech_id']

    def test_text_returns_before_any_speech_work_and_speech_uses_saved_translation(self):
        speech_id = self.translated()
        with patch('derecho.translation.gemma_client.translate_text') as translate, patch('derecho.api.speak_text') as speak:
            response=self.client.post('/api/translation/speak',json={'speech_id':speech_id})
        self.assertEqual(response.status_code,200)
        speak.assert_called_once_with('Hola','Spanish')
        translate.assert_not_called()

    def test_expired_translation_cannot_play(self):
        speech_id=self.translated()
        text,language,_=api._translation_speech[speech_id]
        api._translation_speech[speech_id]=(text,language,time.monotonic()-601)
        with patch('derecho.api.speak_text') as speak:
            response=self.client.post('/api/translation/speak',json={'speech_id':speech_id})
        self.assertEqual(response.status_code,404)
        speak.assert_not_called()

    def test_precancelled_speech_does_not_start_audio(self):
        speech_id=self.translated()
        self.client.post('/api/translation/cancel',json={'job_id':'9'*32})
        with patch('derecho.api.speak_text') as speak:
            response=self.client.post('/api/translation/speak',json={'speech_id':speech_id,'job_id':'9'*32})
        self.assertEqual(response.status_code,409)
        speak.assert_not_called()

    def test_warmup_prepares_gemma_once_and_checks_voices_again(self):
        with patch.object(api,'_gemma_warmed',False), patch('derecho.translation.gemma_client.complete_chat',return_value='OK') as model, patch('derecho.tts.piper_client.warm_voices',return_value={'English':'warm'}) as voices:
            for _ in range(2):
                response=self.client.post('/api/warmup')
                self.assertEqual(response.status_code,200)
            model.assert_called_once()
            self.assertEqual(voices.call_count,2)

    def test_failed_gemma_warmup_is_retried(self):
        with patch.object(api,'_gemma_warmed',False), patch('derecho.translation.gemma_client.complete_chat',side_effect=[RuntimeError('not ready'),'OK']) as model, patch('derecho.tts.piper_client.warm_voices',return_value={}):
            self.assertEqual(self.client.post('/api/warmup').status_code,409)
            self.assertEqual(self.client.post('/api/warmup').status_code,200)
            self.assertEqual(model.call_count,2)

    def test_replay_can_be_cancelled_before_playback(self):
        self.client.post('/api/translation/cancel',json={'job_id':'8'*32})
        with patch('derecho.api.replay_audio') as replay:
            response=self.client.post('/api/audio/replay',json={'job_id':'8'*32})
        self.assertEqual(response.status_code,409)
        replay.assert_not_called()

    def test_voice_warmup_is_silent_and_preserves_replay(self):
        from derecho.tts import piper_client as audio
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as directory, patch.object(audio,'VOICE_DIR',Path(directory)), patch.object(audio,'LANGUAGES',{'English':{'enabled':True,'voice':'en.onnx'}}), patch.object(audio,'_warmed_voices',set()), patch.object(audio,'_worker',object()), patch.object(audio,'_worker_unavailable',False), patch.object(audio,'_has_audio',True), patch.object(audio,'_play_latest') as play:
            (Path(directory)/'en.onnx').touch();(Path(directory)/'en.onnx.json').touch()
            outputs=[]
            def synth(text,voice,output):
                Path(output).write_bytes(b'warmup sample');outputs.append(Path(output))
            with patch.object(audio,'generate_speech',side_effect=synth) as generate:
                self.assertEqual(audio.warm_voices(),{'English':'warm'})
                audio.warm_voices()
                generate.assert_called_once()
            self.assertTrue(audio._has_audio)
            play.assert_not_called()
            self.assertTrue(all(not output.exists() for output in outputs))
