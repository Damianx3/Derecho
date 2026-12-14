import os
import io
import sys
from array import array
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from derecho.tts import piper_client as audio
from derecho.languages import get_language, public_languages

class AudioTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.original = Path(self.directory.name) / 'original.wav'
        self.frames = array('h', [10000, -10000, 32767, -32768, 0]).tobytes()
        if sys.byteorder != 'little':
            samples = array('h', self.frames); samples.byteswap(); self.frames = samples.tobytes()
        with wave.open(str(self.original), 'wb') as writer:
            writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(22050)
            writer.writeframes(self.frames)
        audio.set_volume(80, False)
        resolver = patch.object(audio, 'resolve_device', return_value='plughw:CARD=UACDemoV10,DEV=0')
        resolver.start()
        self.addCleanup(resolver.stop)

    def samples(self, frames):
        samples = array('h', frames)
        if sys.byteorder != 'little': samples.byteswap()
        return list(samples)

    def test_volume_scaling_and_boundaries(self):
        self.assertEqual(self.samples(audio.scale_frames(self.frames, 50)), [5000,-5000,16384,-16384,0])
        self.assertEqual(self.samples(audio.scale_frames(self.frames, 0)), [0]*5)
        self.assertEqual(audio.scale_frames(self.frames, 100), self.frames)
        with self.assertRaises(ValueError): audio.set_volume(101, False)

    def test_replay_uses_saved_audio_without_resynthesis(self):
        before = self.original.read_bytes()
        audio.set_volume(50, False)
        def playback(command, **kwargs):
            self.assertEqual(command[:3], ['aplay', '-D', 'plughw:CARD=UACDemoV10,DEV=0'])
            self.assertEqual(len(command), 4)
            with wave.open(command[3], 'rb') as reader:
                self.assertEqual(self.samples(reader.readframes(reader.getnframes()))[0], 5000)
        with patch.object(audio, 'OUTPUT_FILE', self.original), patch.object(audio, '_has_audio', True):
            with patch.object(audio.subprocess, 'run', side_effect=playback) as launch:
                audio.replay_audio()
                launch.assert_called_once()
        self.assertEqual(before, self.original.read_bytes())

    def test_volume_changes_apply_to_next_playback_and_mute_skips_audio(self):
        levels = []
        def playback(command, **kwargs):
            with wave.open(command[3], 'rb') as reader:
                levels.append(self.samples(reader.readframes(reader.getnframes()))[0])
        with patch.object(audio, 'OUTPUT_FILE', self.original), patch.object(audio.subprocess, 'run', side_effect=playback):
            audio.set_volume(50, False); audio._play_latest()
            audio.set_volume(100, False); audio._play_latest()
            audio.set_volume(100, True); audio._play_latest()
        self.assertEqual(levels, [5000,10000])

    def test_failed_playback_releases_replay_lock(self):
        with patch.object(audio, '_has_audio', True), patch.object(audio, 'OUTPUT_FILE', self.original):
            with patch.object(audio, '_play_latest', side_effect=OSError('speaker unavailable')):
                with self.assertRaises(OSError): audio.replay_audio()
        self.assertFalse(audio._playback_lock.locked())

    def test_no_audio_and_busy_replay(self):
        with patch.object(audio, '_has_audio', False):
            with self.assertRaises(ValueError): audio.replay_audio()
        audio._playback_lock.acquire()
        try:
            with self.assertRaises(RuntimeError): audio.replay_audio()
        finally: audio._playback_lock.release()

    def test_registry_and_unknown_language(self):
        self.assertEqual(get_language('Spanish')['code'], 'es')
        self.assertEqual(len(public_languages()), 5)
        self.assertTrue(get_language('French')['testing'])
        with self.assertRaises(ValueError): get_language('Unknown')

    def test_legal_speech_preserves_translation_replay_and_cleans_temporary_wav(self):
        voice = Path(self.directory.name) / "voice.onnx"
        voice.touch()
        Path(str(voice) + ".json").touch()
        before = self.original.read_bytes()
        outputs = []
        def generate(text, model, output):
            outputs.append(output)
            output.write_bytes(before)
        with patch.object(audio, "VOICE_DIR", voice.parent):
            with patch.object(audio, "get_language", return_value={"voice": voice.name}):
                with patch.object(audio, "OUTPUT_FILE", self.original), patch.object(audio, "_has_audio", True):
                    with patch.object(audio, "generate_speech", side_effect=generate):
                        with patch.object(audio.subprocess, "run") as playback:
                            audio.speak_text("Legal response", "English", keep_for_replay=False)
                    self.assertTrue(audio.audio_state()["has_audio"])
        self.assertEqual(self.original.read_bytes(), before)
        self.assertFalse(outputs[0].exists())
        self.assertEqual(playback.call_args.args[0][:3],
                         ["aplay", "-D", "plughw:CARD=UACDemoV10,DEV=0"])

    def test_failed_legal_synthesis_preserves_saved_translation(self):
        voice = Path(self.directory.name) / "voice.onnx"
        voice.touch()
        Path(str(voice) + ".json").touch()
        before = self.original.read_bytes()
        with patch.object(audio, "VOICE_DIR", voice.parent):
            with patch.object(audio, "get_language", return_value={"voice": voice.name}):
                with patch.object(audio, "OUTPUT_FILE", self.original), patch.object(audio, "_has_audio", True):
                    with patch.object(audio, "generate_speech", side_effect=RuntimeError("synthesis failed")):
                        with self.assertRaises(RuntimeError):
                            audio.speak_text("Legal response", "English", keep_for_replay=False)
                    self.assertTrue(audio.audio_state()["has_audio"])
        self.assertFalse(audio._playback_lock.locked())
        self.assertEqual(self.original.read_bytes(), before)

