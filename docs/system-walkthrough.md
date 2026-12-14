# System walkthrough

## Startup

Run `./start-derecho.sh` on the Pi desktop. It reads the saved device settings,
starts or checks the local services, builds the interface, and opens the browser.
Warmup loads the speech and translation models before the first conversation.
See [Pi setup](pi-setup.md) for installation and device settings.

## Translation

React sends recording requests to the Python FastAPI backend, served by Uvicorn.
Whisper Small transcribes the recording. The user reviews the transcript and
confirms it. Gemma translates the confirmed text, and the interface displays it.
A separate request asks Piper to synthesize and play the translation.

Take Turn reverses the active input/output direction while preserving each
speaker's language assignment. Each new turn requests its own audio. Replay
uses the latest completed translation audio. Text remains visible if audio fails.
English, Spanish, French, Brazilian Portuguese, and German are selectable.
The interface language is independent of the conversation's language pair.

## Know Your Rights

This mode supports English and Spanish. Whisper transcribes spoken questions.
The backend checks the topic using familiar encounter rules or a Gemma topic
decision. BM25 searches the local document passages, then evidence selection
returns a focused source excerpt with its title and page. The default workflow
does not ask Gemma to compose the displayed answer. Read-aloud uses Piper.
See [retrieval](legal-retrieval.md) for the corpus and optional experiments.

## State and recovery

React holds the current conversation. The backend coordinates recording,
translation, and playback, and prevents conflicting operations. Cancel stops a
tracked operation. Recording has a 60-second maximum. Readiness reports missing
services, models, voices, and audio routes.

Ordinary API recording cleanup removes the raw recording after processing.
Completed translation audio is held in memory for Replay; playback uses a
short-lived temporary file. Legal read-aloud keeps a bounded text cache and
synthesizes audio separately. PDFs and searchable JSON remain on disk.
Temporary cleanup depends on normal process execution; abrupt power loss can
leave files. Diagnostic logs remain until replaced or removed.

## Diagnosis

Browser API failures include a request ID when the server supplied one. Match
that ID to `~/derecho-api.log`. Other service output is in `~/gemma.log`,
`~/derecho-whisper.log`, and `~/derecho-ui.log`. Browser console messages are
separate from the Vite server log. Inspect logs before sharing them.

Tests and direct Pi checks are described in [testing](testing-plan.md).
