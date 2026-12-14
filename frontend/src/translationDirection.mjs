// Keep the displayed direction and recording request on the same speaker mapping.
export function translationDirection(firstLanguage, secondLanguage, activeSpeaker) {
  return activeSpeaker === 1
    ? { source: firstLanguage, target: secondLanguage }
    : { source: secondLanguage, target: firstLanguage };
}
