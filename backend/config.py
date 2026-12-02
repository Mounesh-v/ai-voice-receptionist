import os
from dotenv import load_dotenv

load_dotenv()

RAG_DEFAULT_BUSINESS_ID = os.getenv(
    "RAG_DEFAULT_BUSINESS_ID",
    "",
).strip()

# Deepgram (Voice Receptionist)
DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY", "")

# Groq (LLM)
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_REASONING_EFFORT = os.getenv("GROQ_REASONING_EFFORT", "low").strip()
CHAT_MAX_TOKENS = int(os.getenv("CHAT_MAX_TOKENS", "120"))
GROQ_VOICE_TIMEOUT_SECONDS = float(os.getenv("GROQ_VOICE_TIMEOUT_SECONDS", "6.0"))
GROQ_MAX_RETRIES = int(os.getenv("GROQ_MAX_RETRIES", "0"))
GROQ_RETRY_AFTER_SHORT_MAX_S = float(os.getenv("GROQ_RETRY_AFTER_SHORT_MAX_S", "2.0"))
VOICE_TURN_TIMEOUT_SECONDS = float(os.getenv("VOICE_TURN_TIMEOUT_SECONDS", "9.0"))

# MongoDB Database Configuration
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "ai_voice_receptionist")

# Redis Session Configuration
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
SESSION_TTL = int(os.getenv("SESSION_TTL", "3600"))  # Expiration in seconds (default 1 hour)
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "session_id")
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() in ("true", "1", "yes")
SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "lax")

#Gemini (Embbeddings)
GEMINI_API_KEY= os.getenv("GEMINI_API_KEY","")


QDRANT_URL = os.getenv("QDRANT_URL", "http://127.0.0.1:6333").strip()
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "").strip()
QDRANT_COLLECTION_NAME = os.getenv(
    "QDRANT_COLLECTION_NAME",
    os.getenv("QDRANT_COLLECTION", "business_documents"),
).strip()

QDRANT_ENABLED = bool(QDRANT_URL)
QDRANT_PREFER_GRPC = os.getenv("QDRANT_PREFER_GRPC", "True").lower() in ("true", "1", "yes", "on")


SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")
SARVAM_STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v4")
SARVAM_TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
SARVAM_TTS_SPEAKER = os.getenv("SARVAM_TTS_SPEAKER", "ishita")

# Voice Provider Selection ("sarvam" | "google")
STT_PROVIDER = os.getenv("STT_PROVIDER", "sarvam").strip().lower() or "sarvam"
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "sarvam").strip().lower() or "sarvam"

# Google Cloud Speech-to-Text & Text-to-Speech
GOOGLE_APPLICATION_CREDENTIALS = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
GOOGLE_STT_LOCATION = os.getenv("GOOGLE_STT_LOCATION", "asia-south1").strip() or "asia-south1"
GOOGLE_STT_MODEL = os.getenv("GOOGLE_STT_MODEL", "chirp_2").strip() or "chirp_2"
GOOGLE_TTS_VOICE_TIER = os.getenv("GOOGLE_TTS_VOICE_TIER", "Chirp3-HD").strip() or "Chirp3-HD"


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("true", "1", "yes", "on")


# ---------------------------------------------------------------
# Conversational memory (LangGraph orchestrator)
# ---------------------------------------------------------------

# Master switch. When false the graph still runs but memory nodes
# return empty values and no background memory updates are scheduled.
MEMORY_ENABLED = _env_flag("MEMORY_ENABLED", True)

# Maximum tokens for the assembled context (history + memory block +
# RAG context) sent to the LLM on a single turn.
MEMORY_CONTEXT_TOKEN_BUDGET = int(
    os.getenv("MEMORY_CONTEXT_TOKEN_BUDGET", "3000")
)

# When the user's message history exceeds this many tokens, the older
# part is folded into the rolling summary.
MEMORY_SUMMARY_TRIGGER_TOKENS = int(
    os.getenv("MEMORY_SUMMARY_TRIGGER_TOKENS", "1800")
)

from limits_config import HISTORY_WINDOW_MESSAGES

# Maximum number of recent messages kept verbatim in the context.
MEMORY_RECENT_MESSAGES = int(
    os.getenv("MEMORY_RECENT_MESSAGES", str(HISTORY_WINDOW_MESSAGES))
)

# Maximum number of long-term facts kept per user.
MEMORY_MAX_FACTS = int(
    os.getenv("MEMORY_MAX_FACTS", "25")
)

# Run fact extraction every N turns (1 = every turn).
MEMORY_FACT_EXTRACT_EVERY = int(
    os.getenv("MEMORY_FACT_EXTRACT_EVERY", "1")
)

# Semantic retrieval of past conversations from Qdrant. Defaults to
# on whenever Qdrant itself is configured.
MEMORY_SEMANTIC_ENABLED = _env_flag(
    "MEMORY_SEMANTIC_ENABLED",
    QDRANT_ENABLED,
)

# Number of past-conversation snippets returned by semantic search.
MEMORY_SEMANTIC_TOP_K = int(
    os.getenv("MEMORY_SEMANTIC_TOP_K", "3")
)

# Separate Qdrant collection for conversational memory (never mixed
# with the business document index).
QDRANT_MEMORY_COLLECTION_NAME = os.getenv(
    "QDRANT_MEMORY_COLLECTION_NAME",
    "conversation_memories",
).strip()

# ---------------------------------------------------------------
# Hard timeouts for optional external calls (milliseconds)
# ---------------------------------------------------------------
MEMORY_SEARCH_TIMEOUT_MS = int(os.getenv("MEMORY_SEARCH_TIMEOUT_MS", "350"))
MEMORY_MONGO_TIMEOUT_MS = int(os.getenv("MEMORY_MONGO_TIMEOUT_MS", "600"))
RAG_EMBEDDING_TIMEOUT_MS = int(os.getenv("RAG_EMBEDDING_TIMEOUT_MS", "800"))
QDRANT_SEARCH_TIMEOUT_MS = int(os.getenv("QDRANT_SEARCH_TIMEOUT_MS", "600"))
QDRANT_CLIENT_TIMEOUT_SECONDS = float(os.getenv("QDRANT_CLIENT_TIMEOUT_SECONDS", "2.0"))
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "3"))
RAG_CACHE_TTL_SECONDS = int(os.getenv("RAG_CACHE_TTL_SECONDS", "300"))
EMBEDDING_CACHE_MAXSIZE = int(os.getenv("EMBEDDING_CACHE_MAXSIZE", "2000"))
EMBEDDING_CACHE_TTL_SECONDS = int(os.getenv("EMBEDDING_CACHE_TTL_SECONDS", "3600"))

# ---------------------------------------------------------------
# Failsafe, STT quality heuristics & confirmation policy
# ---------------------------------------------------------------
CONFIRMATION_TTL_SECONDS = int(os.getenv("CONFIRMATION_TTL_SECONDS", "300"))
STT_MIN_CHARS_FOR_LONG_AUDIO = int(os.getenv("STT_MIN_CHARS_FOR_LONG_AUDIO", "4"))
STT_LONG_AUDIO_MS = int(os.getenv("STT_LONG_AUDIO_MS", "2500"))
STT_MAX_CONSECUTIVE_FAILURES = int(os.getenv("STT_MAX_CONSECUTIVE_FAILURES", "2"))
BARGE_IN_MIN_SPEECH_MS = int(os.getenv("BARGE_IN_MIN_SPEECH_MS", "180"))