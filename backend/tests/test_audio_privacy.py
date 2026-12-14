import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from derecho.audio.privacy import install_audio_privacy
from derecho.tts import piper_client as audio
from derecho.integration import translator_pipeline as pipeline

class PrivacyTests(unittest.TestCase):
    def test_cleanup_and_memory_replay(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); output=root/'derecho-tts.wav'; raw=root/'derecho-live-test.wav'
            def synth(*args, **kwargs): output.write_bytes(b'example-wav')
            api={'operation':lambda fn:fn(), 'speak_text':synth}
            with patch('derecho.audio.privacy.Path.home', return_value=root), patch.object(audio,'OUTPUT_FILE',output), patch.object(audio,'speak_text',synth), patch.object(audio,'replay_audio'), patch.object(audio,'_has_audio',False), patch.object(pipeline,'speak_text'), patch.object(audio,'_play_latest') as play:
                install_audio_privacy(api)
                api['speak_text']('hello','English')
                self.assertFalse(output.exists())
                self.assertTrue(audio.audio_state()['has_audio'])
                api['replay_audio']()
                self.assertFalse(Path(play.call_args.args[0]).exists())
                raw.write_bytes(b'private')
                def transcribe(): raise RuntimeError('test failure')
                with self.assertRaises(RuntimeError): api['operation'](transcribe)
                self.assertFalse(raw.exists())
                raw.write_bytes(b'active capture')
                def start(): return 'recording'
                api['operation'](start)
                self.assertTrue(raw.exists())

    def test_failed_synthesis_removes_partial_file(self):
        with tempfile.TemporaryDirectory() as d:
            output=Path(d)/'out.wav'
            def synth(*a,**k):
                output.write_bytes(b'partial')
                raise RuntimeError('failed')
            api={'operation':lambda f:f(), 'speak_text':synth}
            with patch('derecho.audio.privacy.Path.home',return_value=Path(d)), patch.object(audio,'OUTPUT_FILE',output),patch.object(audio,'speak_text',synth),patch.object(audio,'replay_audio'),patch.object(audio,'_has_audio',False),patch.object(pipeline,'speak_text'):
                install_audio_privacy(api)
                with self.assertRaises(RuntimeError): api['speak_text']('hello','English')
                self.assertFalse(output.exists())
                self.assertFalse(audio.audio_state()['has_audio'])
