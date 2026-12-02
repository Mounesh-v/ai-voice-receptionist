/*
 * Captures mic audio, downsamples to 16 kHz mono, applies adaptive
 * Voice Activity Detection (VAD) with pre-roll & hangover buffering,
 * and posts Int16 PCM frames to the main thread (default 1600 samples
 * = 100 ms = 3200 bytes) only when speech is detected.
 *
 * Non-speech background noise is gated out before hitting the WebSocket,
 * preventing noisy-room chatter and speaker bleed from triggering STT.
 */
class PCMDownsampler extends AudioWorkletProcessor {
  constructor(options) {
    super();

    const opts = options.processorOptions || {};

    this.targetRate = opts.targetRate || 16000;
    this.frameSize = opts.frameSamples || 1600;
    this.vadEnabled = opts.vadEnabled !== false;

    // `sampleRate` is the AudioContext's rate (e.g. 48000 or 44100).
    this.ratio = sampleRate / this.targetRate;

    this.buffer = new Int16Array(this.frameSize);
    this.bufferLen = 0;

    // Box-filter downsampling accumulators.
    this.acc = 0;
    this.accCount = 0;
    this.pos = 0;

    // Adaptive VAD state (calibrated per 100ms frame).
    this.noiseFloor = 0.008;
    this.minSpeechRms = opts.minSpeechRms || 0.012;
    this.speechMultiplier = opts.speechMultiplier || 2.4;
    this.aiSpeaking = false;

    // Pre-roll ring buffer (2 frames = 200ms) so word starts aren't clipped.
    this.preRollMax = 2;
    this.preRoll = [];

    // Hangover (6 frames = 600ms) so natural pauses mid-sentence stay open.
    this.hangoverFrames = 6;
    this.hangoverRemaining = 0;
    this.speechActive = false;

    this.port.onmessage = (event) => {
      const msg = event.data;
      if (msg && msg.type === "set_ai_speaking") {
        this.aiSpeaking = Boolean(msg.speaking);
      } else if (msg && msg.type === "set_vad_enabled") {
        this.vadEnabled = Boolean(msg.enabled);
      }
    };
  }

  _analyzeFrame(int16Frame) {
    let sumSq = 0;
    let zeroCrossings = 0;
    let prev = 0;

    for (let i = 0; i < int16Frame.length; i++) {
      const norm = int16Frame[i] / 32768;
      sumSq += norm * norm;
      if (i > 0 && ((norm >= 0 && prev < 0) || (norm < 0 && prev >= 0))) {
        zeroCrossings++;
      }
      prev = norm;
    }

    const rms = Math.sqrt(sumSq / int16Frame.length);
    const zcr = zeroCrossings / int16Frame.length;
    return { rms, zcr };
  }

  _emitFrame(int16Frame) {
    const out = int16Frame.slice(0).buffer;
    this.port.postMessage({ type: "pcm", buffer: out }, [out]);
  }

  _processCompletedFrame() {
    if (!this.vadEnabled) {
      this._emitFrame(this.buffer);
      return;
    }

    const { rms, zcr } = this._analyzeFrame(this.buffer);

    // Raise threshold slightly while AI is speaking to resist speaker bleed.
    const mult = this.aiSpeaking
      ? this.speechMultiplier * 1.45
      : this.speechMultiplier;
    const threshold = Math.max(this.minSpeechRms, this.noiseFloor * mult);

    // Speech typically has ZCR < 0.45; pure high-frequency hiss has higher ZCR.
    const isSpeechFrame = rms >= threshold && zcr < 0.48;

    if (isSpeechFrame) {
      if (!this.speechActive) {
        this.speechActive = true;
        // Flush pre-roll frames so the onset of the first word is preserved.
        for (const frame of this.preRoll) {
          this._emitFrame(frame);
        }
        this.preRoll = [];
        this.port.postMessage({
          type: "vad",
          active: true,
          rms,
          noiseFloor: this.noiseFloor,
        });
      }
      this.hangoverRemaining = this.hangoverFrames;
      this._emitFrame(this.buffer);
    } else if (this.hangoverRemaining > 0) {
      this.hangoverRemaining -= 1;
      this._emitFrame(this.buffer);
      if (this.hangoverRemaining === 0 && this.speechActive) {
        this.speechActive = false;
        this.port.postMessage({
          type: "vad",
          active: false,
          rms,
          noiseFloor: this.noiseFloor,
        });
      }
    } else {
      // Non-speech frame: slowly adapt noise floor & keep in pre-roll buffer.
      this.noiseFloor = this.noiseFloor * 0.95 + rms * 0.05;
      this.preRoll.push(this.buffer.slice(0));
      if (this.preRoll.length > this.preRollMax) {
        this.preRoll.shift();
      }
    }
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];

    if (!channel) {
      return true;
    }

    for (let i = 0; i < channel.length; i++) {
      this.acc += channel[i];
      this.accCount += 1;
      this.pos += 1;

      if (this.pos >= this.ratio) {
        this.pos -= this.ratio;

        const s = Math.max(-1, Math.min(1, this.acc / this.accCount));

        this.buffer[this.bufferLen++] = s < 0 ? s * 0x8000 : s * 0x7fff;

        this.acc = 0;
        this.accCount = 0;

        if (this.bufferLen === this.frameSize) {
          this._processCompletedFrame();
          this.bufferLen = 0;
        }
      }
    }

    return true;
  }
}

registerProcessor("pcm-downsampler", PCMDownsampler);
