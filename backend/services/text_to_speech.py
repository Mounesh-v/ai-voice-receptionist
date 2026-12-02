import asyncio
import base64
import contextlib
import io
import re
import wave

from sarvamai import AsyncSarvamAI, AudioOutput, EventResponse

from config import (
    GOOGLE_APPLICATION_CREDENTIALS,
    GOOGLE_CLOUD_PROJECT,
    GOOGLE_TTS_VOICE_TIER,
    SARVAM_API_KEY,
    SARVAM_TTS_MODEL,
    SARVAM_TTS_SPEAKER,
    TTS_PROVIDER,
)
from services.voice_languages import (
    get_google_tts_voice_candidates,
    to_google_language,
)


# Output rate requested from Sarvam. Must match TTS_SAMPLE_RATE in
# VoiceRecorder.jsx, otherwise playback is pitch/speed shifted.
SAMPLE_RATE = 24000

DEFAULT_LANGUAGE = "en-IN"

# Sarvam sends a "final" event after flush (send_completion_event=True).
# The timeout only protects against a silent/stuck socket.
FLUSH_TIMEOUT = 20

# Sarvam recommends < 500 chars per convert() call for streaming.
MAX_CONVERT_CHARS = 450

sarvam = None


def _get_sarvam_client() -> AsyncSarvamAI:
    global sarvam
    if sarvam is None:
        sarvam = AsyncSarvamAI(api_subscription_key=SARVAM_API_KEY)
    return sarvam

# Sentence ends for English and Indic scripts (danda, double danda).
_SENTENCE_END = re.compile(r"(?<=[.!?\u0964\u0965])\s+")


def _split_text(text: str) -> list[str]:
    """Short convert() calls give low first-audio latency, and a barge-in
    throws away less already-generated audio."""
    pieces = []

    for sentence in _SENTENCE_END.split(text.strip()):
        sentence = sentence.strip()

        while len(sentence) > MAX_CONVERT_CHARS:
            cut = sentence.rfind(" ", 0, MAX_CONVERT_CHARS)
            cut = cut if cut > 0 else MAX_CONVERT_CHARS

            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()

        if sentence:
            pieces.append(sentence)

    return pieces


def _strip_wav_header(chunk: bytes) -> bytes:
    # Defensive: if a chunk carries a WAV header, drop it so only raw
    # PCM reaches the browser player.
    if chunk[:4] == b"RIFF" and len(chunk) > 44:
        return chunk[44:]

    return chunk


