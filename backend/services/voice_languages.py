"""Shared language registry mapping all 11 app language codes between Sarvam and Google Cloud."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VoiceLanguageSpec:
    app_code: str
    name: str
    sarvam_code: str
    google_code: str
    chirp3_voice: str | None
    wavenet_voice: str | None
    standard_voice: str


VOICE_LANGUAGES: dict[str, VoiceLanguageSpec] = {
    "en-IN": VoiceLanguageSpec(
        app_code="en-IN",
        name="English",
        sarvam_code="en-IN",
        google_code="en-IN",
        chirp3_voice="en-IN-Chirp3-HD-Aoede",
        wavenet_voice="en-IN-Wavenet-D",
        standard_voice="en-IN-Standard-D",
    ),
    "hi-IN": VoiceLanguageSpec(
        app_code="hi-IN",
        name="Hindi",
        sarvam_code="hi-IN",
        google_code="hi-IN",
        chirp3_voice="hi-IN-Chirp3-HD-Aoede",
        wavenet_voice="hi-IN-Wavenet-D",
        standard_voice="hi-IN-Standard-D",
    ),
    "bn-IN": VoiceLanguageSpec(
        app_code="bn-IN",
        name="Bengali",
        sarvam_code="bn-IN",
        google_code="bn-IN",
        chirp3_voice="bn-IN-Chirp3-HD-Aoede",
        wavenet_voice="bn-IN-Wavenet-A",
        standard_voice="bn-IN-Standard-A",
    ),
    "ta-IN": VoiceLanguageSpec(
        app_code="ta-IN",
        name="Tamil",
        sarvam_code="ta-IN",
        google_code="ta-IN",
        chirp3_voice="ta-IN-Chirp3-HD-Aoede",
        wavenet_voice="ta-IN-Wavenet-A",
        standard_voice="ta-IN-Standard-A",
    ),
    "te-IN": VoiceLanguageSpec(
        app_code="te-IN",
        name="Telugu",
        sarvam_code="te-IN",
        google_code="te-IN",
        chirp3_voice="te-IN-Chirp3-HD-Aoede",
        wavenet_voice="te-IN-Standard-A",
        standard_voice="te-IN-Standard-A",
    ),
    "kn-IN": VoiceLanguageSpec(
        app_code="kn-IN",
        name="Kannada",
        sarvam_code="kn-IN",
        google_code="kn-IN",
        chirp3_voice="kn-IN-Chirp3-HD-Aoede",
        wavenet_voice="kn-IN-Wavenet-A",
        standard_voice="kn-IN-Standard-A",
    ),
    "ml-IN": VoiceLanguageSpec(
        app_code="ml-IN",
        name="Malayalam",
        sarvam_code="ml-IN",
        google_code="ml-IN",
        chirp3_voice="ml-IN-Chirp3-HD-Aoede",
        wavenet_voice="ml-IN-Wavenet-A",
        standard_voice="ml-IN-Standard-A",
    ),
    "mr-IN": VoiceLanguageSpec(
        app_code="mr-IN",
        name="Marathi",
        sarvam_code="mr-IN",
        google_code="mr-IN",
        chirp3_voice="mr-IN-Chirp3-HD-Aoede",
        wavenet_voice="mr-IN-Wavenet-A",
        standard_voice="mr-IN-Standard-A",
    ),
    "gu-IN": VoiceLanguageSpec(
        app_code="gu-IN",
        name="Gujarati",
        sarvam_code="gu-IN",
        google_code="gu-IN",
        chirp3_voice="gu-IN-Chirp3-HD-Aoede",
        wavenet_voice="gu-IN-Wavenet-A",
        standard_voice="gu-IN-Standard-A",
    ),
    "pa-IN": VoiceLanguageSpec(
        app_code="pa-IN",
        name="Punjabi",
        sarvam_code="pa-IN",
        google_code="pa-IN",
        chirp3_voice="pa-IN-Chirp3-HD-Aoede",
        wavenet_voice="pa-IN-Wavenet-A",
        standard_voice="pa-IN-Standard-A",
    ),
    "od-IN": VoiceLanguageSpec(
        app_code="od-IN",
        name="Odia",
        sarvam_code="od-IN",
        google_code="or-IN",
        chirp3_voice=None,
        wavenet_voice=None,
        standard_voice="or-IN-Standard-A",
    ),
}

SUPPORTED_APP_LANGUAGES: tuple[str, ...] = tuple(VOICE_LANGUAGES.keys())

_GOOGLE_TO_APP: dict[str, str] = {
    spec.google_code.lower(): spec.app_code
    for spec in VOICE_LANGUAGES.values()
}
_GOOGLE_TO_APP["or"] = "od-IN"


def to_google_language(app_code: str | None) -> str:
    """Map an app/Sarvam language code (e.g. 'od-IN') to a Google BCP-47 code ('or-IN')."""
    code = (app_code or "").strip()
    if not code or code.lower() == "unknown":
        return "en-IN"
    spec = VOICE_LANGUAGES.get(code)
    if spec is not None:
        return spec.google_code
    if code.lower() == "or-in":
        return "or-IN"
    return code


def from_google_language(google_code: str | None) -> str | None:
    """Normalize a Google Cloud language code back to the app's canonical code (e.g. 'or-IN' -> 'od-IN')."""
    if not google_code:
        return None
    cleaned = google_code.strip()
    mapped = _GOOGLE_TO_APP.get(cleaned.lower())
    if mapped:
        return mapped
    return cleaned


def get_language_name(app_code: str | None) -> str:
    spec = VOICE_LANGUAGES.get((app_code or "").strip())
    return spec.name if spec is not None else "English"


def get_google_tts_voice_candidates(
    app_code: str | None,
    preferred_tier: str = "Chirp3-HD",
) -> list[tuple[str, str]]:
    """Return ordered (google_language_code, voice_name) candidates for TTS fallback."""
    normalized_app = from_google_language(app_code) or "en-IN"
    spec = VOICE_LANGUAGES.get(normalized_app) or VOICE_LANGUAGES["en-IN"]
    g_code = spec.google_code

    tier = (preferred_tier or "Chirp3-HD").strip().lower()
    ordered: list[str | None]
    if tier == "standard":
        ordered = [spec.standard_voice]
    elif tier == "wavenet":
        ordered = [spec.wavenet_voice, spec.standard_voice]
    else:
        ordered = [spec.chirp3_voice, spec.wavenet_voice, spec.standard_voice]

    seen: set[str] = set()
    candidates: list[tuple[str, str]] = []
    for voice in ordered:
        if voice and voice not in seen:
            seen.add(voice)
            candidates.append((g_code, voice))
    return candidates
