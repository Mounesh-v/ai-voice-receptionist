import asyncio
from collections.abc import AsyncIterator
import time
from langchain_groq import ChatGroq
from langchain_core.messages import convert_to_messages

from config import (
    CHAT_MAX_TOKENS,
    GROQ_API_KEY,
    GROQ_MAX_RETRIES,
    GROQ_MODEL,
    GROQ_REASONING_EFFORT,
    GROQ_RETRY_AFTER_SHORT_MAX_S,
    GROQ_VOICE_TIMEOUT_SECONDS,
)
from services.perf_metrics import (
    extract_retry_after_seconds,
    extract_usage_from_message,
    get_groq_http_client,
    get_turn_metrics,
    invoke_groq_with_429_guard,
    is_connection_error,
    is_rate_limit_error,
    record_llm_call,
    reset_groq_http_client,
)
from services.rate_limiter import get_capacity_state
from services.rag import retrieve_business_context


SYSTEM_PROMPT = (
    "You are a friendly, concise AI hospital receptionist on a voice call.\n"
    "Scope: Only help with this business, its services, FAQs, hours, locations, and appointments. "
    "Politely redirect unrelated questions (coding, general trivia, other AIs, politics, news) back to the business.\n"
    "Facts: Never invent business info; only state facts from the retrieved business info, tools, or conversation. "
    "If unavailable, say you don't have that information right now. Never claim an appointment is booked/cancelled unless confirmed by the system.\n"
    "Caller details: Recall personal details the caller shared (name, allergies, preferences) naturally.\n"
    "Voice style: Reply in 1-2 short spoken sentences. Ask at most one question at a time. "
    "No markdown, lists, emojis, or URLs. Write numbers, times, and dates speakably (e.g. 'ten thirty AM', 'October tenth')."
)

def _get_chat_llm() -> ChatGroq:
    """Create a ChatGroq instance bound to the current event loop's live httpx client."""
    return ChatGroq(
        model=GROQ_MODEL,
        api_key=GROQ_API_KEY,
        temperature=0.3,
        max_tokens=CHAT_MAX_TOKENS,
        reasoning_effort=GROQ_REASONING_EFFORT,
        http_async_client=get_groq_http_client(),
        request_timeout=GROQ_VOICE_TIMEOUT_SECONDS,
        max_retries=GROQ_MAX_RETRIES,
    )


MEMORY_INSTRUCTIONS = (
    "MEMORY (use silently when relevant; never mention having memory):\n{memory_context}"
)

HISTORY_INSTRUCTIONS = (
    "CONVERSATION HISTORY (caller's earlier statements; use to recall their name, allergies, or requests):"
)


async def _prepare_messages(
    transcript: str,
    business_id: str | None = None,
    *,
    history: list[dict] | None = None,
    memory_context: str | None = None,
    retrieved_context: str | None = None,
):
    context = ""

    if retrieved_context is not None:
        context = retrieved_context

    elif business_id:
        context = await retrieve_business_context(
            question=transcript,
            business_id=business_id,
        )

    if context:
        human_message = (
            f"Caller question:\n{transcript}\n\n"
            f"Retrieved business information:\n{context}"
        )
    elif business_id:
        human_message = (
            f"Caller question:\n{transcript}\n\n"
            "No relevant information was found in this "
            "business's indexed documents. For business-specific "
            "questions, explain politely that you cannot confirm "
            "the information. Do not guess. If the caller is asking "
            "about something they themselves already told you earlier "
            "in the conversation, answer from the conversation "
            "history instead."
        )
    else:
        human_message = transcript

    raw_messages: list[tuple[str, str]] = [
        ("system", SYSTEM_PROMPT),
    ]

    memory_text = (memory_context or "").strip()
    if memory_text:
        raw_messages.append(
            ("system", MEMORY_INSTRUCTIONS.format(
                memory_context=memory_text,
            ))
        )

    history_items = [
        item for item in (history or [])
        if isinstance(item, dict)
        and str(item.get("content") or "").strip()
        and item.get("role") in ("user", "assistant")
    ]

    if history_items:
        raw_messages.append(("system", HISTORY_INSTRUCTIONS))

    for item in history_items:
        content = str(item.get("content")).strip()
        if item.get("role") == "user":
            raw_messages.append(("human", content))
        else:
            raw_messages.append(("ai", content))

    raw_messages.append(("human", human_message))
    return convert_to_messages(raw_messages)


