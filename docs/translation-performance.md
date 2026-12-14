# Pi performance measurements

The final Pi setup uses multilingual Whisper Small, Gemma 4 E2B, and Piper.
The launcher warms the local services before use. See [Pi setup](pi-setup.md).

## Recorded repeated runs

| Stage | Observed repeated runs |
| --- | --- |
| Whisper Small transcription | 6.431 s, 6.404 s |
| Gemma translation | 3.735 s, 3.075 s |
| Persistent Piper synthesis | 0.240 s, 0.216 s |

These are development observations from Pi logs in December 2026, with two
samples per stage from separate sessions. They are not an end-to-end benchmark.
The first Whisper run (12.508 s) is excluded from the repeated-run comparison.
The transcription endpoint timing includes stopping the recorder.
Playback time includes the spoken message and configured speaker lead-in; it
must not be reported as synthesis time. The Pi uses a 3-second lead-in to avoid
clipping the first word on its speaker route.

## Collect comparable measurements

Use the same recording and translation text for multiple runs. Record the model,
input duration, language, startup state, and device settings. Measure the time
until text appears separately from the time until speech begins or finishes.

API logs separate `translation_stage stage=gemma`, `legal_stage
stage=transcription`, and `speech_stage` synthesis/playback timings. Startup
warmup timing is separate from an ordinary user request. Recognition and
translation quality require checking the actual output, separately from speed.

Whisper's source fallback is Tiny; the saved device configuration selects Small.
Restart an existing Whisper server when changing its model. Piper retains up to
five loaded voices when its persistent worker is available, with a CLI fallback.