class StreamingSpeech:
    """
    One Sarvam TTS WebSocket kept alive between turns.

    Sarvam has no in-band cancel. On barge-in, cancel the task running
    speak() (it closes the socket itself) or call close(). The next
    speak() transparently opens a fresh socket.

    Voice and language are fixed per connection, so a language change
    reconnects automatically.
    """

    def __init__(self, language_code: str = DEFAULT_LANGUAGE):
        self.language_code = language_code

        self._manager = None
        self._connection = None
        self._connected_language = None
        # Serializes warmup() vs speak() so both cannot open at once.
        self._open_lock = asyncio.Lock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def _open(self, language_code: str):
        self._manager = _get_sarvam_client().text_to_speech_streaming.connect(
            model=SARVAM_TTS_MODEL,
            send_completion_event=True,
        )

        self._connection = await self._manager.__aenter__()

        try:
            # configure() must be the first message after connecting.
            # If output_audio_codec is omitted Sarvam streams MP3, which the
            # browser's raw-PCM player cannot play.
            await self._connection.configure(
                target_language_code=language_code,
                speaker=SARVAM_TTS_SPEAKER,
                output_audio_codec="linear16",
                speech_sample_rate=SAMPLE_RATE,
            )

        except Exception:
            await self.close()
            raise

        self._connected_language = language_code

    async def _ensure_open(self, language_code: str):
        async with self._open_lock:
            if (
                self._connection is not None
                and self._connected_language != language_code
            ):
                await self.close()

            if self._connection is None:
                await self._open(language_code)

    async def warmup(self, language_code: str | None = None) -> None:
        """Pre-open the TTS socket so the first reply does not pay
        connect + configure on the critical path."""
        await self._ensure_open(
            language_code or self.language_code or DEFAULT_LANGUAGE
        )

    async def _reset(self):
        await self.close()

    async def speak(
        self,
        text: str,
        on_chunk,
        language_code: str | None = None,
    ) -> None:
        """
        Stream `text` to Sarvam and forward every PCM chunk.

        on_chunk: async callable receiving raw linear16 bytes @ 24kHz.
        language_code: BCP-47 code such as "hi-IN", "ta-IN", "en-IN".
        """
        language = language_code or self.language_code or DEFAULT_LANGUAGE

        forwarded = False

        async def guarded(chunk: bytes):
            nonlocal forwarded
            forwarded = True
            await on_chunk(chunk)

        try:
            await self._stream(text, guarded, language)
            return

        except asyncio.CancelledError:
            # Barge-in. Un-played audio is still queued on the socket,
            # so drop it or it would leak into the next turn.
            with contextlib.suppress(Exception):
                await asyncio.shield(self._reset())

            raise

        except Exception as exc:
            print(f"TTS error: {exc!r}")

            # Always drop the broken socket so the next
            # turn starts from a clean connection.
            await self._reset()

            # Only retry when nothing reached the browser yet,
            # so the listener never hears a chunk twice.
            if forwarded:
                raise

        await self._stream(text, guarded, language)

    async def speak_chunk(
        self,
        text: str,
        on_chunk,
        language_code: str | None = None,
    ) -> None:
        """Stream a single pre-segmented sentence/clause over the open TTS socket."""
        clean = (text or "").strip()
        if not clean:
            return
        language = language_code or self.language_code or DEFAULT_LANGUAGE

        cached = get_cached_phrase_pcm(clean, language)
        if cached:
            await on_chunk(cached)
            return

        forwarded = False

        async def guarded(chunk: bytes):
            nonlocal forwarded
            forwarded = True
            await on_chunk(chunk)

        try:
            await self._stream_pieces([clean], guarded, language)
            return
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await asyncio.shield(self._reset())
            raise
        except Exception as exc:
            print(f"TTS chunk error: {exc!r}")
            await self._reset()
            if forwarded:
                raise

        await self._stream_pieces([clean], guarded, language)

    async def _stream(self, text: str, on_chunk, language: str) -> None:
        pieces = _split_text(text)
        await self._stream_pieces(pieces, on_chunk, language)

    async def _stream_pieces(self, pieces: list[str], on_chunk, language: str) -> None:
        # Nothing to say: never flush an empty buffer, it would just
        # sit until the timeout.
        if not pieces:
            return

        await self._ensure_open(language)

        connection = self._connection

        for piece in pieces:
            await connection.convert(piece)

        await connection.flush()

        while True:
            try:
                message = await asyncio.wait_for(
                    connection.recv(),
                    timeout=FLUSH_TIMEOUT,
                )

            except asyncio.TimeoutError:
                print("TTS: no completion event received, resetting socket")

                # Late audio from this turn would otherwise
                # bleed into the next one.
                await self._reset()
                return

            if isinstance(message, AudioOutput):
                pcm = _strip_wav_header(base64.b64decode(message.data.audio))

                if pcm:
                    await on_chunk(pcm)

                continue

            if isinstance(message, EventResponse):
                if getattr(message.data, "event_type", None) == "final":
                    return

                continue

            if getattr(message, "type", None) == "error":
                # Surface Sarvam errors now instead of waiting for the timeout.
                raise RuntimeError(
                    f"Sarvam TTS error: {getattr(message, 'data', message)}"
                )

            # Anything else (pings etc.): nothing to play.

    async def close(self):
        manager = self._manager

        self._connection = None
        self._manager = None
        self._connected_language = None

        if manager is not None:
            with contextlib.suppress(Exception):
                await manager.__aexit__(None, None, None)


