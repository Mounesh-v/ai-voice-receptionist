/**
 * Client-side Silero VAD & audio capture configuration.
 * All thresholds are tunable from this single config object.
 */
export const VAD_CONFIG = {
  enableClientVad: true,
  // Balanced neural speech threshold (0..1): rejects fans, AC, and clicks
  // while capturing normal conversational speaking volume comfortably.
  positiveSpeechThreshold: 0.58,
  // Probability threshold (0..1) below which a frame is considered non-speech.
  negativeSpeechThreshold: 0.38,
  // Minimum consecutive speech frames (~96ms) to reject clicks/taps without dropping short replies.
  minSpeechFrames: 3,
  // Silence frames (~32ms each) before firing speech_end (~900ms) so natural
  // mid-sentence pauses or breaths do not split a caller's utterance.
  redemptionFrames: 28,
  // Audio frames prepended before speech_start (~256ms) so first syllable isn't clipped.
  preSpeechPadFrames: 8,
  // Minimum VAD-confirmed speech duration (ms) before triggering barge-in.
  minBargeInMs: 220,
  // Gentle normalized Int16 RMS loudness floor (0..1) so normal speech passes
  // effortlessly while quiet ambient room hum stays gated out.
  minRmsThreshold: 0.005,
  // Keep gate open briefly (ms) after speech so soft word endings aren't clipped.
  rmsHoldoverMs: 650,
};
