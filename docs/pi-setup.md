# Raspberry Pi setup

Use a Pi desktop session with a touchscreen, USB microphone, and configured speaker.
The launcher expects these dependencies to be installed; it does not download them.

| Component | Location or requirement |
| --- | --- |
| Backend | Repository `.venv/bin/python` with `backend/requirements.txt` installed |
| Frontend | Compatible Node version (CI uses Node 22) and `npm ci` in `frontend/` |
| Whisper CLI/server | `~/Projects/whisper.cpp/build/bin/whisper-cli` and `whisper-server` |
| Whisper model | Installed multilingual model under `~/Projects/whisper.cpp/models/` |
| Gemma | `~/Projects/gemma-translator/venv/bin/litert-lm`, model name `gemma4-e2b` |
| Piper | `~/Projects/piper-venv/bin/piper` and Python API in that environment |
| Voices | Model/configuration pairs in `~/Projects/piper-voices/` |
| System commands | `curl`, `arecord`, `aplay`, `firefox`; `wpctl` for routed-audio checks |

## Install repository dependencies

From the checkout on the Pi (a Mac virtualenv cannot be copied to it):

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
cd frontend
npm ci
cd ..
cp .derecho-device.env.example .derecho-device.env
```

Inspect `.derecho-device.env` before launching. Its example selects multilingual
Whisper Small, extractive Rights mode and Bluetooth output through a working
`pipewire` route. Install Small first or change the path to an installed model.
Without a saved/exported model setting, the launcher defaults to Tiny.
Explicit exported values take priority over saved preferences.

## Start and update

```sh
./start-derecho.sh
```

The launcher starts or reuses local Gemma, Whisper, FastAPI and Vite, runs warmup,
then opens Firefox. Wait for startup to finish before recording. Warmup prepares
Gemma, available Piper voices, and the extractive corpus; it is not an audio test.
An unavailable Whisper server produces a visible CLI fallback. Piper also has a
CLI fallback. Readiness warnings still require checking the real device.

After updating backend files, stop the previous backend and restart the launcher
so Python loads the change. After changing the Whisper model, also stop the old
Whisper server. The launcher can reuse existing services and cannot infer their
model from the requested new path. Use the owning launch terminal to stop services.

If the installed whisper.cpp source lacks the server executable, build it once:

```sh
cmake --build "$HOME/Projects/whisper.cpp/build" --target whisper-server -j 2
```

## Rights dependencies

The launcher defaults to `DERECHO_LEGAL_EXTRACTIVE=1`. This mode needs the local
PDF metadata/chunks and rank-bm25, not an embedding model or semantic index.
Gemma is used for topic classification when a local question rule does not match.

Optional `/api/legal/search` and the alternative generated-answer path require
`backend/requirements-retrieval.txt`, a local embedding model and a matching
index. See [Rights retrieval](legal-retrieval.md). Set those up separately; they
are not required for the default demo workflow.

## Logs and diagnostics

| File | Contents |
| --- | --- |
| `~/derecho-api.log` | API requests, errors, model stages and speech durations |
| `~/gemma.log` | Local Gemma service output |
| `~/derecho-whisper.log` | Whisper server/model output |
| `~/derecho-ui.log` | Vite output, not the browser console |
| `~/derecho-warmup.log` | Startup warmup result |
| `~/derecho-audio-devices.log` | ALSA capture/playback inventory |

`curl --fail http://127.0.0.1:8000/api/health` checks that the backend responds.
`/api/readiness` reports device/voice issues; `/api/runtime` reports selected
runtime settings. For Bluetooth, use `wpctl status` to check the default sink.
See [audio setup](translation-audio.md) before changing routes.

Failure summaries include request IDs. Firefox's developer console reports the
matching ID for received API errors; connection failures may have no server ID.
Summaries omit transcripts, but subprocess output or tracebacks can contain extra
details, so review logs before sharing them. See [testing](testing-plan.md) for
live microphone, speaker and two-mode checks after an update.
