from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ConfigDict
from pathlib import Path
from collections import OrderedDict
from typing import Literal, Optional

from derecho.audio.recorder import start_recording, stop_recording
from derecho.integration.translator_pipeline import process_audio


from derecho.languages import get_language, public_languages
from derecho.tts.piper_client import audio_state, set_volume, replay_audio, speak_text
import os
import logging
import subprocess
import threading
import time
import uuid
from functools import wraps
from derecho.request_control import request_context, RequestCancelled, RequestExpired, ServiceBusy

from derecho.asr.live_transcription import LiveTranscription
from derecho.asr.whisper_client import WHISPER_SERVER, transcribe_audio

app = FastAPI()
_live = None
_legal_search = None
_legal_answers = OrderedDict()
_translation_jobs = {}
_translation_cancelled = OrderedDict()
_translation_speech = OrderedDict()
_gemma_warmed = False
_legal_jobs = {}
_legal_cancelled = OrderedDict()
_legal_jobs_lock = threading.Lock()
LIVE_PREVIEW = os.environ.get("DERECHO_LIVE_STT", "0") == "1" and bool(WHISPER_SERVER)

class StartRecordingRequest(BaseModel):
    source_language_code: str = "en"

@app.get("/api/record/status")
def recording_status():
    preview = _live
    return {"live_enabled": LIVE_PREVIEW, **(preview.status() if preview is not None else
            {"partial_transcript": "", "preview_warning": os.environ.get("DERECHO_LIVE_STT_WARNING", "")})}

_operation_lock = threading.Lock()
logger = logging.getLogger("uvicorn.error")

@app.middleware("http")
async def log_request_failures(request, call_next):
    request_id = uuid.uuid4().hex[:12]
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception as error:
        logger.error("request_failed id=%s method=%s path=%s error_type=%s",
                     request_id, request.method, request.url.path, type(error).__name__)
        response = JSONResponse(status_code=500, content={
            "detail": "Something went wrong. Check the device logs."
        })
    response.headers["X-Request-ID"] = request_id
    if response.status_code >= 400:
        logger.warning("request_failed id=%s method=%s path=%s status=%s duration_ms=%.0f",
                       request_id, request.method, request.url.path, response.status_code,
                       (time.monotonic() - started) * 1000)
    return response

def operation(function):
    if not _operation_lock.acquire(blocking=False):
        raise HTTPException(409, "Please wait for the current operation to finish")
    try:
        return function()
    except RequestCancelled as error:
        raise HTTPException(409, 'Request cancelled') from error
    except RequestExpired as error:
        raise HTTPException(504, str(error)) from error
    except ServiceBusy as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        logger.exception("Derecho operation failed: %s", function.__name__)
        raise HTTPException(400, str(error)) from error
    except RuntimeError as error:
        logger.exception("Derecho operation failed: %s", function.__name__)
        raise HTTPException(409, str(error)) from error
    except (OSError, subprocess.SubprocessError) as error:
        logger.exception("Derecho operation failed: %s", function.__name__)
        raise HTTPException(503, "Local audio or model service failed. Check the device logs.") from error
    finally:
        _operation_lock.release()

def translation_operation(job_id, function):
    event = threading.Event()
    if job_id:
        with _legal_jobs_lock:
            _translation_jobs[job_id] = event
            pending = _translation_cancelled.pop(job_id, None)
            if pending is not None and time.monotonic() - pending < 60:
                event.set()
    @wraps(function)
    def controlled():
        with request_context(event, seconds=150):
            result = function()
            from derecho.request_control import checkpoint
            checkpoint()
            return result
    try:
        return operation(controlled)
    finally:
        if job_id:
            with _legal_jobs_lock:
                _translation_jobs.pop(job_id, None)


class VolumeRequest(BaseModel):
    volume: int = Field(ge=0, le=100)
    muted: bool = False

@app.get("/api/languages")
def languages():
    return public_languages()

@app.get("/api/audio")
def get_audio_state():
    return audio_state()

@app.post("/api/audio/volume")
def volume(request: VolumeRequest):
    return set_volume(request.volume, request.muted)

class ReplayRequest(BaseModel):
    job_id: Optional[str] = Field(default=None, pattern=r'^[a-f0-9]{32}$')


