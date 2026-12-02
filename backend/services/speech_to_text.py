"""
Streaming speech-to-text providers (Deepgram Nova-2 & Sarvam AI).

Audio in: raw 16 kHz mono PCM16 (little-endian) frames from the browser.
Events out, normalised so api/voice.py does not depend on provider shapes:

    {"type": "speech_start"}
    {"type": "speech_end"}
    {"type": "transcript", "text": "...", "language": "en-IN" | None, "confidence": float | None}
    {"type": "error", "message": "..."}
    {"type": "closed", "message": "..."}
"""

import asyncio
import base64
import contextlib
import json
import struct
from urllib.parse import urlencode

import websockets
from sarvamai import AsyncSarvamAI

from config import (
    DEEPGRAM_API_KEY,
    DEEPGRAM_STT_MODEL,
    SARVAM_API_KEY,
    SARVAM_STT_MODEL,
    SARVAM_VAD_HIGH_SENSITIVITY,
    STT_PROVIDER,
)
from database.mongodb import get_db

STT_SAMPLE_RATE = 16000

# Set True once to print raw provider messages while debugging.
DEBUG_RAW = False

_DEFAULT_KEYTERMS = [
    "appointment:2",
    "reschedule:2",
    "cancel:2",
    "City Care Hospital:2",
    "General Physician:2",
    "Cardiology:2",
    "Dermatology:2",
    "Pediatrics:2",
    "Orthopedics:2",
    "Neurology:2",
]


def _get_hospital_keywords() -> list[str]:
    """Build custom vocabulary boost list from core hospital terms + seeded doctors."""
    keywords = list(_DEFAULT_KEYTERMS)
    try:
        db = get_db()
        if db is not None:
            for doc in db["doctors"].find({"available": True}, {"name": 1}).limit(25):
                name = (doc.get("name") or "").strip()
                if name:
                    clean = name.replace("Dr.", "").strip()
                    if clean:
                        keywords.append(f"{clean}:2")
    except Exception:
        pass
    return keywords


def _is_real_key(val: str | None, placeholder_prefix: str) -> bool:
    if not val:
        return False
    cleaned = val.strip()
    return bool(cleaned) and not cleaned.startswith(placeholder_prefix)


def pcm_to_wav(pcm: bytes, rate: int = STT_SAMPLE_RATE) -> bytes:
    """Wrap raw PCM16 mono in a 44-byte WAV header
    (the Sarvam SDK sends audio with encoding="audio/wav")."""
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

        self._client = None
        self._manager = None
        self._ws = None

    async def __aenter__(self):
        if not _is_real_key(SARVAM_API_KEY, "your_sarvam"):
            raise RuntimeError("SARVAM_API_KEY is not configured in .env")

        self._client = AsyncSarvamAI(api_subscription_key=SARVAM_API_KEY)
        self._manager = self._client.speech_to_text_streaming.connect(
            model=SARVAM_STT_MODEL,
            mode=self.mode,
            language_code=self.language_code,
            sample_rate=STT_SAMPLE_RATE,
            high_vad_sensitivity=SARVAM_VAD_HIGH_SENSITIVITY,
            vad_signals=True,            # START_SPEECH / END_SPEECH events -> barge-in
        )

        self._ws = await self._manager.__aenter__()

        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def send_pcm(self, pcm: bytes) -> None:
        if not pcm or self._ws is None:
            return

        await self._ws.transcribe(
            audio=base64.b64encode(pcm_to_wav(pcm)).decode("ascii"),
            encoding="audio/wav",
            sample_rate=STT_SAMPLE_RATE,   # must match the connect() sample_rate
        )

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

            if text:
                detected = getattr(data, "language_code", None)
                confidence = getattr(data, "confidence", None)

                if detected:
                    self.last_language = detected

                yield {
                    "type": "transcript",
                    "text": text,
                    "language": detected or self.last_language,
                    "confidence": float(confidence) if confidence is not None else None,
                }

        elif kind == "error":
            yield {
                "type": "error",
                "message": str(getattr(data, "error", None) or data),
            }

    async def close(self):
        manager = self._manager

        self._ws = None
        self._manager = None
        self._client = None

        if manager is not None:
            with contextlib.suppress(Exception):
                await manager.__aexit__(None, None, None)


