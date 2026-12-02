/**
 * Client-side Silero VAD & audio capture configuration.
 * All thresholds are tunable from this single config object.
 */
export const VAD_CONFIG = {
  enableClientVad: true,
  // Probability threshold (0..1) above which a 32ms frame is considered speech.
  positiveSpeechThreshold: 0.55,
  // Probability threshold (0..1) below which a frame is considered non-speech.
  negativeSpeechThreshold: 0.38,
  // Minimum consecutive speech frames to reject clicks/short noise.
  minSpeechFrames: 3,
  // Silence frames (~32ms each) before firing speech_end (~384ms).
  redemptionFrames: 12,
  // Audio frames prepended before speech_start (~192ms) so first syllable isn't clipped.
  preSpeechPadFrames: 6,
  // Minimum VAD-confirmed speech duration (ms) before triggering barge-in.
  minBargeInMs: 180,
};
