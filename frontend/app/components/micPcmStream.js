/*
 * Streams a mic MediaStream as 16 kHz mono PCM16 frames with:
 * - High-pass filter (85 Hz) to strip AC hum, fan rumble, and desk thumps
 * - Low-pass filter (7.5 kHz) to strip high-frequency hiss
 * - Adaptive VAD in the AudioWorklet so background noise isn't sent to STT
 *
 *   const stop = await startPcmStream(stream, (pcmArrayBuffer) => { ... }, {
 *     onVadChange: ({ active, rms, noiseFloor }) => { ... },
 *   });
 *   stop.setAiSpeaking(true);
 *   ...
 *   await stop();
 */
export async function startPcmStream(stream, onChunk, options = {}) {
  const ctx = new AudioContext();

  await ctx.audioWorklet.addModule("/pcm-worklet.js");

  const source = ctx.createMediaStreamSource(stream);

  // Band-limit mic audio to the human speech range (85 Hz - 7500 Hz).
  const highPass = ctx.createBiquadFilter();
  highPass.type = "highpass";
  highPass.frequency.value = 85;
  highPass.Q.value = 0.707;

  const lowPass = ctx.createBiquadFilter();
  lowPass.type = "lowpass";
  lowPass.frequency.value = 7500;
  lowPass.Q.value = 0.707;

  const node = new AudioWorkletNode(ctx, "pcm-downsampler", {
    processorOptions: {
      targetRate: 16000,
      frameSamples: 1600,
      vadEnabled: options.vadEnabled !== false,
    },
  });

  node.port.onmessage = (event) => {
    const data = event.data;
    if (data instanceof ArrayBuffer) {
      onChunk(data);
    } else if (data && data.type === "pcm") {
      onChunk(data.buffer);
    } else if (data && data.type === "vad" && options.onVadChange) {
      options.onVadChange(data);
    }
  };

  // Route through a muted gain so the mic is never played back.
  const mute = ctx.createGain();
  mute.gain.value = 0;

  source.connect(highPass);
  highPass.connect(lowPass);
  lowPass.connect(node);
  node.connect(mute);
  mute.connect(ctx.destination);

  if (ctx.state === "suspended") {
    await ctx.resume();
  }

  async function stop() {
    node.port.onmessage = null;

    try {
      source.disconnect();
      highPass.disconnect();
      lowPass.disconnect();
      node.disconnect();
      mute.disconnect();
    } catch {
      // Already disconnected.
    }

    await ctx.close().catch(() => {});
  }

  stop.setAiSpeaking = (speaking) => {
    try {
      node.port.postMessage({ type: "set_ai_speaking", speaking: Boolean(speaking) });
    } catch {
      // Worklet already closed.
    }
  };

  stop.setVadEnabled = (enabled) => {
    try {
      node.port.postMessage({ type: "set_vad_enabled", enabled: Boolean(enabled) });
    } catch {
      // Worklet already closed.
    }
  };

  return stop;
}
