"""MongoDB stores for rolling summaries and long-term user facts.

All functions here are synchronous (pymongo) and are called from async
code via ``asyncio.to_thread`` / ``run_in_threadpool``. Every function
degrades gracefully: if MongoDB is unavailable the callers receive
empty values instead of raising, so a memory failure never breaks a
live voice turn.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any

from config import MEMORY_MAX_FACTS
from database.mongodb import (
    get_user_facts_collection,
    get_user_summaries_collection,
)

logger = logging.getLogger(__name__)

# In-process TTL cache so memory preloaded at login / session resume is
# available in <0.1 ms on live voice turns without waiting on MongoDB.
_MEMORY_CACHE_TTL_SECONDS = 600.0
_MEMORY_CACHE_MAX_USERS = 500
_cache_lock = threading.Lock()
_user_memory_cache: dict[str, dict[str, Any]] = {}
_inflight_preloads: set[str] = set()
_preload_tasks: set[asyncio.Task] = set()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_cached_user_memory(user_id: str) -> dict[str, Any] | None:
    """Return cached {summary, facts} for user_id if warm and fresh, else None."""
    uid = str(user_id or "").strip()
    if not uid:
        return None
    now = time.monotonic()
    with _cache_lock:
        entry = _user_memory_cache.get(uid)
        if not entry or not (entry.get("has_summary") and entry.get("has_facts")):
            return None
        if now - float(entry.get("loaded_at", 0.0)) > _MEMORY_CACHE_TTL_SECONDS:
            _user_memory_cache.pop(uid, None)
            return None
        return {
            "summary": str(entry.get("summary") or ""),
            "facts": list(entry.get("facts") or []),
        }


def _set_cached_user_memory(
    user_id: str,
    *,
    summary: str | None = None,
    facts: list[str] | None = None,
) -> None:
    uid = str(user_id or "").strip()
    if not uid:
        return
    now = time.monotonic()
    with _cache_lock:
        entry = _user_memory_cache.get(uid)
        if entry is None:
            if len(_user_memory_cache) >= _MEMORY_CACHE_MAX_USERS:
                oldest_uid = min(
                    _user_memory_cache,
                    key=lambda k: float(_user_memory_cache[k].get("loaded_at", 0.0)),
                )
                _user_memory_cache.pop(oldest_uid, None)
            entry = {"summary": "", "facts": [], "has_summary": False, "has_facts": False, "loaded_at": now}
            _user_memory_cache[uid] = entry
        if summary is not None:
            entry["summary"] = str(summary).strip()
            entry["has_summary"] = True
        if facts is not None:
            entry["facts"] = [f for f in facts if isinstance(f, str) and f.strip()]
            entry["has_facts"] = True
        entry["loaded_at"] = now


def invalidate_user_memory_cache(user_id: str) -> None:
    """Remove cached memory for user_id (e.g. on logout)."""
    uid = str(user_id or "").strip()
    if not uid:
        return
    with _cache_lock:
        _user_memory_cache.pop(uid, None)


def preload_user_memory_sync(user_id: str) -> dict[str, Any]:
    """Synchronously load summary + facts for user_id into the hot cache."""
    uid = str(user_id or "").strip()
    if not uid:
        return {"summary": "", "facts": []}

    summary = _fetch_user_summary_from_db(uid)
    facts = _fetch_user_facts_from_db(uid)
    _set_cached_user_memory(uid, summary=summary, facts=facts)

    # Also warm hospital STT keyterms so the first voice connect never waits on Mongo.
    try:
        from services.stt_normalization import get_cached_doctors, refresh_hospital_keyterms
        if not get_cached_doctors():
            refresh_hospital_keyterms()
    except Exception:
        pass

    return {"summary": summary, "facts": facts}


def schedule_user_memory_preload(user_id: str) -> None:
    """Fire-and-forget memory warmup called immediately on login or /auth/me."""
    uid = str(user_id or "").strip()
    if not uid:
        return
    # Already warm and fresh -> no work needed.
    with _cache_lock:
        entry = _user_memory_cache.get(uid)
        if (
            entry
            and entry.get("has_summary")
            and entry.get("has_facts")
            and (time.monotonic() - float(entry.get("loaded_at", 0.0))) <= _MEMORY_CACHE_TTL_SECONDS
        ):
            return
        if uid in _inflight_preloads:
            return
        _inflight_preloads.add(uid)

    async def _runner() -> None:
        t0 = time.perf_counter()
        try:
            await asyncio.to_thread(preload_user_memory_sync, uid)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            logger.info("Preloaded memory for user %s in %.1f ms", uid, elapsed_ms)
        except Exception as error:
            logger.warning("Preload memory failed for user %s: %r", uid, error)
        finally:
            with _cache_lock:
                _inflight_preloads.discard(uid)

    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(_runner())
        _preload_tasks.add(task)
        task.add_done_callback(_preload_tasks.discard)
    except RuntimeError:
        with _cache_lock:
            _inflight_preloads.discard(uid)


# ------------------------------------------------------------------
# Rolling conversation summary (per user, cross-session)
# ------------------------------------------------------------------

def _fetch_user_summary_from_db(user_id: str) -> str:
    try:
        doc = get_user_summary_doc(user_id)
        return str(doc.get("summary") or "").strip()
    except Exception as error:
        logger.warning("get_user_summary failed: %r", error)
        return ""


def get_user_summary(user_id: str) -> str:
    """Return the user's rolling conversation summary, or ""."""
    uid = str(user_id or "").strip()
    with _cache_lock:
        entry = _user_memory_cache.get(uid)
        if (
            entry
            and entry.get("has_summary")
            and (time.monotonic() - float(entry.get("loaded_at", 0.0))) <= _MEMORY_CACHE_TTL_SECONDS
        ):
            return str(entry.get("summary") or "")
    summary = _fetch_user_summary_from_db(uid)
    _set_cached_user_memory(uid, summary=summary)
    return summary


