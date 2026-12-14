import test from 'node:test';
import assert from 'node:assert/strict';
import { translationDirection } from '../src/translationDirection.mjs';

test('Take Turn reverses input/output without changing speaker language assignments', () => {
  assert.deepEqual(translationDirection('English','Spanish',1), {source:'English',target:'Spanish'});
  assert.deepEqual(translationDirection('English','Spanish',2), {source:'Spanish',target:'English'});
  assert.deepEqual(translationDirection('English','Spanish',1), {source:'English',target:'Spanish'});
});
test('changing the initial pair or swapping it uses the same direction mapping', () => {
  for (const [first,second] of [['Spanish','English'],['French','German'],['Portuguese','Spanish']]) {
    assert.deepEqual(translationDirection(first,second,1), {source:first,target:second});
    assert.deepEqual(translationDirection(first,second,2), {source:second,target:first});
  }
});
