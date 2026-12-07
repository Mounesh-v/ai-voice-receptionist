/**
 * Client-side Silero VAD & audio capture configuration.
 * All thresholds are tunable from this single config object.
 */
export const VAD_CONFIG = {
  enableClientVad: true,
  // Strict speech probability threshold (0..1) so fans, AC, keyboard clicks,
  // and distant room chatter are rejected before reaching STT.
  positiveSpeechThreshold: 0.72,
  // Probability threshold (0..1) below which a frame is considered non-speech.
  negativeSpeechThreshold: 0.50,
  // Minimum consecutive speech frames (~160ms) to reject clicks, taps, and brief noise.
  minSpeechFrames: 5,
  // Silence frames (~32ms each) before firing speech_end (~900ms) so natural
  // mid-sentence pauses or breaths do not split a caller's utterance.
  redemptionFrames: 28,
  // Audio frames prepended before speech_start (~256ms) so first syllable isn't clipped.
  preSpeechPadFrames: 8,
  // Minimum VAD-confirmed speech duration (ms) before triggering barge-in.
  minBargeInMs: 260,
  // Normalized Int16 RMS loudness floor (0..1) to block quiet/distant background noise.
  minRmsThreshold: 0.014,
  // Keep gate open briefly (ms) after loud speech so soft word endings aren't clipped.
  rmsHoldoverMs: 450,
};