if __name__ == '__main__': unittest.main()


class ScalingOptimizationTests(unittest.TestCase):
    def test_vectorized_scaling_matches_python_for_every_pcm_value(self):
        if audio.np is None:
            self.skipTest('NumPy is optional')
        frames = array('h', range(-32768, 32768)).tobytes()
        for volume in (0, 1, 33, 50, 80, 99, 100):
            fast = audio.scale_frames(frames, volume)
            with patch.object(audio, 'np', None):
                reference = audio.scale_frames(frames, volume)
            self.assertEqual(fast, reference)

    def test_muted_legal_speech_skips_model_work_but_translation_is_preserved(self):
        audio.set_volume(80, True)
        try:
            with patch.object(audio, 'generate_speech') as synthesize:
                audio.speak_text('Legal answer', 'English', keep_for_replay=False)
                synthesize.assert_not_called()
        finally:
            audio.set_volume(80, False)


class BluetoothLeadInTests(unittest.TestCase):
    setUp = AudioTests.setUp
    def test_routed_playback_preserves_every_speech_sample_and_adds_padding(self):
        before = self.original.read_bytes()
        audio.set_volume(100, False)
        def playback(command, **kwargs):
            self.assertEqual(command[:3], ['aplay', '-D', 'pipewire'])
            with wave.open(command[3], 'rb') as reader:
                frames = reader.readframes(reader.getnframes())
                lead = 22050 * 2
                self.assertEqual(frames[:lead], bytes(lead))
                self.assertEqual(frames[lead:lead+len(self.frames)], self.frames)
                self.assertEqual(frames[lead+len(self.frames):], bytes(22050//4*2))
        with patch.object(audio, 'resolve_device', return_value='pipewire'), patch.dict(os.environ, {'DERECHO_AUDIO_LEAD_MS':'1000'}):
            with patch.object(audio.subprocess, 'run', side_effect=playback):
                audio._play_audio(self.original)
        self.assertEqual(self.original.read_bytes(), before)

    def test_invalid_padding_setting_does_not_break_playback(self):
        with patch.object(audio, 'resolve_device', return_value='pipewire'), patch.dict(os.environ, {'DERECHO_AUDIO_LEAD_MS':'bad'}):
            with patch.object(audio.subprocess, 'run') as launch:
                audio._play_audio(self.original)
                launch.assert_called_once()
