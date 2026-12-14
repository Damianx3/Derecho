# Derecho architecture

The Pi hosts the React touchscreen, FastAPI backend, local models, and documents.
Uvicorn serves the backend. Vite serves the kiosk interface in the current launcher.
Normal inference stays on the Pi after setup.

## Translation Mode

```mermaid
flowchart LR
  Mic[USB microphone] --> Whisper[Whisper transcript]
  Whisper --> Review[User reviews and confirms]
  Review --> Gemma[Gemma translation]
  Gemma --> Text[Translation displayed]
  Text --> Piper[Piper speech]
  Piper --> Speaker[Speaker output]
```

`frontend/src/App.jsx` manages the conversation. Recording starts through
`/api/record/start`; release calls `/api/translation/transcribe`. The user confirms
through `/api/translation/confirm` with deferred audio. The response contains the
translation and a speech token; `/api/translation/speak` generates and plays it.
The legacy `/api/record/stop` endpoint remains for compatibility.

New turns always request their own speech. Explicit Replay reuses the latest
completed audio. Take Turn changes the active direction without changing each
speaker's assigned language. Done clears the current UI session.

## Know Your Rights

```mermaid
flowchart LR
  Input[Spoken or typed question] --> Topic[Immigration topic check]
  Topic --> Search[BM25 candidate passages]
  Search --> Evidence[Focused excerpt selection]
  Evidence --> Display[Excerpt with source title and page]
```

Spoken questions first use Whisper. The launcher sets
`DERECHO_LEGAL_EXTRACTIVE=1`: `legal_ai/answer.py` delegates to
`legal_ai/fast_answer.py`. Familiar encounter patterns pass local topic rules;
other wording uses Gemma's JSON topic classification. Python enforces the result.
The answer is selected source text, not a Gemma-written legal explanation.

The fast path ranks same-language passages, checks topic/term coverage, and
selects contiguous source sentences. It can ask for clarification or return
insufficient evidence. A citation identifies a source; it does not establish that
the passage fully answers every possible question or applies to a person's case.

Alternative generated-answer and semantic/hybrid search modules remain for
experiments. `/api/legal/search` uses that optional retrieval stack. They are not
the default extractive answer path and require separate dependencies and indexes.

## Main components

| Component | Responsibility |
| --- | --- |
| `api.py` | Routes, validation, request IDs, operation control and speech tokens |
| `request_control.py` | Deadlines, cancellation checkpoints and model-service gates |
| `audio/recorder.py` | ALSA microphone capture, 60-second cap and valid-WAV checks |
| `asr/` | Whisper requests and rolling recording previews |
| `translation/gemma_client.py` | Local translation/chat requests and structured errors |
| `tts/piper_client.py`, `piper_worker.py` | Synthesis, five-voice reuse, warmup and playback |
| `audio/privacy.py` | Normal temporary-audio cleanup and memory-backed Replay |
| `readiness.py` | Read-only microphone, speaker and voice preflight |
| `LegalRights.jsx` | Questions, source details, cancellation and optional read-aloud |
| `ConversationScroll.jsx` | Shared small-screen conversation scrolling |

## Local data and lifetime

`sources.json` contains document metadata. `chunks.json` contains passage text,
source IDs and pages. BM25 is built in memory from these records; no SQL server
is needed. Recent browser conversation and bounded backend caches support
follow-ups and speech requests. Clearing the screen is distinct from clearing
backend memory. Normal operations delete temporary WAVs; crashes can leave files,
and deletion is not secure erasure. See [audio setup](translation-audio.md).
