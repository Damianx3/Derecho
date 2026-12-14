"""Audio lifecycle adapter for the Pi API; no persistent replay recording."""
from functools import wraps
from pathlib import Path
import tempfile


def install_audio_privacy(api):
    from derecho.tts import piper_client as audio
    from derecho.integration import translator_pipeline as pipeline
    if api.get('_audio_privacy_installed'):
        return
    api['_audio_privacy_installed'] = True
    replay = {'wav': None}
    original_speak = audio.speak_text
    original_operation = api['operation']
    raw = Path.home() / 'derecho-live-test.wav'

    @wraps(original_speak)
    def speak(text, language, *, keep_for_replay=True):
        if not keep_for_replay:
            return original_speak(text, language, keep_for_replay=False)
        replay['wav'] = None
        try:
            result = original_speak(text, language, keep_for_replay=True)
            replay['wav'] = audio.OUTPUT_FILE.read_bytes()
            return result
        except audio.SpeechPlaybackError:
            # Synthesis succeeded. Retain only RAM replay even when playback fails.
            replay['wav'] = audio.OUTPUT_FILE.read_bytes()
            raise
        finally:
            audio.OUTPUT_FILE.unlink(missing_ok=True)
            with audio._state_lock:
                audio._has_audio = replay['wav'] is not None

    def replay_audio():
        if not audio._playback_lock.acquire(blocking=False):
            raise RuntimeError('Audio is already playing')
        try:
            if replay['wav'] is None:
                raise ValueError('No translated audio to replay yet')
            with tempfile.TemporaryDirectory(prefix='derecho-replay-') as directory:
                path = Path(directory) / 'replay.wav'
                path.write_bytes(replay['wav'])
                audio._play_latest(path)
        finally:
            audio._playback_lock.release()

    def operation(function):
        # Cleanup runs INSIDE the existing lock, before another capture can start.
        if function.__name__ not in {'translate', 'transcribe', 'cancel'}:
            return original_operation(function)
        @wraps(function)
        def cleaned():
            try:
                return function()
            finally:
                raw.unlink(missing_ok=True)
        return original_operation(cleaned)

    pipeline.speak_text = api['speak_text'] = speak
    api['replay_audio'] = replay_audio
    api['operation'] = operation
    # Remove leftovers from sessions before this lifecycle policy was installed.
    raw.unlink(missing_ok=True)
    audio.OUTPUT_FILE.unlink(missing_ok=True)
    with audio._state_lock:
        audio._has_audio = False
