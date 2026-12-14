# Audio and language setup

## Capture and speaker routing

USB capture and playback inventories are checked separately. Automatic selection
prefers known USB card IDs, then a sole suitable USB endpoint. Ambiguous or missing
devices produce an error rather than silently selecting HDMI.

Override the route in `.derecho-device.env` when needed:

```sh
export DERECHO_MIC_DEVICE='plughw:CARD=Device,DEV=0'
export DERECHO_SPEAKER_DEVICE='pipewire'
export DERECHO_AUDIO_LEAD_MS=3000
```

The final Pi trials used an IPX4 Bluetooth speaker. Pair and connect it in the Pi's
desktop session and select it as the default output. `wpctl status` should show the
speaker under Sinks, not Dummy Output. `pipewire` is an ALSA route only when that
PCM is installed; Bluetooth connection alone does not create it. Keep the route
that actually works on the device. Readiness reports routing/voice issues without
changing system volume or pairing devices.

## Playback and Replay

Piper generates speech; a temporary playback copy applies Derecho's volume and
leading silence. Volume and mute affect Derecho output, not the system mixer.
Changes apply to the next playback. Lead-in is configurable from 0–3000 ms and
applies to Replay too. Routed playback also has a short ending buffer.

The API keeps the latest completed translation audio in memory for Replay.
Temporary files are removed after normal processing. A speech error preserves
translated text. Speech for a new turn is distinct from Replay of completed audio.
Rights read-aloud uses separate temporary audio and does not replace translation Replay.

## Installed voices

`backend/derecho/languages.py` defines speech languages and voice filenames:

| Language | Voice |
| --- | --- |
| English | `en_US-lessac-medium.onnx` |
| Spanish | `es_ES-davefx-medium.onnx` |
| French | `fr_FR-siwis-medium.onnx` |
| Brazilian Portuguese | `pt_BR-faber-medium.onnx` |
| German | `de_DE-thorsten-medium.onnx` |

Each voice needs its matching `.onnx.json` configuration in
`~/Projects/piper-voices/`, or the exported `DERECHO_VOICE_DIR` folder. Voice files
are downloaded separately. Check the publisher's model card/license before reuse.
The Spanish voice is an `es_ES` voice; it is not a Mexico-specific voice.

The interface no longer displays a Still testing label. Registry testing metadata
is separate from whether a language is selectable. Model quality needs actual
speech and bilingual review, not just a successful voice-file check.

## Privacy

With the default audio privacy adapter, input WAVs are deleted when the processing
operation finishes, including handled cancellation/failure. Translation WAVs are
removed after they are copied into the memory-backed Replay buffer. Temporary
playback files are removed normally; abrupt power loss can leave files. Done
clears the screen, not all process memory, and deletion is not secure erasure.
