"""Centralized capacity, rate-limit, and token-budget configuration.

All free-tier limits, headroom ratios, admission caps, and session guards live
here. Values read from environment variables with conservative free-tier
defaults derived from observed Groq x-ratelimit-* headers.
"""

from __future__ import annotations

import os

# =========================================================================
# GROQ CONSOLE FREE-TIER LIMITS
# Enter your exact values from https://console.groq.com/settings/limits
# (Defaults below match x-ratelimit-* headers observed in metrics:
#  ~8,000 TPM and ~1,000 RPD for openai/gpt-oss-120b.)
# =========================================================================
GROQ_TPM_LIMIT = int(os.getenv("GROQ_TPM_LIMIT", "8000"))
GROQ_RPM_LIMIT = int(os.getenv("GROQ_RPM_LIMIT", "30"))
GROQ_RPD_LIMIT = int(os.getenv("GROQ_RPD_LIMIT", "1000"))
GROQ_TPD_LIMIT = int(os.getenv("GROQ_TPD_LIMIT", "200000"))

# =========================================================================
# GLOBAL RATE-LIMITER & DAILY GUARD THRESHOLDS
# =========================================================================
# Reserve 15% safety headroom under TPM so spikes/reasoning tokens don't 429.
GROQ_TPM_HEADROOM_RATIO = float(os.getenv("GROQ_TPM_HEADROOM_RATIO", "0.85"))
# Stop non-essential LLM calls at 800/1000 RPD so templates/FAQ keep working.
GROQ_DAILY_REQUEST_GUARD = int(os.getenv("GROQ_DAILY_REQUEST_GUARD", "800"))
# UTC hour when the daily request counter resets (0 = midnight UTC).
GROQ_DAILY_RESET_HOUR_UTC = int(os.getenv("GROQ_DAILY_RESET_HOUR_UTC", "0"))
# Max concurrent in-flight Groq LLM requests across all active calls.
GROQ_LLM_CONCURRENCY = int(os.getenv("GROQ_LLM_CONCURRENCY", "3"))
# Max seconds a turn waits for token budget before speaking the busy fallback.
GROQ_BUDGET_WAIT_TIMEOUT_S = float(os.getenv("GROQ_BUDGET_WAIT_TIMEOUT_S", "2.0"))
# Retry once if retry-after <= this threshold (seconds); else speak busy fallback.
GROQ_SHORT_RETRY_AFTER_MAX_S = float(os.getenv("GROQ_SHORT_RETRY_AFTER_MAX_S", "2.0"))

# =========================================================================
# ADMISSION CONTROL & PER-SESSION GUARDS
# =========================================================================
MAX_ACTIVE_CALLS = int(os.getenv("MAX_ACTIVE_CALLS", "3"))
SESSION_MIN_TURN_INTERVAL_S = float(os.getenv("SESSION_MIN_TURN_INTERVAL_S", "0.5"))
SESSION_MAX_TURNS_PER_MIN = int(os.getenv("SESSION_MAX_TURNS_PER_MIN", "24"))
SESSION_MAX_DURATION_S = float(os.getenv("SESSION_MAX_DURATION_S", "300.0"))  # 5 minutes

# =========================================================================
# TOKEN-CUTTING & FAQ CACHE THRESHOLDS
# =========================================================================
HISTORY_WINDOW_MESSAGES = int(os.getenv("HISTORY_WINDOW_MESSAGES", "4"))
FAQ_ANSWER_CACHE_TTL_S = int(os.getenv("FAQ_ANSWER_CACHE_TTL_S", "3600"))
FAQ_ANSWER_CACHE_MAXSIZE = int(os.getenv("FAQ_ANSWER_CACHE_MAXSIZE", "500"))
