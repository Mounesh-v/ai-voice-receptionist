"""Failsafe conversation logic: deterministic confirmation, STT quality heuristics,
consecutive-failure tracking, and localized fallback prompts.

Note: Sarvam saaras:v4 streaming STT does not return word/transcript confidence
scores (only ``language_probability``). All transcript-quality checks here are
explicitly labeled as heuristics.
"""

from __future__ import annotations

import re
from typing import Literal

from config import (
    STT_LONG_AUDIO_MS,
    STT_MAX_CONSECUTIVE_FAILURES,
    STT_MIN_CHARS_FOR_LONG_AUDIO,
)

ConfirmationKind = Literal["affirmative", "negative", "correction", "unclear"]

_AFFIRMATIVE_EXACT = {
    "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed",
    "correct", "right", "go ahead", "proceed", "please do", "do it", "book it",
    "haan", "han", "ha", "ji", "haan ji", "ha ji", "theek hai", "thik hai", "sahi hai",
    "हां", "हाँ", "जी", "जी हाँ", "ठीक है", "सही है",
    "houdu", "hudu", "sari", "ಹೌದು", "ಸರಿ",
}

_NEGATIVE_EXACT = {
    "no", "nope", "nah", "cancel", "stop", "abort", "never mind", "nevermind",
    "forget it", "leave it", "drop it", "cancel that", "cancel it",
    "wrong", "incorrect", "don't", "dont", "do not",
    "nahi", "nahin", "mat karo", "नहीं", "मत करो", "रद्द करो",
    "illa", "beda", "ಬೇಡ", "ಇಲ್ಲ", "ರದ್ದು",
}

_ABORT_PHRASE_RE = re.compile(
    r"\b(never\s*mind|cancel\s+(?:that|it|this|the\s+booking|booking)?|"
    r"forget\s+(?:it|that|this)|leave\s+it|drop\s+it|stop\s+(?:it|this|the\s+booking)?|"
    r"abort|don'?t\s+(?:book|bother|do\s+it|proceed)|do\s+not\s+(?:book|proceed)|"
    r"mat\s+karo|chhodo|rehne\s+do)\b|"
    r"(मत\s*करो|रद्द\s*करो|छोड़ो|रहने\s*दो|ಬೇಡ|ರದ್ದು\s*ಮಾಡಿ|ಬಿಡಿ)",
    re.IGNORECASE,
)

_CORRECTION_RE = re.compile(
    r"\b(no|nope|not|instead|change|make it|actually|nahi|illa|beda)\b",
    re.IGNORECASE,
)

_REPEATED_HELLO_RE = re.compile(r"^(?:hello|hi|hey|हेलो|ಹಲೋ)(?:\s+(?:hello|hi|hey|हेलो|ಹಲೋ))+$", re.I)
_GARBLED_RE = re.compile(r"(.)\1{5,}")  # 6+ identical consecutive chars
_NOISE_FILLERS = frozenset({
    "uh", "uhh", "um", "umm", "hm", "hmm", "hmmm", "mm", "mmm",
    "ah", "ahh", "eh", "oh", "er", "erm", "huh", "shh", "tsk",
})
_VALID_SHORT_REPLIES = frozenset({
    "hi", "hey", "ok", "no", "yes", "ya", "ji", "ha", "han",
    "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "pm", "am", "other", "back", "next", "cancel", "book", "help",
})

# Per-conversation consecutive failed-understanding counter.
_CONSECUTIVE_FAILURES: dict[str, int] = {}

EMPTY_STT_PROMPTS: dict[str, str] = {
    "en-IN": "Sorry, I didn't catch that. Could you please repeat?",
    "hi-IN": "माफ़ कीजिए, मैं ठीक से सुन नहीं पाई। कृपया दोबारा बोलें।",
    "kn-IN": "ಕ್ಷಮಿಸಿ, ನನಗೆ ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಿ.",
}