def get_user_summary_doc(user_id: str) -> dict:
    """Return the full summary document (summary + cutoff_at), or {}."""
    try:
        collection = get_user_summaries_collection()
        if collection is None:
            return {}

        doc = collection.find_one({"_id": str(user_id)})
        return doc or {}

    except Exception as error:
        logger.warning("get_user_summary_doc failed: %r", error)
        return {}


def save_user_summary(
    user_id: str,
    summary: str,
    cutoff_at: datetime | None = None,
) -> None:
    """Create or replace the user's rolling summary.

    ``cutoff_at`` marks the timestamp of the newest message already
    folded into the summary so later runs only process new messages.
    """
    text = (summary or "").strip()
    if not text:
        return

    collection = get_user_summaries_collection()
    if collection is None:
        raise RuntimeError("user summaries collection unavailable")

    update: dict = {
        "user_id": str(user_id),
        "summary": text,
        "updated_at": _utc_now(),
    }
    if cutoff_at is not None:
        update["cutoff_at"] = cutoff_at

    collection.update_one(
        {"_id": str(user_id)},
        {
            "$set": update,
            "$setOnInsert": {
                "created_at": _utc_now(),
            },
        },
        upsert=True,
    )
    _set_cached_user_memory(str(user_id), summary=text)


# ------------------------------------------------------------------
# Long-term user facts (per user, cross-session)
# ------------------------------------------------------------------

def _fetch_user_facts_from_db(user_id: str) -> list[str]:
    try:
        collection = get_user_facts_collection()
        if collection is None:
            return []

        doc = collection.find_one({"_id": str(user_id)})
        if not doc:
            return []

        facts = doc.get("facts") or []
        return [f for f in facts if isinstance(f, str) and f.strip()]

    except Exception as error:
        logger.warning("get_user_facts failed: %r", error)
        return []


def get_user_facts(user_id: str) -> list[str]:
    """Return the user's long-term facts, newest useful order."""
    uid = str(user_id or "").strip()
    with _cache_lock:
        entry = _user_memory_cache.get(uid)
        if (
            entry
            and entry.get("has_facts")
            and (time.monotonic() - float(entry.get("loaded_at", 0.0))) <= _MEMORY_CACHE_TTL_SECONDS
        ):
            return list(entry.get("facts") or [])
    facts = _fetch_user_facts_from_db(uid)
    _set_cached_user_memory(uid, facts=facts)
    return facts


def add_user_facts(
    user_id: str,
    facts: list[str],
    source: str = "",
) -> list[str]:
    """Merge new facts into the user's fact list (deduplicated).

    Existing facts are preserved; new ones are appended until
    MEMORY_MAX_FACTS is reached (oldest dropped first). Returns the
    resulting fact list.
    """
    cleaned: list[str] = []
    for fact in facts or []:
        text = str(fact).strip()
        if text:
            cleaned.append(text)

    if not cleaned:
        return get_user_facts(user_id)

    collection = get_user_facts_collection()
    if collection is None:
        raise RuntimeError("user facts collection unavailable")

    doc = collection.find_one({"_id": str(user_id)}) or {}
    existing: list[str] = [
        f for f in (doc.get("facts") or [])
        if isinstance(f, str) and f.strip()
    ]

    seen = {f.casefold() for f in existing}
    for fact in cleaned:
        key = fact.casefold()
        if key in seen:
            continue
        seen.add(key)
        existing.append(fact)

    # Cap the list, dropping the oldest facts first.
    if len(existing) > MEMORY_MAX_FACTS:
        existing = existing[-MEMORY_MAX_FACTS:]

    collection.update_one(
        {"_id": str(user_id)},
        {
            "$set": {
                "user_id": str(user_id),
                "facts": existing,
                "updated_at": _utc_now(),
                "last_source": str(source or ""),
            },
            "$setOnInsert": {
                "created_at": _utc_now(),
            },
        },
        upsert=True,
    )
    _set_cached_user_memory(str(user_id), facts=existing)

    return existing