class GoogleStreamingSpeech:
    """Google Cloud Text-to-Speech client matching the StreamingSpeech interface.

    Synthesizes sentence-split text into raw 24 kHz mono linear16 PCM bytes
    (with any 44-byte WAV header stripped) for seamless browser playback.
    """

    def __init__(self, language_code: str = DEFAULT_LANGUAGE):
        self.language_code = language_code
        self._client = None
        self._client_lock = asyncio.Lock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def _get_client(self):
        async with self._client_lock:
            if self._client is None:
                from google.cloud import texttospeech
                self._client = texttospeech.TextToSpeechAsyncClient()
            return self._client

    async def warmup(self, language_code: str | None = None) -> None:
        await self._get_client()

    async def _synthesize_piece(self, piece: str, language_code: str) -> bytes:
        from google.cloud import texttospeech

        client = await self._get_client()
        candidates = get_google_tts_voice_candidates(
            language_code,
            preferred_tier=GOOGLE_TTS_VOICE_TIER,
        )
        audio_config = texttospeech.AudioConfig(
            audio_encoding=texttospeech.AudioEncoding.LINEAR16,
            sample_rate_hertz=SAMPLE_RATE,
        )
        synthesis_input = texttospeech.SynthesisInput(text=piece)

        last_err: Exception | None = None
        for g_lang, voice_name in candidates:
            try:
                voice_params = texttospeech.VoiceSelectionParams(
                    language_code=g_lang,
                    name=voice_name,
                )
                response = await client.synthesize_speech(
                    input=synthesis_input,
                    voice=voice_params,
                    audio_config=audio_config,
                )
                pcm = _strip_wav_header(response.audio_content or b"")
                if pcm:
                    return pcm
            except Exception as exc:
                last_err = exc
                continue

        # Final fallback: let Google pick default voice for the normalized language code.
        try:
            g_lang = to_google_language(language_code)
            response = await client.synthesize_speech(
                input=synthesis_input,
                voice=texttospeech.VoiceSelectionParams(language_code=g_lang),
                audio_config=audio_config,
            )
            return _strip_wav_header(response.audio_content or b"")
        except Exception as exc:
            if last_err is not None:
                raise last_err from exc
            raise

    async def speak(
        self,
        text: str,
        on_chunk,
        language_code: str | None = None,
    ) -> None:
        language = language_code or self.language_code or DEFAULT_LANGUAGE
        for piece in _split_text(text):
            pcm = await self._synthesize_piece(piece, language)
            if pcm:
                await on_chunk(pcm)

    async def speak_chunk(
        self,
        text: str,
        on_chunk,
        language_code: str | None = None,
    ) -> None:
        clean = (text or "").strip()
        if not clean:
            return
        language = language_code or self.language_code or DEFAULT_LANGUAGE

        cached = get_cached_phrase_pcm(clean, language)
        if cached:
            await on_chunk(cached)
            return

        pcm = await self._synthesize_piece(clean, language)
        if pcm:
            await on_chunk(pcm)

    async def close(self):
        client = self._client
        self._client = None
        if client is not None:
            transport = getattr(client, "transport", None)
            if transport is not None and hasattr(transport, "close"):
                with contextlib.suppress(Exception):
                    await transport.close()


def create_tts_client(language_code: str = DEFAULT_LANGUAGE):
    """Factory returning GoogleStreamingSpeech or StreamingSpeech based on TTS_PROVIDER."""
    if TTS_PROVIDER == "google":
        try:
            import google.cloud.texttospeech  # noqa: F401
            if GOOGLE_APPLICATION_CREDENTIALS or GOOGLE_CLOUD_PROJECT:
                return GoogleStreamingSpeech(language_code=language_code)
        except Exception as exc:
            print(f"[TTS] Google TTS unavailable, falling back to StreamingSpeech: {exc!r}")

    return StreamingSpeech(language_code=language_code)


# In-memory cache of pre-synthesized 24kHz PCM16 for fixed phrases: (lang, normalized_text) -> bytes
_PHRASE_PCM_CACHE: dict[tuple[str, str], bytes] = {}


def _phrase_key(text: str, language_code: str) -> tuple[str, str]:
    return (language_code or DEFAULT_LANGUAGE, " ".join(text.strip().lower().split()))


def get_cached_phrase_pcm(text: str, language_code: str = DEFAULT_LANGUAGE) -> bytes | None:
    return _PHRASE_PCM_CACHE.get(_phrase_key(text, language_code))


async def warm_fixed_phrases(phrases_by_lang: dict[str, list[str]]) -> None:
    """Best-effort pre-synthesis of fixed phrases into _PHRASE_PCM_CACHE."""
    for lang, phrases in phrases_by_lang.items():
        for phrase in phrases:
            key = _phrase_key(phrase, lang)
            if key in _PHRASE_PCM_CACHE:
                continue
            try:
                pcm = await generate_speech_pcm(phrase, lang)
                if pcm:
                    _PHRASE_PCM_CACHE[key] = pcm
            except Exception as exc:
                print(f"Phrase warmup skipped ({lang}): {exc!r}")


async def generate_speech_pcm(
    text: str,
    language_code: str = DEFAULT_LANGUAGE,
) -> bytes:
    """Return raw linear16 mono PCM at SAMPLE_RATE (no header)."""

    audio_chunks = []

    async def collect(chunk: bytes):
        audio_chunks.append(chunk)

    async with asyncio.timeout(30):
        async with create_tts_client(language_code) as speech:
            await speech.speak(text, collect, language_code)

    return b"".join(audio_chunks)


async def generate_speech(
    text: str,
    language_code: str = DEFAULT_LANGUAGE,
) -> bytes:
    """Return a WAV file for HTTP clients."""

    pcm = await generate_speech_pcm(text, language_code)

    buffer = io.BytesIO()

    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)

    return buffer.getvalue()