HANDOFF_PROMPTS: dict[str, str] = {
    "en-IN": (
        "I'm still having trouble hearing you clearly. You can spell the name or "
        "say numbers one digit at a time, or I can connect you to our front desk team."
    ),
    "hi-IN": (
        "मुझे अभी भी स्पष्ट सुनने में दिक्कत हो रही है। आप नाम की स्पेलिंग बता सकते हैं, "
        "नंबर एक-एक अंक में बोल सकते हैं, या मैं आपको हमारे फ्रंट डेस्क से जोड़ सकती हूँ।"
    ),
    "kn-IN": (
        "ನನಗೆ ಇನ್ನೂ ಸ್ಪಷ್ಟವಾಗಿ ಕೇಳಿಸುತ್ತಿಲ್ಲ. ನೀವು ಹೆಸರನ್ನು ಅಕ್ಷರಗಳಲ್ಲಿ ಹೇಳಬಹುದು, "
        "ಅಥವಾ ನಮ್ಮ ಫ್ರಂಟ್ ಡೆಸ್ಕ್ ತಂಡಕ್ಕೆ ಸಂಪರ್ಕಿಸಬಹುದು."
    ),
}

NOISY_CLARIFY_PROMPTS: dict[str, str] = {
    "en-IN": "Sorry, the line is a bit noisy. Could you please repeat that clearly?",
    "hi-IN": "माफ़ कीजिए, लाइन में थोड़ा शोर है। कृपया इसे स्पष्ट रूप से दोबारा बोलें।",
    "kn-IN": "ಕ್ಷಮಿಸಿ, ಲೈನ್ ಸ್ವಲ್ಪ ಗದ್ದಲವಾಗಿದೆ. ದಯವಿಟ್ಟು ಅದನ್ನು ಸ್ಪಷ್ಟವಾಗಿ ಮತ್ತೆ ಹೇಳಿ.",
}

ERROR_FALLBACK_PROMPTS: dict[str, str] = {
    "en-IN": "Sorry, I had a brief connection issue. Could you please repeat that?",
    "hi-IN": "माफ़ कीजिए, कनेक्शन में थोड़ी समस्या हुई। कृपया दोबारा बोलें।",
    "kn-IN": "ಕ್ಷಮಿಸಿ, ಸಂಪರ್ಕದಲ್ಲಿ ಸ್ವಲ್ಪ ತೊಂದರೆಯಾಯಿತು. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಿ.",
}

# Pre-synthesized audio cache: (prompt_key, lang) -> list of PCM chunks
_PRE_SYNTH_CACHE: dict[tuple[str, str], list[bytes]] = {}


def get_pre_synth_chunks(prompt_key: str, language_code: str) -> list[bytes]:
    lang = language_code if language_code in ("en-IN", "hi-IN", "kn-IN") else "en-IN"
    return _PRE_SYNTH_CACHE.get((prompt_key, lang)) or _PRE_SYNTH_CACHE.get((prompt_key, "en-IN")) or []


async def warm_pre_synth_prompts(tts: object) -> None:
    """Pre-synthesize localized fallback prompts into memory at startup."""
    prompt_sets = {
        "error": ERROR_FALLBACK_PROMPTS,
        "empty": EMPTY_STT_PROMPTS,
        "noisy": NOISY_CLARIFY_PROMPTS,
    }
    for key, mapping in prompt_sets.items():
        for lang, text in mapping.items():
            if (key, lang) in _PRE_SYNTH_CACHE:
                continue
            chunks: list[bytes] = []
            try:
                async def _collect(chunk: bytes, _buf=chunks) -> None:
                    if chunk:
                        _buf.append(chunk)
                await tts.speak_chunk(text, _collect, language_code=lang)  # type: ignore[attr-defined]
                if chunks:
                    _PRE_SYNTH_CACHE[(key, lang)] = chunks
            except Exception:
                pass


def get_localized_prompt(prompts: dict[str, str], language_code: str) -> str:
    return prompts.get(language_code) or prompts["en-IN"]


