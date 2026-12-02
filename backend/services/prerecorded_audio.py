"""Pre-recorded audio manifest and runtime PCM loader.

Loads pre-generated 24kHz mono PCM16 clips from ``backend/assets/prerecorded_audio/``.
If a file has not been generated yet, ``load_prerecorded_pcm`` returns ``None``
so callers can fall back gracefully (text-only message) without crashing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

AUDIO_DIR = Path(__file__).resolve().parent.parent / "assets" / "prerecorded_audio"

PRERECORDED_MANIFEST: dict[str, dict[str, str]] = {
    "busy": {
        "en-IN": "All our lines are currently busy. Please try again in a moment.",
        "hi-IN": "हमारी सभी लाइनें अभी व्यस्त हैं। कृपया थोड़ी देर बाद फिर प्रयास करें।",
        "kn-IN": "ನಮ್ಮ ಎಲ್ಲಾ ಲೈನ್‌ಗಳು ಪ್ರಸ್ತುತ ಕಾರ್ಯನಿರತವಾಗಿವೆ. ದಯವಿಟ್ಟು ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
    },
    "daily_limit": {
        "en-IN": "Our daily AI demo limit has been reached. I can still help with clinic hours or doctor availability.",
        "hi-IN": "आज की दैनिक एआई डेमो सीमा पूरी हो गई है। मैं अभी भी क्लिनिक के समय या डॉक्टर उपलब्धता में मदद कर सकती हूँ।",
        "kn-IN": "ನಮ್ಮ ದೈನಂದಿನ ಎಐ ಡೆಮೊ ಮಿತಿ ಪೂರ್ಣಗೊಂಡಿದೆ. ಕ್ಲಿನಿಕ್ ಸಮಯ ಅಥವಾ ವೈದ್ಯರ ಲಭ್ಯತೆಗೆ ನಾನು ಇನ್ನೂ ಸಹಾಯ ಮಾಡಬಲ್ಲೆ.",
    },
    "fallback": {
        "en-IN": "Sorry, I had a brief connection issue. Could you please repeat that?",
        "hi-IN": "माफ़ कीजिए, कनेक्शन में थोड़ी समस्या हुई। कृपया दोबारा बोलें।",
        "kn-IN": "ಕ್ಷಮಿಸಿ, ಸಂಪರ್ಕದಲ್ಲಿ ಸ್ವಲ್ಪ ತೊಂದರೆಯಾಯಿತು. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಿ.",
    },
    "greeting": {
        "en-IN": "Hello! How can I assist you with our hospital services or appointments today?",
        "hi-IN": "नमस्ते! मैं अस्पताल की सेवाओं या अपॉइंटमेंट में आपकी कैसे मदद कर सकती हूँ?",
        "kn-IN": "ನಮಸ್ಕಾರ! ಆಸ್ಪತ್ರೆಯ ಸೇವೆಗಳು ಅಥವಾ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬಗ್ಗೆ ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?",
    },
    "goodbye": {
        "en-IN": "Thank you for calling! Our five minute session limit is up. Have a great day!",
        "hi-IN": "कॉल करने के लिए धन्यवाद! पाँच मिनट की कॉल सीमा पूरी हो गई है। आपका दिन शुभ हो!",
        "kn-IN": "ಕರೆ ಮಾಡಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು! ಐದು ನಿಮಿಷಗಳ ಕರೆ ಮಿತಿ ಪೂರ್ಣಗೊಂಡಿದೆ. ಶುಭ ದಿನ!",
    },
}

_PCM_MEM_CACHE: dict[tuple[str, str], Optional[bytes]] = {}


def _normalize_lang(language_code: str) -> str:
    return language_code if language_code in ("en-IN", "hi-IN", "kn-IN") else "en-IN"


def get_manifest_text(key: str, language_code: str = "en-IN") -> str:
    lang = _normalize_lang(language_code)
    entry = PRERECORDED_MANIFEST.get(key) or PRERECORDED_MANIFEST["fallback"]
    return entry.get(lang) or entry["en-IN"]


def load_prerecorded_pcm(key: str, language_code: str = "en-IN") -> Optional[bytes]:
    """Load pre-recorded 24kHz PCM16 bytes from disk (or None if not generated yet)."""
    lang = _normalize_lang(language_code)
    cache_key = (key, lang)
    if cache_key in _PCM_MEM_CACHE:
        return _PCM_MEM_CACHE[cache_key]

    path = AUDIO_DIR / f"{key}_{lang}.pcm"
    if not path.exists():
        _PCM_MEM_CACHE[cache_key] = None
        return None
    try:
        data = path.read_bytes()
        _PCM_MEM_CACHE[cache_key] = data if data else None
        return _PCM_MEM_CACHE[cache_key]
    except OSError:
        _PCM_MEM_CACHE[cache_key] = None
        return None


def total_manifest_characters() -> int:
    return sum(len(text) for langs in PRERECORDED_MANIFEST.values() for text in langs.values())
