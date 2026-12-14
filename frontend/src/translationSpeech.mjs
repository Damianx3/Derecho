// Only an explicit Replay action may reuse cached audio from the backend.
export function requestTranslationSpeech(api, speechId, replay = false) {
  return replay
    ? api('audio/replay', {})
    : api('translation/speak', { speech_id: speechId });
}
