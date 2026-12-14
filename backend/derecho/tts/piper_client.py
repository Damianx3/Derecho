from array import array
from pathlib import Path
import os
import atexit
import json
import logging
import select
import subprocess
import sys
import threading
import tempfile
import wave
from time import perf_counter
from derecho.request_control import checkpoint, run_process, RequestCancelled, RequestExpired

try:
    import numpy as np
except ImportError:
    np = None

from derecho.languages import VOICE_DIR, LANGUAGES, get_language
from derecho.audio.devices import resolve_device

PIPER_BIN = Path.home() / "Projects" / "piper-venv" / "bin" / "piper"
OUTPUT_FILE = Path.home() / "derecho-tts.wav"
_playback_lock = threading.Lock()
_state_lock = threading.Lock()
_volume = 80
_muted = False
_has_audio = False
_worker = None
_worker_unavailable = False
_warmed_voices = set()
PERSISTENT_PIPER = os.environ.get("DERECHO_PIPER_PERSISTENT", "1") == "1"
PIPER_PYTHON = Path(os.environ.get("DERECHO_PIPER_PYTHON", str(PIPER_BIN.with_name("python")))).expanduser()

class SpeechPlaybackError(RuntimeError):
    """Speech was synthesized, but the output device could not play it."""


def close_worker():
    global _worker
    process, _worker = _worker, None
    _warmed_voices.clear()
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()
    process.stdin.close(); process.stdout.close()

atexit.register(close_worker)

def worker_reply(timeout):
    deadline = perf_counter() + timeout
    while True:
        checkpoint()
        remaining = deadline - perf_counter()
        if remaining <= 0:
            raise RuntimeError("Piper worker timed out")
        if select.select([_worker.stdout], [], [], min(.1, remaining))[0]:
            break
    line = _worker.stdout.readline()
    if not line:
        raise RuntimeError("Piper worker stopped unexpectedly")
    return json.loads(line)

