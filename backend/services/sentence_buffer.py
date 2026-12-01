"""Abbreviation- and decimal-safe streaming sentence/clause buffer for TTS."""

from __future__ import annotations

import re

# Common abbreviations that should not trigger a sentence split.
_ABBREV_RE = re.compile(
    r"(?:\b(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|No|vs|etc|e\.g|i\.e|a\.m|p\.m))\.$",
    re.IGNORECASE,
)

# Decimal / number-dot pattern (e.g., "10.30" or "9.5").
_DECIMAL_RE = re.compile(r"\d\.\d?$")

# Sentence endings: English . ! ? and Indic danda / double danda followed by space or end.
_SENTENCE_END_CHARS = {".", "!", "?", "\u0964", "\u0965"}
_CLAUSE_CHARS = {",", ";", ":"}


class SentenceBuffer:
    """Accumulates streamed LLM tokens and flushes speakable chunks early.

    First chunk flushes at the earliest sentence end, clause boundary (>=4 words),
    or ~7 words so TTFA stays low; subsequent chunks flush on full sentences.
    """

    def __init__(self, first_chunk_words: int = 7) -> None:
        self._buf: str = ""
        self._first_flushed: bool = False
        self._first_chunk_words = first_chunk_words

    def push(self, delta: str) -> list[str]:
        if not delta:
            return []
        self._buf += delta
        out: list[str] = []

        while True:
            chunk = self._try_pop_chunk()
            if chunk is None:
                break
            out.append(chunk)
            self._first_flushed = True

        return out

    def flush(self) -> str | None:
        text = self._buf.strip()
        self._buf = ""
        if text:
            self._first_flushed = True
            return text
        return None

    def _try_pop_chunk(self) -> str | None:
        s = self._buf
        if not s.strip():
            return None

        # 1. Check for a real sentence boundary followed by whitespace.
        for i, ch in enumerate(s):
            if ch in _SENTENCE_END_CHARS:
                if i + 1 < len(s) and s[i + 1].isspace():
                    prefix = s[: i + 1]
                    if ch == "." and (_ABBREV_RE.search(prefix) or _DECIMAL_RE.search(s[: i + 2])):
                        continue
                    chunk = prefix.strip()
                    self._buf = s[i + 1 :].lstrip()
                    if chunk:
                        return chunk

        # 2. Early first-chunk flush: clause boundary (>=4 words) or N words at whitespace.
        if not self._first_flushed:
            for i, ch in enumerate(s):
                if ch in _CLAUSE_CHARS and i + 1 < len(s) and s[i + 1].isspace():
                    prefix = s[: i + 1].strip()
                    if len(prefix.split()) >= 4:
                        self._buf = s[i + 1 :].lstrip()
                        return prefix

            # Word-count flush at a trailing space so we don't split mid-word.
            words = s.split()
            if len(words) >= self._first_chunk_words and s[-1].isspace():
                chunk = " ".join(words[: self._first_chunk_words])
                rest = " ".join(words[self._first_chunk_words :])
                self._buf = rest
                return chunk

        return None
