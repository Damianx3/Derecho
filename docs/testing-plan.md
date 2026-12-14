# Testing and evaluation

Run the checks from the repository root:

```sh
python3 -m venv .venv-test
. .venv-test/bin/activate
python -m pip install -r backend/requirements-test.txt
PYTHONPATH=backend python -m unittest discover -s backend/tests
npm --prefix frontend test
npm --prefix frontend run build
bash -n start-derecho.sh
```

The final local check passed 164 backend tests and 13 frontend tests. Tests use
controlled model responses and simulated hardware commands so they can run
without the Pi, installed model weights, or a physical speaker.

## Automated coverage

- Recording start/stop, the 60-second cap, cancellation, and device selection.
- Whisper responses, live previews, and fallback handling.
- Transcript review, translation requests, and separate speech playback.
- Latest-turn Replay, language direction, localization, and readable API errors.
- Topic decisions, retrieval, excerpt selection, citations, and unsupported input.
- Audio cleanup, readiness, warmup, request conflicts, and recovery paths.

The bilingual development question set is in
`backend/evaluation/legal_questions.json`. It contains labeled evidence and
out-of-scope questions. It supports repeatable retrieval and API checks:

```sh
PYTHONPATH=backend python -m derecho.retrieval.audit
PYTHONPATH=backend python -m derecho.retrieval.evaluate --method bm25 --deduplicate
```

Labels identify expected evidence, so retrieval scores describe that question
set rather than general legal accuracy. Re-run evaluation when the corpus or
retrieval changes. See [retrieval](legal-retrieval.md) for optional methods.

## Pi checks

After startup, check both modes using the actual microphone and speaker. Confirm
English/Spanish turns, transcript review, Take Turn, latest-message Replay,
volume, Cancel, scrolling, and a new session. Test the other configured
translation languages with speakers who understand them. Confirm ordinary use
with internet disconnected after setup.

Compare recognition and translation against the spoken meaning. Check whether
Rights excerpts answer the question and whether the displayed title and page
match the source. Include unrelated questions and questions without sufficient
evidence. Exercise longer sessions and interrupted requests.

Record performance with the procedure in [performance](translation-performance.md).
Automated tests verify code behavior; physical audio and language quality also
need these direct checks.