@app.post("/api/audio/replay")
def replay(request: Optional[ReplayRequest] = None):
    def play():
        replay_audio()
        return audio_state()
    return translation_operation(request.job_id if request else None, play)



app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


class StopRecordingRequest(BaseModel):
    source_language_code: str
    source_language_name: str
    target_language_name: str


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/record/start")
def record_start(request: StartRecordingRequest = None):
    language_code = request.source_language_code if request else "en"
    if language_code not in {item["code"] for item in public_languages() if item["enabled"]}:
        raise HTTPException(400, "Unsupported source language")

    def start():
        global _live
        audio_path = start_recording()
        if _live is not None:
            _live.cancel()
        _live = LiveTranscription(audio_path, language_code) if LIVE_PREVIEW else None
        if _live is not None:
            _live.start()
        return audio_path

    audio_path = operation(start)

    return {
        "status": "recording",
        "audio_path": audio_path,
    }


@app.post("/api/record/stop")
def record_stop(request: StopRecordingRequest):
    try:
        source = get_language(request.source_language_name)
        get_language(request.target_language_name)
        if source["code"] != request.source_language_code:
            raise ValueError("Source language code does not match its name")
        if request.source_language_name == request.target_language_name:
            raise ValueError("Choose two different languages")
    except ValueError as error:
        raise HTTPException(400, str(error)) from error

    def translate():
        global _live
        preview, _live = _live, None
        try:
            audio_path = stop_recording()
            timings = {}
            transcript, translation = process_audio(
                audio_path, source["code"], request.source_language_name, request.target_language_name,
                finalize_transcript=preview.finalize if preview is not None and preview.language_code == source["code"] else None, timings=timings)
            return {"transcript": transcript, "translation": translation, "timings": timings, **audio_state()}
        finally:
            if preview is not None:
                preview.cancel()

    return operation(translate)


class TranslationCaptureRequest(BaseModel):
    job_id: Optional[str] = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    source_language_code: str


@app.post("/api/translation/transcribe")
def translation_transcribe(request: TranslationCaptureRequest):
    enabled = {item["code"] for item in public_languages() if item.get("enabled", True)}
    if request.source_language_code not in enabled:
        raise HTTPException(400, "Unsupported source language")
    def transcribe():
        global _live
        preview, _live = _live, None
        try:
            path = stop_recording()
            text = (preview.finalize() if preview is not None
                    and preview.language_code == request.source_language_code
                    else transcribe_audio(path, request.source_language_code))
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Whisper returned an empty transcript")
            if len(text) > 6000:
                raise ValueError("Please record a shorter sentence")
            return {"transcript": text.strip()}
        finally:
            if preview is not None:
                preview.cancel()
    return translation_operation(request.job_id, transcribe)


class TranslationConfirmRequest(StopRecordingRequest):
    job_id: Optional[str] = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    transcript: str = Field(min_length=1, max_length=6000)
    defer_audio: bool = False


@app.post("/api/translation/confirm")
def translation_confirm(request: TranslationConfirmRequest):
    try:
        source = get_language(request.source_language_name)
        target = get_language(request.target_language_name)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if (source["code"] != request.source_language_code or source["code"] == target["code"]
            or not source.get("enabled", True) or not target.get("enabled", True)):
        raise HTTPException(400, "Choose valid, different translation languages")
    text = request.transcript.strip()
    if not text:
        raise HTTPException(400, "Enter text to translate")
    def translate():
        from derecho.translation.gemma_client import translate_text
        began = time.monotonic()
        try:
            translated = translate_text(text, request.source_language_name, request.target_language_name)
        finally:
            logger.info('translation_stage stage=gemma duration_ms=%.0f', (time.monotonic() - began) * 1000)
        if request.defer_audio:
            speech_id = uuid.uuid4().hex
            _translation_speech[speech_id] = (translated, request.target_language_name, time.monotonic())
            while len(_translation_speech) > 16:
                _translation_speech.popitem(last=False)
            return {'transcript': text, 'translation': translated, 'speech_id': speech_id,
                    'audio_warning': None, 'has_audio': False}
        audio_warning = None
        try:
            speak_text(translated, request.target_language_name)
        except (RequestCancelled, RequestExpired):
            raise
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            logger.warning('translation_audio_failed text_preserved=true')
            audio_warning = 'Translation completed, but speech could not play. Check the speaker and try Replay.'
        return {"transcript": text, "translation": translated, "audio_warning": audio_warning, **audio_state()}
    return translation_operation(request.job_id, translate)


