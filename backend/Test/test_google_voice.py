"""Verification script for Google Cloud TTS & STT across all 11 Indian languages.

Usage (from backend/ with GOOGLE_APPLICATION_CREDENTIALS / GOOGLE_CLOUD_PROJECT set):
    python Test/test_google_voice.py
"""

from __future__ import annotations

import asyncio
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from services.speech_to_text import GoogleSTT
from services.text_to_speech import GoogleStreamingSpeech
from services.voice_languages import (
    SUPPORTED_APP_LANGUAGES,
    from_google_language,
    to_google_language,
)

SAMPLE_PHRASES: dict[str, str] = {
    "en-IN": "Hello, welcome to City Care Hospital.",
    "hi-IN": "नमस्ते, सिटी केयर अस्पताल में आपका स्वागत है।",
    "bn-IN": "নমস্কার, সিটি কেয়ার হাসপাতালে আপনাকে স্বাগতম।",
    "ta-IN": "வணக்கம், சிட்டி கேர் மருத்துவமனைக்கு உங்களை வரவேற்கிறோம்.",
    "te-IN": "నమస్కారం, సిటీ కేర్ ఆసుపత్రికి స్వాగతం.",
    "kn-IN": "ನಮಸ್ಕಾರ, ಸಿಟಿ ಕೇರ್ ಆಸ್ಪತ್ರೆಗೆ ಸ್ವಾಗತ.",
    "ml-IN": "നമസ്കാരം, സിറ്റി കെയർ ആശുപത്രിയിലേക്ക് സ്വാഗതം.",
    "mr-IN": "नमस्कार, सिटी केअर हॉस्पिटलमध्ये आपले स्वागत आहे.",
    "gu-IN": "નમસ્તે, સિટી કેર હોસ્પિટલમાં આપનું સ્વાગત છે.",
    "pa-IN": "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ, ਸਿਟੀ ਕੇਅਰ ਹਸਪਤਾਲ ਵਿੱਚ ਤੁਹਾਡਾ ਸੁਆਗਤ ਹੈ।",
    "od-IN": "ନମସ୍କାର, ସିଟି କେୟାର ହସ୍ପିଟାଲକୁ ସ୍ୱାଗତ।",
}


def _downsample_24k_to_16k(pcm_24k: bytes) -> bytes:
    """Linearly resample 24 kHz mono PCM16 to 16 kHz mono PCM16 (2:3 ratio)."""
    sample_count = len(pcm_24k) // 2
    if sample_count < 3:
        return pcm_24k
    samples = struct.unpack(f"<{sample_count}h", pcm_24k[: sample_count * 2])
    out = []
    # Every 3 input samples -> 2 output samples
    for i in range(0, sample_count - 2, 3):
        out.append(samples[i])
        out.append((samples[i + 1] + samples[i + 2]) // 2)
    return struct.pack(f"<{len(out)}h", *out)


async def test_language_mappings() -> None:
    assert to_google_language("od-IN") == "or-IN"
    assert from_google_language("or-IN") == "od-IN"
    for lang in SUPPORTED_APP_LANGUAGES:
        g_code = to_google_language(lang)
        assert from_google_language(g_code) == lang
    print(f"[PASS] All {len(SUPPORTED_APP_LANGUAGES)} language mappings verified.")


async def test_google_tts_and_stt() -> None:
    tts = GoogleStreamingSpeech()
    try:
        for lang in SUPPORTED_APP_LANGUAGES:
            phrase = SAMPLE_PHRASES[lang]
            chunks: list[bytes] = []

            async def collect(chunk: bytes, _chunks=chunks) -> None:
                _chunks.append(chunk)

            await tts.speak(phrase, collect, language_code=lang)
            pcm_24k = b"".join(chunks)
            assert len(pcm_24k) > 0, f"Empty TTS PCM for {lang}"
            assert pcm_24k[:4] != b"RIFF", f"WAV header was not stripped for {lang}"

            pcm_16k = _downsample_24k_to_16k(pcm_24k)
            transcript = ""
            async with GoogleSTT(language_code=lang) as stt:
                frame_bytes = 3200  # 100 ms @ 16 kHz mono PCM16
                for off in range(0, len(pcm_16k), frame_bytes):
                    await stt.send_pcm(pcm_16k[off : off + frame_bytes])
                await stt.flush()

                async for ev in stt.events():
                    if ev["type"] == "transcript":
                        assert ev["language"] == lang, f"Expected {lang}, got {ev['language']}"
                        transcript = f"{transcript} {ev['text']}".strip()
                    elif ev["type"] == "closed":
                        break

            print(f"[PASS] {lang} -> TTS {len(pcm_24k)}B | STT: {transcript!r}")
    finally:
        await tts.close()


async def main() -> None:
    await test_language_mappings()
    if not (os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or os.getenv("GOOGLE_CLOUD_PROJECT")):
        print("[SKIP] Live Google Cloud TTS/STT round-trip skipped (no GCP credentials configured).")
        return
    await test_google_tts_and_stt()


if __name__ == "__main__":
    asyncio.run(main())
