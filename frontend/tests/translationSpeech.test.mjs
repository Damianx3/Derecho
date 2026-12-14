import test from 'node:test';
import assert from 'node:assert/strict';
import { requestTranslationSpeech } from '../src/translationSpeech.mjs';

test('new turns request their own speech even when earlier audio exists', async () => {
  let cachedSpeech;
  const spoken = [];
  const api = async (path, body) => {
    if (path === 'translation/speak') cachedSpeech = body.speech_id;
    spoken.push(cachedSpeech);
    return { has_audio: true };
  };
  await requestTranslationSpeech(api, 'first-turn');
  await requestTranslationSpeech(api, 'second-turn');
  assert.deepEqual(spoken, ['first-turn', 'second-turn']);
});

test('explicit Replay reuses the latest completed audio', async () => {
  const calls = [];
  await requestTranslationSpeech(async (...args) => calls.push(args), 'latest-turn', true);
  assert.deepEqual(calls, [['audio/replay', {}]]);
});

test('Replay without completed audio requests the latest speech token', async () => {
  const calls = [];
  await requestTranslationSpeech(async (...args) => calls.push(args), 'latest-turn', false);
  assert.deepEqual(calls, [['translation/speak', { speech_id: 'latest-turn' }]]);
});