class TranslationSpeechRequest(BaseModel):
    speech_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    job_id: Optional[str] = Field(default=None, pattern=r'^[a-f0-9]{32}$')


@app.post('/api/translation/speak')
def translation_speak(request: TranslationSpeechRequest):
    def play():
        saved = _translation_speech.get(request.speech_id)
        if saved is None or time.monotonic() - saved[2] > 600:
            _translation_speech.pop(request.speech_id, None)
            raise HTTPException(404, 'This translation is no longer available for speech')
        speak_text(saved[0], saved[1])
        return audio_state()
    return translation_operation(request.job_id, play)


@app.post('/api/warmup')
def warmup():
    def prepare():
        global _gemma_warmed
        from derecho.translation.gemma_client import complete_chat
        from derecho.tts.piper_client import warm_voices
        began = time.monotonic()
        try:
            if not _gemma_warmed:
                complete_chat([{'role': 'user', 'content': 'Reply only OK.'}], timeout=120, max_tokens=8)
                _gemma_warmed = True
            voices = warm_voices()
            if os.environ.get('DERECHO_LEGAL_EXTRACTIVE', '0') == '1':
                from derecho.legal_ai.fast_answer import corpus
                corpus()
        finally:
            logger.info('translation_stage stage=warmup duration_ms=%.0f', (time.monotonic() - began) * 1000)
        return {'status': 'ready', 'voices': voices}
    return operation(prepare)


class LegalSearchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    language_code: Literal["en", "es"]
    top_k: int = Field(default=5, ge=1, le=10)


def get_legal_search():
    global _legal_search
    if _legal_search is None:
        try:
            from derecho.legal_ai.search import LegalSearch

            root = Path(__file__).resolve().parents[2]
            model_path = os.environ.get("DERECHO_EMBEDDING_MODEL", str(root / "models/multilingual-e5-small"))
            index_path = os.environ.get("DERECHO_LEGAL_INDEX", str(root / "models/legal-e5.npz"))
            _legal_search = LegalSearch(model_path, index_path)
        except (ImportError, OSError, ValueError) as error:
            logger.error("legal_search_failed stage=initialization error_type=%s", type(error).__name__)
            raise HTTPException(503, "Legal search is not configured. Check the device logs.") from error
    return _legal_search


@app.post("/api/legal/search")
def legal_search(request: LegalSearchRequest):
    def retrieve():
        if not request.question.strip():
            raise ValueError("Enter a question")
        return get_legal_search().search(request.question, request.language_code, request.top_k)

    return operation(retrieve)


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=6000)


class LegalAnswerRequest(BaseModel):
    job_id: Optional[str] = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    question: str = Field(min_length=1, max_length=1000)
    language_code: Literal["en", "es"]
    history: list[HistoryMessage] = Field(default_factory=list, max_length=6)


@app.post("/api/legal/answer")
def legal_answer(request: LegalAnswerRequest):
    def answer():
        if not request.question.strip():
            raise ValueError("Enter a question")
        from derecho.legal_ai.answer import answer_question

        began = time.monotonic()
        cancelled = threading.Event()
        def checkpoint(stage):
            if cancelled.is_set():
                raise HTTPException(409, "Legal request cancelled")
        if request.job_id:
            with _legal_jobs_lock:
                _legal_jobs[request.job_id] = cancelled
                pending = _legal_cancelled.pop(request.job_id, None)
                if pending is not None and time.monotonic() - pending < 60:
                    cancelled.set()
        try:
            arguments = (lambda: get_legal_search(), request.question, request.language_code,
                         [message.model_dump() for message in request.history])
            with request_context(cancelled, seconds=150):
                result = (answer_question(*arguments, checkpoint=checkpoint) if request.job_id
                          else answer_question(*arguments))
            checkpoint("complete")
            answer_id = uuid.uuid4().hex
            _legal_answers[answer_id] = (result["answer"], request.language_code)
            while len(_legal_answers) > 20:
                _legal_answers.popitem(last=False)
            return {**result, "answer_id": answer_id}
        except (RequestCancelled, RequestExpired, ServiceBusy):
            raise
        except (RuntimeError, OSError) as error:
            logger.error("legal_answer_failed stage=model_service error_type=%s code=%s http_status=%s",
                         type(error).__name__, getattr(error, "code", "unknown"),
                         getattr(error, "status_code", None))
            raise HTTPException(503, "Legal answer service is unavailable. Check the device logs.") from error
        finally:
            logger.info("legal_request job=%s duration_ms=%.0f cancelled=%s",
                        request.job_id or "none", (time.monotonic() - began) * 1000, cancelled.is_set())
            if request.job_id:
                with _legal_jobs_lock:
                    _legal_jobs.pop(request.job_id, None)

    return operation(answer)


class LegalSpeechRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer_id: str = Field(min_length=1, max_length=64)
    job_id: Optional[str] = Field(default=None, pattern=r"^[a-f0-9]{32}$")


@app.post("/api/legal/speak")
def legal_speak(request: LegalSpeechRequest):
    def play():
        saved = _legal_answers.get(request.answer_id)
        if saved is None:
            raise HTTPException(404, "This legal answer is no longer available for speech")
        text, language_code = saved
        began = time.monotonic()
        try:
            speak_text(text, {"en": "English", "es": "Spanish"}[language_code], keep_for_replay=False)
        except (RequestCancelled, RequestExpired):
            raise
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            logger.error("legal_speech_failed stage=playback error_type=%s", type(error).__name__)
            raise HTTPException(503, "Legal speech playback failed. Check the speaker and voice files.") from error
        finally:
            logger.info("legal_stage stage=speech duration_ms=%.0f", (time.monotonic() - began) * 1000)
        return {"status": "played"}

    return translation_operation(request.job_id, play)


class LegalRecordingRequest(BaseModel):
    language_code: Literal["en", "es"]


@app.post("/api/legal/transcribe")
def legal_transcribe(request: LegalRecordingRequest):
    """Finish the shared microphone capture without translating or playing it."""
    def transcribe():
        global _live
        preview, _live = _live, None
        began = time.monotonic()
        try:
            path = stop_recording()
            text = (preview.finalize() if preview is not None
                    and preview.language_code == request.language_code
                    else transcribe_audio(path, request.language_code))
            if len(text) > 1000:
                raise ValueError("Please ask a shorter question")
            return {"transcript": text}
        finally:
            logger.info("legal_stage stage=transcription duration_ms=%.0f",
                        (time.monotonic() - began) * 1000)
            if preview is not None:
                preview.cancel()
    return operation(transcribe)


@app.post("/api/record/cancel")
def record_cancel():
    def cancel():
        global _live
        if _live is not None:
            _live.cancel()
            _live = None
        stop_recording()
        return {"status": "cancelled"}
    return operation(cancel)


class LegalCancelRequest(BaseModel):
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")


@app.post("/api/legal/cancel")
def legal_cancel(request: LegalCancelRequest):
    with _legal_jobs_lock:
        event = _legal_jobs.get(request.job_id)
        if event is not None:
            event.set()
        else:
            # The cancel request can reach the server before the answer request.
            _legal_cancelled[request.job_id] = time.monotonic()
            while len(_legal_cancelled) > 64:
                _legal_cancelled.popitem(last=False)
    return {"status": "cancelling"}


@app.post("/api/translation/cancel")
def translation_cancel(request: LegalCancelRequest):
    with _legal_jobs_lock:
        event = _translation_jobs.get(request.job_id)
        if event is not None:
            event.set()
        else:
            _translation_cancelled[request.job_id] = time.monotonic()
            while len(_translation_cancelled) > 64:
                _translation_cancelled.popitem(last=False)
    return {"status": "cancelling"}


@app.post("/api/audio/stop")
def audio_stop(request: LegalCancelRequest):
    return translation_cancel(request)


@app.get("/api/runtime")
def runtime_configuration():
    return {"legal_extractive": os.environ.get('DERECHO_LEGAL_EXTRACTIVE', '0') == '1',
            "speaker_device": os.environ.get('DERECHO_SPEAKER_DEVICE', '').strip()}


@app.get("/api/readiness")
def readiness():
    from derecho.readiness import inspect_readiness
    return inspect_readiness()


# Delete completed audio files; retain only the latest translation replay in RAM.
if os.environ.get("DERECHO_AUDIO_PRIVACY", "1") == "1":
    from derecho.audio.privacy import install_audio_privacy
    install_audio_privacy(globals())
