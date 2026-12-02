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

from config import (
    GOOGLE_APPLICATION_CREDENTIALS,
    GOOGLE_CLOUD_PROJECT,
    GOOGLE_STT_LOCATION,
    GOOGLE_STT_MODEL,
    SARVAM_API_KEY,
    SARVAM_STT_MODEL,
    STT_PROVIDER,
)
from services.stt_normalization import get_hospital_keyterms
from services.voice_languages import from_google_language, to_google_language


STT_SAMPLE_RATE = 16000

# Set True once to print raw Sarvam messages while debugging.
DEBUG_RAW = False

sarvam = None


def _get_sarvam_client() -> AsyncSarvamAI:
    global sarvam
    if sarvam is None:
        sarvam = AsyncSarvamAI(api_subscription_key=SARVAM_API_KEY)
    return sarvam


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
            keyterms = get_hospital_keyterms()
            connect_kwargs = dict(
                language_code=self.language_code,
                model=SARVAM_STT_MODEL,
                mode=self.mode,
                sample_rate=str(STT_SAMPLE_RATE),
                high_vad_sensitivity=True,   # snappier end-of-speech for conversation
                vad_signals=True,            # START_SPEECH / END_SPEECH events -> barge-in
            )
            if keyterms and "v4" in (SARVAM_STT_MODEL or ""):
                connect_kwargs["keyterms"] = json.dumps(keyterms)

            self._manager = _get_sarvam_client().speech_to_text_streaming.connect(**connect_kwargs)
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

            if text:
                if detected:
                    self.last_language = detected

                yield {
                    "type": "transcript",
                    "text": text,
                    "language": detected or self.last_language,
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


class GoogleSTT:
    """Google Cloud Streaming Speech-to-Text with the exact same async interface as SarvamSTT.

    Uses Speech V2 (``SpeechAsyncClient.streaming_recognize``) when ``GOOGLE_CLOUD_PROJECT``
    is configured (with automatic fallback from ``GOOGLE_STT_MODEL`` -> ``latest_long`` -> V1),
    emitting ``speech_start``, ``speech_end``, and normalized ``transcript`` events.
    """

    def __init__(
        self,
        language_code: str = "en-IN",
        mode: str = "transcribe",
        sample_rate: int = STT_SAMPLE_RATE,
        language: str | None = None,
    ):
        raw_lang = language or language_code or "en-IN"
        self.language_code = raw_lang
        self.mode = mode
        self.sample_rate = sample_rate
        self.google_language = to_google_language(raw_lang)
        self.last_language = (
            from_google_language(self.google_language) or "en-IN"
            if raw_lang != "unknown"
            else None
        )

        self._audio_queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._event_queue: asyncio.Queue[dict | None] = asyncio.Queue()
        self._runner_task: asyncio.Task | None = None
        self._closed = False
        self._connect_lock = asyncio.Lock()

    async def __aenter__(self):
        await self._connect()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def _connect(self) -> None:
        async with self._connect_lock:
            if self._runner_task is not None and not self._runner_task.done():
                return
            self._closed = False
            self._audio_queue = asyncio.Queue()
            self._event_queue = asyncio.Queue()
            self._runner_task = asyncio.create_task(self._run_stream())

    async def reconnect(self) -> None:
        await self.close()
        await self._connect()

    async def send_pcm(self, pcm: bytes) -> None:
        if not pcm or self._closed:
            return
        if self._runner_task is None or self._runner_task.done():
            await self._connect()
        await self._audio_queue.put(pcm)

    async def flush(self) -> None:
        """Signal end-of-utterance to finalize buffered audio cleanly."""
        if not self._closed:
            await self._audio_queue.put(None)

    async def events(self):
        while True:
            event = await self._event_queue.get()
            if event is None:
                return
            yield event

    async def _run_stream(self) -> None:
        try:
            if GOOGLE_CLOUD_PROJECT:
                try:
                    await self._run_v2_stream(GOOGLE_STT_MODEL)
                    return
                except Exception as v2_err:
                    if GOOGLE_STT_MODEL != "latest_long":
                        try:
                            await self._run_v2_stream("latest_long")
                            return
                        except Exception:
                            pass
                    print(f"[GoogleSTT V2] falling back to V1: {v2_err!r}")

            await self._run_v1_stream()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._event_queue.put({"type": "closed", "message": str(exc)})
        finally:
            await self._event_queue.put(None)

    async def _run_v2_stream(self, model_name: str) -> None:
        from google.api_core.client_options import ClientOptions
        from google.cloud.speech_v2 import SpeechAsyncClient
        from google.cloud.speech_v2.types import cloud_speech

        location = GOOGLE_STT_LOCATION or "global"
        client_opts = (
            ClientOptions(api_endpoint=f"{location}-speech.googleapis.com")
            if location != "global"
            else None
        )
        client = SpeechAsyncClient(client_options=client_opts)
        recognizer = f"projects/{GOOGLE_CLOUD_PROJECT}/locations/{location}/recognizers/_"

        keyterms = get_hospital_keyterms() or []
        recognition_config = cloud_speech.RecognitionConfig(
            explicit_decoding_config=cloud_speech.ExplicitDecodingConfig(
                encoding=cloud_speech.ExplicitDecodingConfig.AudioEncoding.LINEAR16,
                sample_rate_hertz=self.sample_rate,
                audio_channel_count=1,
            ),
            language_codes=[self.google_language],
            model=model_name,
            adaptation=(
                cloud_speech.SpeechAdaptation(
                    phrase_sets=[
                        cloud_speech.SpeechAdaptation.AdaptationPhraseSet(
                            inline_phrase_set=cloud_speech.PhraseSet(
                                phrases=[
                                    cloud_speech.PhraseSet.Phrase(value=term)
                                    for term in keyterms[:50]
                                ]
                            )
                        )
                    ]
                )
                if keyterms
                else None
            ),
        )
        streaming_config = cloud_speech.StreamingRecognitionConfig(
            config=recognition_config,
            streaming_features=cloud_speech.StreamingRecognitionFeatures(
                interim_results=True,
                enable_voice_activity_events=True,
            ),
        )

        async def _request_gen():
            yield cloud_speech.StreamingRecognizeRequest(
                recognizer=recognizer,
                streaming_config=streaming_config,
            )
            while True:
                chunk = await self._audio_queue.get()
                if chunk is None:
                    break
                yield cloud_speech.StreamingRecognizeRequest(audio=chunk)

        responses = await client.streaming_recognize(requests=_request_gen())
        async for response in responses:
            evt_type = getattr(response, "speech_event_type", None)
            evt_name = str(getattr(evt_type, "name", evt_type) or "").upper()
            if "SPEECH_ACTIVITY_BEGIN" in evt_name:
                await self._event_queue.put({"type": "speech_start"})
            elif "SPEECH_ACTIVITY_END" in evt_name:
                await self._event_queue.put({"type": "speech_end"})

            for result in getattr(response, "results", []) or []:
                if not getattr(result, "is_final", False):
                    continue
                alts = getattr(result, "alternatives", []) or []
                text = (alts[0].transcript if alts else "").strip()
                detected = from_google_language(
                    getattr(result, "language_code", None) or self.google_language
                )
                if text:
                    if detected:
                        self.last_language = detected
                    await self._event_queue.put({
                        "type": "transcript",
                        "text": text,
                        "language": detected or self.last_language,
                    })
                else:
                    await self._event_queue.put({
                        "type": "empty_transcript",
                        "language": detected or self.last_language,
                    })

    async def _run_v1_stream(self) -> None:
        from google.cloud import speech

        client = speech.SpeechAsyncClient()
        keyterms = get_hospital_keyterms() or []
        config = speech.RecognitionConfig(
            encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
            sample_rate_hertz=self.sample_rate,
            language_code=self.google_language,
            speech_contexts=(
                [speech.SpeechContext(phrases=keyterms[:50])] if keyterms else []
            ),
        )
        streaming_config = speech.StreamingRecognitionConfig(
            config=config,
            interim_results=True,
            enable_voice_activity_events=True,
        )

        async def _request_gen():
            yield speech.StreamingRecognizeRequest(streaming_config=streaming_config)
            while True:
                chunk = await self._audio_queue.get()
                if chunk is None:
                    break
                yield speech.StreamingRecognizeRequest(audio_content=chunk)

        responses = await client.streaming_recognize(requests=_request_gen())
        async for response in responses:
            evt_type = getattr(response, "speech_event_type", None)
            evt_name = str(getattr(evt_type, "name", evt_type) or "").upper()
            if "SPEECH_ACTIVITY_BEGIN" in evt_name:
                await self._event_queue.put({"type": "speech_start"})
            elif "SPEECH_ACTIVITY_END" in evt_name:
                await self._event_queue.put({"type": "speech_end"})

            for result in getattr(response, "results", []) or []:
                if not getattr(result, "is_final", False):
                    continue
                alts = getattr(result, "alternatives", []) or []
                text = (alts[0].transcript if alts else "").strip()
                detected = from_google_language(self.google_language)
                if text:
                    if detected:
                        self.last_language = detected
                    await self._event_queue.put({
                        "type": "transcript",
                        "text": text,
                        "language": detected or self.last_language,
                    })
                else:
                    await self._event_queue.put({
                        "type": "empty_transcript",
                        "language": detected or self.last_language,
                    })

    async def close(self):
        self._closed = True
        with contextlib.suppress(Exception):
            await self._audio_queue.put(None)
        if self._runner_task is not None and not self._runner_task.done():
            self._runner_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._runner_task
        self._runner_task = None
        with contextlib.suppress(Exception):
            await self._event_queue.put(None)


def create_stt_client(
    language_code: str = "unknown",
    mode: str = "codemix",
    sample_rate: int = STT_SAMPLE_RATE,
):
    """Factory returning GoogleSTT or SarvamSTT based on STT_PROVIDER."""
    if STT_PROVIDER == "google":
        try:
            import google.cloud.speech  # noqa: F401
            if GOOGLE_APPLICATION_CREDENTIALS or GOOGLE_CLOUD_PROJECT:
                return GoogleSTT(
                    language_code=language_code,
                    mode=mode,
                    sample_rate=sample_rate,
                )
        except Exception as exc:
            print(f"[STT] Google STT unavailable, falling back to SarvamSTT: {exc!r}")

    return SarvamSTT(language_code=language_code, mode=mode)