def classify_confirmation(text: str) -> ConfirmationKind:
    """Deterministically classify a turn as affirmative, negative, correction, or unclear."""
    cleaned = re.sub(r"[,.;:!?।॥]+", " ", (text or "").lower())
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return "unclear"

    if cleaned in _AFFIRMATIVE_EXACT:
        return "affirmative"
    if cleaned in _NEGATIVE_EXACT:
        return "negative"

    words = cleaned.split()
    # Explicit abort/cancel phrases (e.g. "Never mind, cancel that.", "forget it, stop")
    if len(words) <= 10 and _ABORT_PHRASE_RE.search(cleaned):
        return "negative"
    # Natural affirmative phrases like "yes, please confirm the booking", "yes book it", "haan confirm"
    if len(words) <= 8 and words[0] in {"yes", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "haan", "ha", "ji", "houdu"}:
        if not _CORRECTION_RE.search(" ".join(words[1:])):
            return "affirmative"
    if len(words) <= 6 and " ".join(words[:2]) in {"please confirm", "please book", "go ahead"}:
        if not _CORRECTION_RE.search(cleaned):
            return "affirmative"

    # Negative + extra detail (e.g. "no, Thursday" or "make it 4 PM") -> correction
    if _CORRECTION_RE.search(cleaned) and len(words) >= 2:
        return "correction"

    if words[0] in {"no", "nope", "nahi", "illa", "beda"}:
        return "negative"

    return "unclear"


def assess_transcript_quality(
    transcript: str,
    *,
    selected_language: str,
    detected_language: str | None = None,
    audio_duration_ms: float | None = None,
    language_probability: float | None = None,
) -> dict:
    """Heuristic STT quality check (Sarvam saaras:v4 has no word confidence score)."""
    text = (transcript or "").strip()
    signals: list[str] = []

    if not text:
        return {"ok": False, "reason": "empty_transcript", "signals": ["heuristic:empty"]}

    # Strip punctuation/symbols to inspect meaningful characters.
    stripped = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE).strip()
    if not stripped:
        signals.append("heuristic:punctuation_only")

    lower_words = stripped.lower().split() if stripped else []
    # Single-letter noise or pure hesitation fillers (e.g. "uh", "hmm", "a")
    if stripped:
        if len(lower_words) == 1 and lower_words[0] in _NOISE_FILLERS:
            signals.append("heuristic:noise_filler")
        elif (
            len(lower_words) == 1
            and len(lower_words[0]) == 1
            and lower_words[0] not in _VALID_SHORT_REPLIES
        ):
            signals.append("heuristic:single_char_noise")

    if _GARBLED_RE.search(text):
        signals.append("heuristic:garbled_repetition")

    if _REPEATED_HELLO_RE.match(text):
        signals.append("heuristic:repeated_hello")

    if (
        audio_duration_ms is not None
        and audio_duration_ms >= STT_LONG_AUDIO_MS
        and len(stripped) < STT_MIN_CHARS_FOR_LONG_AUDIO
    ):
        signals.append("heuristic:short_for_audio_span")

    if (
        language_probability is not None
        and language_probability < 0.35
        and len(lower_words) <= 3
        and stripped.lower() not in _VALID_SHORT_REPLIES
        and classify_confirmation(stripped) == "unclear"
    ):
        signals.append(f"heuristic:low_lang_prob({language_probability:.2f})")

    if (
        detected_language
        and selected_language
        and detected_language != "unknown"
        and selected_language != "unknown"
        and detected_language != selected_language
        and len(lower_words) <= 2
        and stripped.lower() not in _VALID_SHORT_REPLIES
        and classify_confirmation(stripped) == "unclear"
    ):
        signals.append(f"heuristic:lang_mismatch({detected_language}!={selected_language})")

    blocking_prefixes = (
        "heuristic:punctuation_only",
        "heuristic:noise_filler",
        "heuristic:single_char_noise",
        "heuristic:garbled_repetition",
        "heuristic:short_for_audio_span",
        "heuristic:low_lang_prob(",
        "heuristic:lang_mismatch(",
    )
    ok = not any(s.startswith(blocking_prefixes) for s in signals)
    return {"ok": ok, "reason": signals[0] if not ok else None, "signals": signals}


def get_failure_count(conversation_id: str) -> int:
    return _CONSECUTIVE_FAILURES.get(str(conversation_id), 0)


def increment_failure_count(conversation_id: str) -> int:
    cid = str(conversation_id)
    count = _CONSECUTIVE_FAILURES.get(cid, 0) + 1
    _CONSECUTIVE_FAILURES[cid] = count
    return count


def reset_failure_count(conversation_id: str) -> None:
    _CONSECUTIVE_FAILURES.pop(str(conversation_id), None)


def should_offer_handoff(conversation_id: str) -> bool:
    return get_failure_count(conversation_id) >= STT_MAX_CONSECUTIVE_FAILURES
