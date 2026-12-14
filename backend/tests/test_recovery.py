import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import derecho.api as api
from derecho.request_control import RequestCancelled, RequestExpired, ServiceBusy, request_context, service_call, run_process, _gates

BODY={'transcript':'Where is the hospital?','source_language_code':'en','source_language_name':'English','target_language_name':'Spanish'}

class RecoveryTests(unittest.TestCase):
    def test_speaker_failure_still_returns_successful_translation(self):
        with patch('derecho.translation.gemma_client.translate_text',return_value='¿Dónde está el hospital?'),patch('derecho.api.speak_text',side_effect=OSError('disconnected')):
            result=TestClient(api.app).post('/api/translation/confirm',json=BODY)
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()['translation'],'¿Dónde está el hospital?')
        self.assertTrue(result.json()['audio_warning'])

    def test_cancel_returns_without_waiting_for_remote_inference_and_blocks_overlap(self):
        entered,release=threading.Event(),threading.Event()
        responses=[]
        def model(*args):
            entered.set();release.wait(5);return 'Hola'
        client=TestClient(api.app)
        with patch('derecho.translation.gemma_client._complete_chat',side_effect=model),patch('derecho.api.speak_text') as speak:
            worker=threading.Thread(target=lambda:responses.append(client.post('/api/translation/confirm',json={**BODY,'job_id':'e'*32})))
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                cancel=client.post('/api/translation/cancel',json={'job_id':'e'*32})
                self.assertEqual(cancel.status_code,200)
                worker.join(1)
                self.assertFalse(worker.is_alive(),'Cancellation waited for model completion')
                self.assertEqual(responses[0].status_code,409)
                self.assertFalse(api._operation_lock.locked())
                busy=client.post('/api/translation/confirm',json={**BODY,'job_id':'f'*32})
                self.assertEqual(busy.status_code,409)
                speak.assert_not_called()
            finally:
                release.set();worker.join(2)
                for _ in range(100):
                    if not _gates['gemma'].locked():break
                    threading.Event().wait(.01)

    def test_cancel_arriving_before_translation_prevents_model_work(self):
        client=TestClient(api.app)
        client.post('/api/translation/cancel',json={'job_id':'1'*32})
        with patch('derecho.translation.gemma_client.translate_text') as translate:
            result=client.post('/api/translation/confirm',json={**BODY,'job_id':'1'*32})
        self.assertEqual(result.status_code,409);translate.assert_not_called()

    def test_cancelled_local_playback_process_is_terminated(self):
        event=threading.Event()
        timer=threading.Timer(.1,event.set);timer.start()
        began=time.monotonic()
        try:
            with request_context(event):
                with self.assertRaises(RequestCancelled):
                    run_process([sys.executable,'-c','import time; time.sleep(60)'],timeout=65,check=True)
        finally:timer.cancel()
        self.assertLess(time.monotonic()-began,2)

    def test_deadline_frees_caller_but_retains_service_slot_until_completion(self):
        event=threading.Event();release=threading.Event()
        try:
            with request_context(event,seconds=.02):
                with self.assertRaises(RequestExpired):
                    service_call('gemma',lambda:release.wait(3))
            with self.assertRaises(ServiceBusy):service_call('gemma',lambda:'must not run')
        finally:
            release.set()
            for _ in range(100):
                if not _gates['gemma'].locked():break
                threading.Event().wait(.01)

    def test_failed_playback_retains_ram_replay_but_removes_disk_audio(self):
        from derecho.audio.privacy import install_audio_privacy
        from derecho.tts import piper_client as audio
        from derecho.integration import translator_pipeline as pipeline
        with tempfile.TemporaryDirectory() as d:
            output=Path(d)/'out.wav'
            def synth(*args,**kwargs):
                output.write_bytes(b'complete synthesized wav')
                raise audio.SpeechPlaybackError('speaker failed')
            test_api={'operation':lambda f:f(),'speak_text':synth}
            with patch('derecho.audio.privacy.Path.home',return_value=Path(d)),patch.object(audio,'OUTPUT_FILE',output),patch.object(audio,'speak_text',synth),patch.object(audio,'_has_audio',False),patch.object(pipeline,'speak_text'),patch.object(audio,'_play_latest') as play:
                install_audio_privacy(test_api)
                with self.assertRaises(audio.SpeechPlaybackError):test_api['speak_text']('Hello','English')
                self.assertFalse(output.exists())
                self.assertTrue(audio.audio_state()['has_audio'])
                test_api['replay_audio']();play.assert_called_once()

    def test_readiness_reports_dummy_output_and_missing_voices(self):
        from derecho.readiness import inspect_readiness
        status=subprocess.CompletedProcess([],0,stdout='Audio\n Sinks:\n * 35. Dummy Output\n Sources:\n')
        with patch('derecho.readiness.resolve_device',return_value='pipewire'),patch('derecho.readiness.subprocess.run',return_value=status),patch('derecho.readiness.Path.is_file',return_value=False):
            result=inspect_readiness()
        self.assertFalse(result['ready'])
        self.assertTrue(any('no usable default' in issue for issue in result['issues']))
        self.assertTrue(any('Missing speech voices' in issue for issue in result['issues']))

    def test_natural_detention_followup_uses_locator_evidence(self):
        from derecho.legal_ai.fast_answer import answer_fast
        history=[{'role':'user','content':'ICE detained my husband'}, {'role':'assistant','content':'Are you asking how to locate him?'}]
        result=answer_fast('How do I locate him?','en',history,lambda *a:True)
        self.assertEqual(result['status'],'answered')
        self.assertIn('locator',result['citations'][0]['quote'].lower())
