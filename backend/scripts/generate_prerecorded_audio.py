"""One-time script to generate pre-recorded 24kHz PCM16 clips via Sarvam TTS.

Run manually from backend/ once Sarvam credits are available:
    python scripts/generate_prerecorded_audio.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.prerecorded_audio import AUDIO_DIR, PRERECORDED_MANIFEST, total_manifest_characters
from services.text_to_speech import generate_speech_pcm


async def main() -> None:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    total_chars = total_manifest_characters()
    print(f"Generating {sum(len(v) for v in PRERECORDED_MANIFEST.values())} clips ({total_chars} total chars) into {AUDIO_DIR}")

    for key, langs in PRERECORDED_MANIFEST.items():
        for lang, text in langs.items():
            out_path = AUDIO_DIR / f"{key}_{lang}.pcm"
            pcm = await generate_speech_pcm(text, language_code=lang)
            out_path.write_bytes(pcm)
            print(f"  wrote {out_path.name} ({len(pcm)} bytes, {len(text)} chars)")

    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