def _generate_speech(text, voice, output_file=None):
    global _worker, _worker_unavailable
    output_file = OUTPUT_FILE if output_file is None else output_file
    if PERSISTENT_PIPER and not _worker_unavailable:
        if _worker is None:
            try:
                _worker = subprocess.Popen([str(PIPER_PYTHON), str(Path(__file__).with_name("piper_worker.py"))],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
                if not worker_reply(30).get("ready"):
                    raise RuntimeError("Piper Python API unavailable")
            except (RequestCancelled, RequestExpired):
                close_worker()
                raise
            except (OSError, RuntimeError, ValueError):
                close_worker()
                _worker_unavailable = True
                logging.getLogger(__name__).warning("Persistent Piper unavailable; using the existing CLI")
        if _worker is not None:
            try:
                _worker.stdin.write(json.dumps({"model": str(voice), "text": text, "output": str(output_file)}) + "\n")
                _worker.stdin.flush()
                reply = worker_reply(180)
                if not reply.get("ok"):
                    raise RuntimeError("Piper synthesis failed: " + reply.get("error", "unknown error"))
                return
            except (RequestCancelled, RequestExpired):
                close_worker()
                raise
            except (OSError, RuntimeError, ValueError):
                close_worker()
                _worker_unavailable = True
                logging.getLogger(__name__).warning("Persistent Piper synthesis failed; using the existing CLI")
    run_process([str(PIPER_BIN), "-m", str(voice), "-f", str(output_file)],
                   input=text, text=True, check=True, timeout=180)

def generate_speech(text, voice, output_file=None):
    began = perf_counter()
    try:
        return _generate_speech(text, voice, output_file)
    finally:
        logging.getLogger("uvicorn.error").info(
            "speech_stage stage=synthesis duration_ms=%.0f persistent=%s",
            (perf_counter() - began) * 1000, PERSISTENT_PIPER and not _worker_unavailable)


def warm_voices():
    """Load available voices without playing audio or changing the replay buffer."""
    result = {}
    prompts = {'English': 'Ready.', 'Spanish': 'Listo.', 'French': 'Prêt.',
               'Portuguese': 'Pronto.', 'German': 'Bereit.'}
    with _playback_lock, tempfile.TemporaryDirectory(prefix='derecho-warmup-') as directory:
        for name, item in LANGUAGES.items():
            if not item['enabled']:
                continue
            voice = VOICE_DIR / item['voice']
            if not voice.is_file() or not Path(str(voice) + '.json').is_file():
                result[name] = 'missing'
                continue
            if str(voice) not in _warmed_voices:
                generate_speech(prompts[name], voice, Path(directory) / 'warmup.wav')
                if _worker is not None and not _worker_unavailable:
                    _warmed_voices.add(str(voice))
            result[name] = 'warm' if str(voice) in _warmed_voices else 'cli_fallback'
    return result


def audio_state():
    with _state_lock:
        return {"volume": _volume, "muted": _muted, "has_audio": _has_audio}

def set_volume(volume: int, muted: bool):
    global _volume, _muted
    if not 0 <= volume <= 100:
        raise ValueError("Volume must be between 0 and 100")
    with _state_lock:
        _volume, _muted = volume, muted
    return audio_state()

def scale_frames(frames, volume):
    """Piper emits little-endian signed 16-bit PCM; never modify its saved WAV."""
    if volume == 100:
        return frames
    if np is not None:
        # Float64 and ties-to-even match Python round for signed PCM samples.
        samples = np.frombuffer(frames, dtype="<i2").astype(np.float64)
        return np.rint(samples * volume / 100).astype("<i2").tobytes()
    samples = array("h", frames)
    if sys.byteorder != "little":
        samples.byteswap()
    samples = array("h", (round(sample * volume / 100) for sample in samples))
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()

def _play_audio(audio_file=None):
    audio_file = OUTPUT_FILE if audio_file is None else audio_file
    state = audio_state()
    if state["muted"] or state["volume"] == 0:
        return
    device = resolve_device('playback')
    routed = device in {'pipewire', 'pulse'} or device.startswith('bluealsa')
    try:
        lead_ms = int(os.environ.get('DERECHO_AUDIO_LEAD_MS', '1000' if routed else '0'))
    except ValueError:
        lead_ms = 1000 if routed else 0
    lead_ms = max(0, min(lead_ms, 3000))
    # Preserve the prototype's aplay WAV-file path. Apply volume to a temporary
    # copy, leaving the original intact for future replay at any volume.
    with tempfile.TemporaryDirectory(prefix="derecho-playback-") as directory:
        playback = Path(directory) / "playback.wav"
        with wave.open(str(audio_file), "rb") as reader:
            if reader.getsampwidth() != 2 or reader.getcomptype() != "NONE":
                raise RuntimeError("Playback volume requires 16-bit PCM Piper audio")
            with wave.open(str(playback), "wb") as writer:
                writer.setparams(reader.getparams())
                # Keep the output stream open before the first spoken sample.
                # Modify only this temporary copy, including on RAM-backed replay.
                frame_bytes = reader.getnchannels() * reader.getsampwidth()
                writer.writeframes(b'\0' * (reader.getframerate() * lead_ms // 1000 * frame_bytes))
                while frames := reader.readframes(4096):
                    writer.writeframes(scale_frames(frames, state["volume"]))
                if routed:
                    writer.writeframes(b'\0' * (reader.getframerate() // 4 * frame_bytes))
        run_process(["aplay", "-D", device, str(playback)],
                       check=True, timeout=180)

def _play_latest(audio_file=None):
    began = perf_counter()
    try:
        try:
            return _play_audio(audio_file)
        except (RequestCancelled, RequestExpired):
            raise
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            raise SpeechPlaybackError('Speech is ready, but the speaker could not play it. Check the connection and press Replay.') from error
    finally:
        logging.getLogger("uvicorn.error").info(
            "speech_stage stage=playback duration_ms=%.0f", (perf_counter() - began) * 1000)


def replay_audio():
    if not _playback_lock.acquire(blocking=False):
        raise RuntimeError("Audio is already playing")
    try:
        if not audio_state()["has_audio"] or not OUTPUT_FILE.is_file():
            raise ValueError("No translated audio to replay yet")
        _play_latest()
    finally:
        _playback_lock.release()

def speak_text(text: str, language: str, *, keep_for_replay=True) -> None:
    global _has_audio
    state = audio_state()
    if not keep_for_replay and (state["muted"] or state["volume"] == 0):
        return
    voice = VOICE_DIR / get_language(language)["voice"]
    if not voice.is_file() or not Path(str(voice) + ".json").is_file():
        raise ValueError(f"Piper model or configuration missing for {language}")
    with _playback_lock:
        if not keep_for_replay:
            with tempfile.TemporaryDirectory(prefix="derecho-legal-speech-") as directory:
                output = Path(directory) / "answer.wav"
                generate_speech(text, voice, output)
                _play_latest(output)
            return
        with _state_lock:
            _has_audio = False
        generate_speech(text, voice)
        with _state_lock:
            _has_audio = True
        _play_latest()
