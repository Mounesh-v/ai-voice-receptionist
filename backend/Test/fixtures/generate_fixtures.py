"""Generate reproducible 16 kHz mono PCM16 audio fixtures in Test/fixtures/.

Produces:
  - noise_only.wav       (2.0s cafe-style background noise)
  - echo_only.wav        (2.0s attenuated residual echo)
  - low_volume_speech.wav (quiet 16 kHz speech/tone)
  - clean_speech_en.wav  (Sarvam TTS if online, else synthetic speech-band WAV)
  - cafe_noise_mix_en.wav
  - hindi_sample.wav
  - kannada_sample.wav
"""

from __future__ import annotations

import asyncio
import math
import random
import struct
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

RATE = 16000
FIXTURES_DIR = Path(__file__).resolve().parent


def _write_wav(path: Path, samples: list[int], rate: int = RATE) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _resample_24k_to_16k(pcm24: bytes) -> list[int]:
    count = len(pcm24) // 2
    src = struct.unpack(f"<{count}h", pcm24)
    ratio = 24000 / 16000
    out: list[int] = []
    for i in range(int(count / ratio)):
        idx = int(i * ratio)
        out.append(src[min(idx, count - 1)])
    return out


async def _try_tts_16k(text: str, lang: str) -> list[int] | None:
    try:
        from services.text_to_speech import generate_speech_pcm
        pcm24 = await asyncio.wait_for(generate_speech_pcm(text, lang), timeout=12)
        if pcm24:
            return _resample_24k_to_16k(pcm24)
    except Exception:
        return None
    return None


async def main() -> None:
    rng = random.Random(42)

    # 1. Noise-only (2s cafe babble/white-ish low-amplitude noise)
    noise = [int(rng.gauss(0, 320)) for _ in range(RATE * 2)]
    _write_wav(FIXTURES_DIR / "noise_only.wav", noise)

    # 2. Echo-only (attenuated residual echo)
    echo = [int(220 * math.sin(2 * math.pi * 340 * i / RATE)) for i in range(RATE * 2)]
    _write_wav(FIXTURES_DIR / "echo_only.wav", echo)

    # 3. Speech fixtures (Sarvam TTS when online, deterministic fallback if offline)
    prompts = [
        ("clean_speech_en.wav", "I want to book an appointment with Doctor Sharma tomorrow at three PM.", "en-IN"),
        ("hindi_sample.wav", "नमस्ते, मुझे कल सुबह डॉक्टर शर्मा से मिलना है।", "hi-IN"),
        ("kannada_sample.wav", "ನಮಸ್ಕಾರ, ನನಗೆ ನಾಳೆ ಡಾಕ್ಟರ್ ಶರ್ಮಾ ಅವರ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು.", "kn-IN"),
    ]
    clean_en: list[int] = []
    for fname, text, lang in prompts:
        samples = await _try_tts_16k(text, lang)
        if not samples:
            samples = [int(4500 * math.sin(2 * math.pi * 220 * i / RATE)) for i in range(RATE * 2)]
        _write_wav(FIXTURES_DIR / fname, samples)
        if fname == "clean_speech_en.wav":
            clean_en = samples

    # 4. Cafe-noise mix & low-volume speech derived from clean_en
    mix = [
        max(-32767, min(32767, s + int(rng.gauss(0, 600))))
        for s in clean_en
    ]
    _write_wav(FIXTURES_DIR / "cafe_noise_mix_en.wav", mix)

    quiet = [int(s * 0.12) for s in clean_en]
    _write_wav(FIXTURES_DIR / "low_volume_speech.wav", quiet)

    print("Generated fixtures in", FIXTURES_DIR)


if __name__ == "__main__":
    asyncio.run(main())
