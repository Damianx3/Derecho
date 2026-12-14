# Derecho

Derecho is a Raspberry Pi 5 touchscreen project for offline speech translation
and source-based immigration-rights information. Models, voices, and documents
are installed locally; normal inference does not require cloud services.

![Derecho home screen](docs/images/home-screen.png)

## Final prototype

- **Translation Mode:** record speech, review the transcript, confirm the
  translation, then read and hear the result. Take Turn reverses the direction;
  Replay repeats the latest completed speech. Text remains visible if audio fails.
- **Languages:** English, Spanish, French, Brazilian Portuguese, and German
  (Deutsch). Interface language is separate from the selected speech languages.
- **Know Your Rights:** spoken or typed English/Spanish questions return a
  focused excerpt with a document title and page. A topic check rejects unrelated
  requests; missing evidence can produce clarification or an insufficient-evidence
  response. In the default extractive mode, Gemma does not write the excerpt.
- **Hardware:** Raspberry Pi 5, touchscreen, USB microphone, and configured
  speaker output. Recent Pi testing used an IPX4 Bluetooth speaker.
- **Startup:** prepares Gemma, available Piper voices, and the extractive search
  index. A local Whisper server avoids loading the model for every recording.

Whisper Small was used for the final Pi trials. Configure its installed path in
`.derecho-device.env`; without an override, the launcher retains its Tiny default.
Models and voice files are not included in Git.

## How it works

**Translation:** microphone → Whisper transcript → user review → Gemma
translation → Piper speech and on-screen text.

**Know Your Rights:** question → topic check → BM25 document search → focused
source excerpt and citation. Spoken questions use Whisper first; Piper can read
the result aloud. The documents are stored locally as PDFs and JSON files.

| Component | Technology |
| --- | --- |
| Touchscreen interface | React and Vite |
| Application backend | Python, FastAPI, and Uvicorn |
| Speech recognition | Whisper Small through whisper.cpp |
| Translation and topic classification | Gemma 4 E2B through LiteRT-LM |
| Speech output | Piper |
| Default document search | BM25 using `rank-bm25` |

## Run on a configured Pi

```sh
cp .derecho-device.env.example .derecho-device.env
# Check the model path and audio settings in that file, then:
./start-derecho.sh
```

Run from a Pi desktop terminal and leave the launcher running. For prerequisites,
Python/frontend installation, audio routing, and logs, see
[Pi setup](docs/pi-setup.md). The launcher does not install packages or models.

## Repository map

| Path | Contents |
| --- | --- |
| `backend/derecho/` | API, recording, translation, speech, rights answers and retrieval |
| `frontend/src/` | Touchscreen screens, language strings and interaction helpers |
| `data/legal_sources/` | Source PDFs, source metadata and searchable chunks |
| `backend/evaluation/` | Bilingual development questions |
| `docs/` | Setup, architecture, workflows and evaluation |
| `start-derecho.sh` | Local service startup and kiosk launcher |

The current merged collection has **130 source records and 5,615 chunks**.
The final presentation's Pi snapshot had **115 records and 5,160 chunks**;
its timings describe that tested setup, not a new benchmark of the expanded corpus.
See [Rights retrieval](docs/legal-retrieval.md) for current and experimental paths.

## Check a change

Use a separate test environment rather than installing packages globally:

```sh
python3 -m venv .venv-test
.venv-test/bin/python -m pip install -r backend/requirements-test.txt
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend .venv-test/bin/python -m unittest discover -s backend/tests
bash -n start-derecho.sh
cd frontend
npm ci
npm test
npm run build
```

Automated checks use controlled audio/model responses. Test physical microphone,
speaker, both turn directions, Replay, Cancel, and rights citations on the Pi too.
They do not establish speech accuracy or legal correctness.

Start with the [architecture](docs/architecture.md),
[system walkthrough](docs/system-walkthrough.md), and
[testing guide](docs/testing-plan.md). Follow [CONTRIBUTING.md](CONTRIBUTING.md)
for branches, pull requests, and team review before merging.

## Team

| Member | Primary responsibility |
| --- | --- |
| Damian | Hardware and system integration |
| Antonio | Speech recognition and translation |
| Jose | Document collection and retrieval |
| Alberto | Touchscreen interface |
