#!/bin/bash
# Start the normal offline pipeline and show failures before opening the kiosk.
set -Eeuo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Device preferences survive launches; explicit environment values take priority.
override_names=()
override_values=()
for preference in DERECHO_WHISPER_MODEL DERECHO_AUDIO_LEAD_MS DERECHO_SPEAKER_DEVICE DERECHO_LEGAL_EXTRACTIVE; do
  if printenv "$preference" >/dev/null; then
    override_names+=("$preference")
    override_values+=("${!preference}")
  fi
done
if [[ -f "$PROJECT_DIR/.derecho-device.env" ]]; then
  source "$PROJECT_DIR/.derecho-device.env"
fi
for ((index=0; index<${#override_names[@]}; index++)); do
  export "${override_names[index]}=${override_values[index]}"
done
export DERECHO_LEGAL_EXTRACTIVE="${DERECHO_LEGAL_EXTRACTIVE:-1}"
export DERECHO_SPEAKER_DEVICE="${DERECHO_SPEAKER_DEVICE:-}"
GEMMA_DIR="$HOME/Projects/gemma-translator"
GEMMA_BIN="$GEMMA_DIR/venv/bin/litert-lm"
BACKEND_PYTHON="$PROJECT_DIR/.venv/bin/python"
WHISPER_DIR="$HOME/Projects/whisper.cpp"
WHISPER_SERVER_BIN="${DERECHO_WHISPER_SERVER_BIN:-$WHISPER_DIR/build/bin/whisper-server}"
WHISPER_MODEL="${DERECHO_WHISPER_MODEL:-$WHISPER_DIR/models/ggml-tiny.bin}"
WHISPER_THREADS="${DERECHO_WHISPER_THREADS:-4}"
WHISPER_URL="${DERECHO_WHISPER_SERVER:-}"
LIVE_STT="${DERECHO_LIVE_STT:-1}"
LIVE_WARNING=""

fail() {
  echo "Derecho could not start: $*" >&2
  exit 1
}

require_file() {
  [[ -f "$1" ]] || fail "Missing $1. Copy the complete code bundle to the Pi."
}

ready() {
  curl --fail --silent --max-time 2 "$1" >/dev/null 2>&1
}

wait_for_service() {
  local name="$1" url="$2" pid="$3" log="$4"
  echo "Waiting for $name..."
  for ((attempt=0; attempt<90; attempt++)); do
    if ! kill -0 "$pid" 2>/dev/null; then
      tail -n 30 "$log" >&2
      fail "$name exited. Full log: $log"
    fi
    if ready "$url"; then
      echo "$name ready."
      return
    fi
    sleep 1
  done
  tail -n 30 "$log" >&2
  fail "$name did not become ready. Full log: $log"
}

whisper_ready() {
  local page
  page="$(curl --fail --silent --max-time 2 http://127.0.0.1:8080/)" || return 1
  [[ "$page" == *"whisper"* || "$page" == *"Whisper"* ]]
}

start_live_whisper() {
  local log="$HOME/derecho-whisper.log"
  if whisper_ready; then
    echo "Local Whisper server is already running; reusing it."
    return
  fi
  if [[ ! -x "$WHISPER_SERVER_BIN" || ! -f "$WHISPER_MODEL" ]]; then
    local message="Whisper server executable or model is missing: $WHISPER_SERVER_BIN / $WHISPER_MODEL"
    echo "$message" > "$log"
    echo "$message" >&2
    return 1
  fi
  "$WHISPER_SERVER_BIN" -m "$WHISPER_MODEL" -t "$WHISPER_THREADS" \
    --host 127.0.0.1 --port 8080 > "$log" 2>&1 &
  local pid="$!"
  echo "Waiting for Whisper..."
  for ((attempt=0; attempt<90; attempt++)); do
    if ! kill -0 "$pid" 2>/dev/null; then
      tail -n 30 "$log" >&2
      return 1
    fi
    if whisper_ready; then
      echo "Whisper ready."
      return
    fi
    sleep 1
  done
  kill "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  tail -n 30 "$log" >&2
  return 1
}

for command in curl npm firefox arecord aplay; do
  command -v "$command" >/dev/null || fail "Required command not found: $command"
done
[[ -x "$GEMMA_BIN" ]] || fail "Gemma executable missing: $GEMMA_BIN"
[[ -x "$BACKEND_PYTHON" ]] || fail "Backend Python missing: $BACKEND_PYTHON"
for file in backend/derecho/api.py backend/derecho/languages.py \
  backend/derecho/asr/live_transcription.py backend/derecho/tts/piper_worker.py \
  frontend/package.json frontend/src/App.jsx frontend/src/style.css frontend/src/i18n.mjs; do
  require_file "$PROJECT_DIR/$file"
done
[[ -d "$PROJECT_DIR/frontend/node_modules" ]] || fail "Frontend dependencies are missing. Existing node_modules is required for offline startup."

# Diagnostic output only: never change device numbers or system volume here.
{
  echo "Microphone inventory:"
  arecord -l || true
  echo "Speaker inventory:"
  aplay -l || true
} > "$HOME/derecho-audio-devices.log" 2>&1

echo "Derecho project: $PROJECT_DIR"
echo "Audio inventory saved to $HOME/derecho-audio-devices.log"

if ready http://127.0.0.1:9379/v1/models; then
  echo "Gemma is already running; reusing it."
else
  (cd "$GEMMA_DIR" && exec "$GEMMA_BIN" serve --host 127.0.0.1 --port 9379) \
    > "$HOME/gemma.log" 2>&1 &
  wait_for_service Gemma http://127.0.0.1:9379/v1/models "$!" "$HOME/gemma.log"
fi

if [[ "$LIVE_STT" == "1" && -z "$WHISPER_URL" ]]; then
  if start_live_whisper; then
    WHISPER_URL="http://127.0.0.1:8080/inference"
  else
    LIVE_STT=0
    LIVE_WARNING="Live transcription unavailable; release to transcribe."
    echo "Warning: $LIVE_WARNING Using whisper-cli. Check ~/derecho-whisper.log and the Whisper installation." >&2
  fi
fi
if [[ -z "$WHISPER_URL" ]]; then
  LIVE_STT=0
fi
echo "Live transcription configured: $LIVE_STT"
echo "Configured Whisper model: $WHISPER_MODEL"

if ready http://127.0.0.1:8000/api/health; then
  if ! ready http://127.0.0.1:8000/api/languages; then
    fail "An older backend is still running. Restart the Pi once after installing the update, then run this script."
  fi
  status="$(curl --fail --silent --max-time 2 http://127.0.0.1:8000/api/record/status)" ||
    fail "Could not check recording configuration. Restart the backend after updating."
  status="${status//[[:space:]]/}"
  expected="false"
  [[ "$LIVE_STT" == "1" ]] && expected="true"
  [[ "$status" == *"\"live_enabled\":$expected"* ]] ||
    fail "The running backend has a different live-transcription setting. Restart the Pi once, then run this script."
  runtime="$(curl --fail --silent --max-time 2 http://127.0.0.1:8000/api/runtime)" ||
    fail "The backend predates runtime checks. Restart the backend after updating."
  runtime="${runtime//[[:space:]]/}"
  legal_expected="false"
  [[ "$DERECHO_LEGAL_EXTRACTIVE" == "1" ]] && legal_expected="true"
  [[ "$runtime" == *"\"legal_extractive\":$legal_expected"* ]] ||
    fail "The running backend uses a different Rights pipeline. Restart the backend to apply device settings."
  [[ "$runtime" == *"\"speaker_device\":\"$DERECHO_SPEAKER_DEVICE\""* ]] ||
    fail "The running backend uses a different speaker. Restart the backend to apply device settings."
  echo "Derecho API is already running; its runtime settings match."
else
  # Keep the existing Piper path and enable configured Whisper previews.
  (cd "$PROJECT_DIR" && exec env PYTHONPATH="$PROJECT_DIR/backend" \
    DERECHO_WHISPER_SERVER="$WHISPER_URL" DERECHO_LIVE_STT="$LIVE_STT" \
    DERECHO_LIVE_STT_WARNING="$LIVE_WARNING" DERECHO_PIPER_PERSISTENT="${DERECHO_PIPER_PERSISTENT:-1}" \
    "$BACKEND_PYTHON" -m uvicorn derecho.api:app --host 127.0.0.1 --port 8000) \
    > "$HOME/derecho-api.log" 2>&1 &
  wait_for_service "Derecho API" http://127.0.0.1:8000/api/health "$!" "$HOME/derecho-api.log"
fi

echo "Preparing Gemma and speech voices for the first conversation..."
if ! curl --fail --silent --show-error --max-time 240 -X POST \
  http://127.0.0.1:8000/api/warmup > "$HOME/derecho-warmup.log" 2>&1; then
  echo "Warning: Model warm-up failed. The first request may take longer. See ~/derecho-warmup.log." >&2
fi

if ready http://127.0.0.1:5173; then
  echo "Frontend is already running; reusing it."
else
  (cd "$PROJECT_DIR/frontend" && exec npm run dev -- --host 0.0.0.0 --strictPort) \
    > "$HOME/derecho-ui.log" 2>&1 &
  wait_for_service Frontend http://127.0.0.1:5173 "$!" "$HOME/derecho-ui.log"
fi

echo "Derecho ready. Opening the touchscreen UI."
DISPLAY="${DISPLAY:-:0}" firefox --kiosk http://127.0.0.1:5173
