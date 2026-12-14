# How Translation Mode works

## One turn

1. Select the two speech languages. The interface language is independent.
2. Hold the microphone control to start 16 kHz, mono, 16-bit PCM recording.
   Recording has a 60-second fail-safe.
3. The launcher enables Whisper previews when its local server is available.
   These are replaceable snapshots, not word-by-word translation.
4. Release to finalize transcription. Review the transcript before confirming.
5. Gemma translates the confirmed text. Its prompt requests a translation,
   including names, numbers and negation, rather than an answer to the question.
6. The interface displays the translation and separately requests Piper speech.
7. Let playback finish. Replay repeats the latest completed translation;
   Take Turn reverses direction; Speak Again keeps the active speaker.
8. Done clears the conversation and returns home. Cancel ignores stale results.

## Code to read

- `frontend/src/App.jsx`: screens and turn state.
- `translationDirection.mjs`: direction without swapping speaker assignments.
- `translationSpeech.mjs`: new speech versus explicit Replay.
- `apiRequest.mjs`: timeouts, readable errors and cancellation notification.
- `backend/derecho/api.py`: transcription, confirmation, speech and warmup routes.
- `asr/whisper_client.py`: persistent server requests with CLI fallback.
- `translation/gemma_client.py`: local Gemma client.
- `tts/piper_client.py`, `piper_worker.py`: synthesis and playback.

## Loading and speech

Whisper Small was selected in the final Pi setup. The repository retains a Tiny
fallback default until a model path is set. Changing the path does not replace an
already-running Whisper server: restart the old service before testing a model.

Piper retains up to five voices and startup warms installed voices without playing
audio or overwriting Replay. If its worker is unavailable it uses the CLI; this
fallback does not keep voices loaded. The latest completed translation audio is
held in memory by the API privacy adapter and written to a temporary WAV for Replay.

Bluetooth output can clip the first word while the speaker wakes. A configurable
lead-in is applied to every playback, including Replay. The final Pi used 3000 ms;
this delay is separate from synthesis time. See [audio setup](translation-audio.md).

## Testing

Check both turn directions, latest-message Replay, Cancel, navigation home, volume,
and microphone/speaker operation. Tests with mock responses verify software
behavior; fluent-speaker review is needed for model quality. Five languages are
selectable; that does not establish a controlled quality comparison among them.