class DeepgramSTT:
    """
    Deepgram Nova-2 streaming STT with custom hospital keyterm boosting
    and confidence score extraction.
    """

    def __init__(self, language_code: str = "en-IN"):
        self.language_code = language_code
        self.last_language = language_code
        self._ws = None
        self._buffer: list[str] = []
        self._confidences: list[float] = []

    async def __aenter__(self):
        if not _is_real_key(DEEPGRAM_API_KEY, "your_deepgram"):
            raise RuntimeError("DEEPGRAM_API_KEY is not configured in .env")

        # Map BCP-47 (e.g. "en-IN", "hi-IN") to Deepgram language code.
        dg_lang = self.language_code if self.language_code != "unknown" else "en-IN"
        params: list[tuple[str, str]] = [
            ("model", DEEPGRAM_STT_MODEL),
            ("language", dg_lang),
            ("encoding", "linear16"),
            ("sample_rate", str(STT_SAMPLE_RATE)),
            ("channels", "1"),
            ("punctuate", "true"),
            ("smart_format", "true"),
            ("interim_results", "true"),
            ("vad_events", "true"),
            ("endpointing", "350"),
            ("utterance_end_ms", "1000"),
        ]
        for kw in _get_hospital_keywords():
            params.append(("keywords", kw))

        url = f"wss://api.deepgram.com/v1/listen?{urlencode(params)}"
        self._ws = await websockets.connect(
            url,
            additional_headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"},
            ping_interval=10,
            ping_timeout=10,
        )
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def send_pcm(self, pcm: bytes) -> None:
        if not pcm or self._ws is None:
            return
        await self._ws.send(pcm)

    async def events(self):
        while self._ws is not None:
            try:
                raw = await self._ws.recv()
            except Exception as exc:
                yield {"type": "closed", "message": str(exc)}
                return

            if DEBUG_RAW:
                print("DEEPGRAM STT RAW:", raw)

            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = data.get("type")

            if msg_type == "SpeechStarted":
                yield {"type": "speech_start"}
                continue

            if msg_type == "UtteranceEnd":
                if self._buffer:
                    full_text = " ".join(self._buffer).strip()
                    avg_conf = (
                        sum(self._confidences) / len(self._confidences)
                        if self._confidences
                        else None
                    )
                    self._buffer.clear()
                    self._confidences.clear()
                    if full_text:
                        yield {"type": "speech_end"}
                        yield {
                            "type": "transcript",
                            "text": full_text,
                            "language": self.language_code,
                            "confidence": avg_conf,
                        }
                continue

            if msg_type == "Results":
                channel = data.get("channel") or {}
                alts = channel.get("alternatives") or []
                if not alts:
                    continue

                alt = alts[0]
                text = (alt.get("transcript") or "").strip()
                conf = alt.get("confidence")
                is_final = bool(data.get("is_final"))
                speech_final = bool(data.get("speech_final"))

                if not is_final:
                    continue

                if text:
                    self._buffer.append(text)
                    if conf is not None:
                        self._confidences.append(float(conf))

                if speech_final and self._buffer:
                    full_text = " ".join(self._buffer).strip()
                    avg_conf = (
                        sum(self._confidences) / len(self._confidences)
                        if self._confidences
                        else None
                    )
                    self._buffer.clear()
                    self._confidences.clear()
                    if full_text:
                        yield {"type": "speech_end"}
                        yield {
                            "type": "transcript",
                            "text": full_text,
                            "language": self.language_code,
                            "confidence": avg_conf,
                        }

            elif msg_type == "Error":
                yield {
                    "type": "error",
                    "message": data.get("message") or str(data),
                }

    async def close(self):
        ws = self._ws
        self._ws = None
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.send(json.dumps({"type": "CloseStream"}))
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ws.close(), timeout=2.0)


def create_stt(language_code: str = "en-IN"):
    """
    Select the best available streaming STT provider:
    - If STT_PROVIDER == 'deepgram': use DeepgramSTT (Nova-2 + keyterms)
    - If STT_PROVIDER == 'sarvam': use SarvamSTT
    - If STT_PROVIDER == 'auto':
        use SarvamSTT when SARVAM_API_KEY is configured and language != 'en-IN'
        (or DEEPGRAM_API_KEY is missing); otherwise use DeepgramSTT.
    """
    has_dg = _is_real_key(DEEPGRAM_API_KEY, "your_deepgram")
    has_sarvam = _is_real_key(SARVAM_API_KEY, "your_sarvam")

    if STT_PROVIDER == "deepgram":
        return DeepgramSTT(language_code=language_code)
    if STT_PROVIDER == "sarvam":
        return SarvamSTT(language_code=language_code)

    if has_sarvam and (language_code != "en-IN" or not has_dg):
        return SarvamSTT(language_code=language_code)
    if has_dg:
        return DeepgramSTT(language_code=language_code)
    return SarvamSTT(language_code=language_code)