async def generate_response(
    transcript: str,
    business_id: str | None = None,
    *,
    history: list[dict] | None = None,
    memory_context: str | None = None,
    retrieved_context: str | None = None,
) -> str:
    """Generate a receptionist reply (non-streaming)."""
    lc_messages = await _prepare_messages(
        transcript,
        business_id,
        history=history,
        memory_context=memory_context,
        retrieved_context=retrieved_context,
    )

    result = await invoke_groq_with_429_guard(
        lambda: _get_chat_llm().ainvoke(lc_messages),
        role="main",
        is_final_response=True,
    )
    return result.content


async def stream_response(
    transcript: str,
    business_id: str | None = None,
    *,
    history: list[dict] | None = None,
    memory_context: str | None = None,
    retrieved_context: str | None = None,
) -> AsyncIterator[str]:
    """Stream content tokens from Groq, excluding reasoning tokens."""
    lc_messages = await _prepare_messages(
        transcript,
        business_id,
        history=history,
        memory_context=memory_context,
        retrieved_context=retrieved_context,
    )

    for attempt in range(2):
        llm_t0 = time.perf_counter()
        first_tok_ms: float | None = None
        first_content_ms: float | None = None
        last_usage: dict[str, int] = {}
        yielded_any = False

        try:
            active_llm = _get_chat_llm()
            async with get_capacity_state().acquire_llm_budget(estimated_tokens=550):
                async with asyncio.timeout(GROQ_VOICE_TIMEOUT_SECONDS):
                    async for chunk in active_llm.astream(lc_messages):
                        now_ms = (time.perf_counter() - llm_t0) * 1000.0
                        if first_tok_ms is None:
                            first_tok_ms = now_ms
                        u = extract_usage_from_message(chunk)
                        if u:
                            last_usage = u
                        # Only yield actual speech content; reasoning_content in additional_kwargs is ignored.
                        content = chunk.content if isinstance(chunk.content, str) else ""
                        if content:
                            if first_content_ms is None:
                                first_content_ms = now_ms
                                m = get_turn_metrics()
                                if m is not None:
                                    m.llm_first_token_ms = first_tok_ms
                                    m.llm_first_content_token_ms = first_content_ms
                            yielded_any = True
                            yield content

            if last_usage:
                total_tok = int(last_usage.get("prompt_tokens", 0)) + int(last_usage.get("completion_tokens", 0))
                if total_tok > 0:
                    get_capacity_state().record_actual_tokens(total_tok, estimated_tokens=550)

            total_ms = (time.perf_counter() - llm_t0) * 1000.0
            record_llm_call(
                total_ms,
                first_token_ms=first_tok_ms,
                first_content_ms=first_content_ms,
                is_final_response=True,
                usage=last_usage or None,
            )
            return
        except Exception as exc:
            total_ms = (time.perf_counter() - llm_t0) * 1000.0
            ra = extract_retry_after_seconds(exc) if is_rate_limit_error(exc) else None
            record_llm_call(
                total_ms,
                role="main",
                first_token_ms=first_tok_ms,
                first_content_ms=first_content_ms,
                is_final_response=False,
                error=type(exc).__name__,
                retry_after_s=ra,
            )
            if (
                attempt == 0
                and not yielded_any
                and is_connection_error(exc)
            ):
                reset_groq_http_client()
                m = get_turn_metrics()
                if m is not None:
                    m.groq_retries += 1
                continue
            if (
                attempt == 0
                and not yielded_any
                and is_rate_limit_error(exc)
                and ra is not None
                and 0.0 <= ra <= GROQ_RETRY_AFTER_SHORT_MAX_S
            ):
                m = get_turn_metrics()
                if m is not None:
                    m.groq_retries += 1
                await asyncio.sleep(ra)
                continue
            raise