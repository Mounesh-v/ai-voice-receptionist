"""
Sarvam streaming speech-to-text.

Replaces the old faster-whisper stub. Audio in: raw 16 kHz mono PCM16
(little-endian) frames from the browser. Events out, normalised so
api/voice.py does not depend on Sarvam's message shapes:

    {"type": "speech_start"}
    {"type": "speech_end"}
    {"type": "transcript", "text": "...", "language": "hi-IN" | None}
    {"type": "error", "message": "..."}
    {"type": "closed", "message": "..."}

Usage in api/voice.py:

    async with SarvamSTT() as stt:
        # mic task
        async for pcm in websocket.iter_bytes():
            await stt.send_pcm(pcm)

        # event task
        async for event in stt.events():
            ...

Note: the generally available endpoint returns the transcript after the
speaker pauses (no word-by-word partials).
"""

import asyncio
import base64
import contextlib
import json
import struct

from sarvamai import AsyncSarvamAI

from config import SARVAM_API_KEY, SARVAM_STT_MODEL
from services.stt_normalization import (
    get_cached_doctors,
    get_hospital_keyterms,
    refresh_hospital_keyterms,
)


STT_SAMPLE_RATE = 16000

# Set True once to print raw Sarvam messages while debugging.
DEBUG_RAW = False

sarvam = AsyncSarvamAI(api_subscription_key=SARVAM_API_KEY)


def pcm_to_wav(pcm: bytes, rate: int = STT_SAMPLE_RATE) -> bytes:
    """Wrap raw PCM16 mono in a 44-byte WAV header
    (the SDK sends audio with encoding="audio/wav")."""
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(pcm))
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
        + b"data"
        + struct.pack("<I", len(pcm))
        + pcm
    )


class SarvamSTT:
    def __init__(
        self,
        language_code: str = "unknown",   # "unknown" = auto-detect; else e.g. "hi-IN"
        mode: str = "codemix",            # "transcribe" | "codemix" | "translit" ...
    ):
        self.language_code = language_code
        self.mode = mode

        # Sarvam reports language_code as null while detection is still in
        # progress, so remember the last real value for the TTS voice.
        self.last_language = None if language_code == "unknown" else language_code

        self._manager = None
        self._ws = None
        self._connect_lock = asyncio.Lock()

    async def __aenter__(self):
        await self._connect()
        return self

    async def _connect(self) -> None:
        async with self._connect_lock:
            if self._ws is not None:
                return
            if not get_cached_doctors():
                refresh_hospital_keyterms()
            keyterms = get_hospital_keyterms()
            connect_kwargs = dict(
                language_code=self.language_code,
                model=SARVAM_STT_MODEL,
                mode=self.mode,
                sample_rate=str(STT_SAMPLE_RATE),
                high_vad_sensitivity="false",  # tolerate natural mid-sentence pauses without splitting
                positive_speech_threshold="0.72",
                negative_speech_threshold="0.50",
                min_speech_frames="5",
                vad_signals="true",            # START_SPEECH / END_SPEECH events -> barge-in
                flush_signal="true",           # enable client VAD speech_end -> stt.flush()
            )
            if keyterms and "v4" in (SARVAM_STT_MODEL or ""):
                connect_kwargs["keyterms"] = json.dumps(keyterms)

            self._manager = sarvam.speech_to_text_streaming.connect(**connect_kwargs)
            self._ws = await self._manager.__aenter__()

    async def reconnect(self) -> None:
        """Close any dead socket and open a fresh Sarvam STT stream."""
        await self.close()
        await self._connect()

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def send_pcm(self, pcm: bytes) -> None:
        if not pcm:
            return
        if self._ws is None:
            await self._connect()
        if self._ws is None:
            return

        try:
            await self._ws.transcribe(
                audio=base64.b64encode(pcm_to_wav(pcm)).decode("ascii"),
                encoding="audio/wav",
                sample_rate=STT_SAMPLE_RATE,   # must match the connect() sample_rate
            )
        except Exception:
            await self.reconnect()
            if self._ws is not None:
                await self._ws.transcribe(
                    audio=base64.b64encode(pcm_to_wav(pcm)).decode("ascii"),
                    encoding="audio/wav",
                    sample_rate=STT_SAMPLE_RATE,
                )

    async def flush(self) -> None:
        """Signal Sarvam STT to finalize any buffered audio immediately."""
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.flush()

    async def events(self):
        """Async generator of normalised events (see module docstring)."""
        while self._ws is not None:
            try:
                message = await self._ws.recv()

            except Exception as exc:
                yield {"type": "closed", "message": str(exc)}
                return

            if DEBUG_RAW:
                print("SARVAM STT RAW:", repr(message))

            for event in self._normalise(message):
                yield event

    def _normalise(self, message):
        kind = getattr(message, "type", None)
        data = getattr(message, "data", None)

        if kind == "events":
            signal = str(getattr(data, "signal_type", "")).upper()

            if signal == "START_SPEECH":
                yield {"type": "speech_start"}
            elif signal == "END_SPEECH":
                yield {"type": "speech_end"}

        elif kind == "data":
            text = (getattr(data, "transcript", "") or "").strip()
            detected = getattr(data, "language_code", None)
            lang_prob = getattr(data, "language_probability", None)

            if text:
                if detected:
                    self.last_language = detected

                yield {
                    "type": "transcript",
                    "text": text,
                    "language": detected or self.last_language,
                    "language_probability": lang_prob,
                }
            else:
                yield {"type": "empty_transcript", "language": detected or self.last_language}

        elif kind == "error":
            yield {
                "type": "error",
                "message": str(getattr(data, "error", None) or data),
            }

    async def close(self):
        manager = self._manager

        self._ws = None
        self._manager = None

        if manager is not None:
            with contextlib.suppress(Exception):
                await manager.__aexit__(None, None, None)