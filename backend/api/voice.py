import asyncio
import contextlib
import json
import time
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from config import SESSION_COOKIE_NAME, VOICE_TURN_TIMEOUT_SECONDS
from database.redis import get_session
from services.failsafe import (
    EMPTY_STT_PROMPTS,
    ERROR_FALLBACK_PROMPTS,
    HANDOFF_PROMPTS,
    NOISY_CLARIFY_PROMPTS,
    assess_transcript_quality,
    get_localized_prompt,
    get_pre_synth_chunks,
    increment_failure_count,
    reset_failure_count,
    should_offer_handoff,
)
from services.memory.stores import schedule_user_memory_preload
from services.memory.updater import schedule_memory_update
from services.booking_suggestions import get_booking_state
from services.orchestrator import flush_conversation_checkpoint, run_turn_stream
from services.prerecorded_audio import get_manifest_text, load_prerecorded_pcm
from services.rate_limiter import RateLimitBusyError, SessionRateGuard, get_capacity_state
from services.perf_metrics import (
    add_metric,
    reset_turn_metrics,
    start_turn_metrics,
)
from services.sentence_buffer import SentenceBuffer
from services.speech_to_text import SarvamSTT
from services.stt_normalization import normalize_transcript
from services.text_to_speech import (
    SAMPLE_RATE,
    StreamingSpeech,
)
# For the Memory saving Feature 
from starlette.concurrency import run_in_threadpool

from services.conversation_memory import (
    start_conversation,
    save_message,
    end_conversation,
)
router = APIRouter()


@router.get("/voice/capacity")
async def voice_capacity_status():
    """Expose current active calls, 60s token budget, and daily request guard status."""
    return get_capacity_state().snapshot()

SETTLE_SECONDS = 0.4

DEFAULT_LANGUAGE = "en-IN"

# Languages Sarvam Bulbul can speak. STT can detect more (e.g. Santali,
# Bodo); anything outside this map falls back to DEFAULT_LANGUAGE so the
# reply can always be spoken.
LANGUAGE_NAMES = {
    "en-IN": "English",
    "hi-IN": "Hindi",
    "bn-IN": "Bengali",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "mr-IN": "Marathi",
    "gu-IN": "Gujarati",
    "pa-IN": "Punjabi",
    "od-IN": "Odia",
}


def speakable_language(code: str | None) -> str:
    return code if code in LANGUAGE_NAMES else DEFAULT_LANGUAGE


async def _warmup_tts(tts: StreamingSpeech, language: str) -> None:
    """Best-effort TTS pre-open; never raises into the session."""
    try:
        await tts.warmup(language)
    except Exception as error:
        print("TTS warmup failed:", repr(error))


@router.websocket("/voice")
async def voice(websocket: WebSocket):
    # Authenticate before accepting the connection.
    current_user = await authenticate_websocket(websocket)
    if not current_user:
        await websocket.close(code=1008, reason="Authentication required")
        return

    # Language the caller chose in the UI (?lang=hi-IN). Used for speech
    # recognition, the AI reply and the voice, instead of auto-detection.
    selected_language = speakable_language(
        websocket.query_params.get("lang")
    )

    # Admission control: reject politely if MAX_ACTIVE_CALLS is reached.
    cap_state = get_capacity_state()
    if not await cap_state.try_acquire_call_slot():
        busy_text = get_manifest_text("busy", selected_language)
        await websocket.accept()
        with contextlib.suppress(Exception):
            await websocket.send_text(json.dumps({
                "type": "ai_response",
                "response": busy_text,
                "language": selected_language,
                "busy": True,
            }))
            pcm = load_prerecorded_pcm("busy", selected_language)
            if pcm:
                await websocket.send_bytes(pcm)
            await websocket.send_text(json.dumps({"type": "ai_done"}))
        await websocket.close(code=1013, reason="Server busy")
        return

    # Ensure user memory is warm (no-op if already preloaded at login / /auth/me).
    schedule_user_memory_preload(str(current_user["user_id"]))

    await websocket.accept()
    session_guard = SessionRateGuard()

    print("Browser WebSocket connected")
    print(f"Selected language: {selected_language}")
    print(f"Authenticated voice user: {current_user['user_id']}")

    _bg_tasks: set[asyncio.Task] = set()
    conversation_id: str | None = None

    def _spawn_bg(coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        _bg_tasks.add(t)
        t.add_done_callback(_bg_tasks.discard)
        return t

    async def persist_message(role: str, content: str):
        if not conversation_id:
            return
        t0 = time.perf_counter()
        try:
            await run_in_threadpool(
                save_message,
                conversation_id,
                str(current_user["user_id"]),
                role,
                content,
            )
            add_metric("mongo_ms", (time.perf_counter() - t0) * 1000.0)
        except Exception as error:
            # History failure should not interrupt the live voice session.
            print("Conversation memory save failed:", repr(error))

    try:
        stt_mode = "transcribe" if selected_language == "en-IN" else "codemix"
        stt_client = SarvamSTT(
            language_code=selected_language,
            mode=stt_mode,
        )

        # Open Sarvam STT and create the MongoDB conversation record concurrently
        # while the browser initializes the microphone in parallel.
        conv_task = asyncio.create_task(
            run_in_threadpool(start_conversation, str(current_user["user_id"]))
        )
        stt_task = asyncio.create_task(stt_client.__aenter__())

        try:
            conversation_id, stt = await asyncio.gather(conv_task, stt_task)
        except Exception as init_err:
            # Clean up whichever sibling succeeded before re-raising.
            if not conv_task.done():
                conv_task.cancel()
            if not stt_task.done():
                stt_task.cancel()
            elif not stt_task.cancelled() and stt_task.exception() is None:
                with contextlib.suppress(Exception):
                    await stt_client.close()
            raise init_err

        print(f"Appointment conversation ID: {conversation_id}")

        try:
          async with StreamingSpeech(selected_language) as tts:

            print("Connected to Sarvam STT + TTS")

            # Open the TTS socket now (background) so the first reply
            # does not pay connect + configure on the critical path.
            # speak() awaits the same open lock if it races us.
            tts_warmup = asyncio.create_task(
                _warmup_tts(tts, selected_language)
            )

            # (transcript, language_code, stt_ms, canned_reply)
            turn_queue: asyncio.Queue[tuple[str, str, float | None, str | None]] = asyncio.Queue()
            speech_started_at: float | None = None

            # True while AI is generating/speaking.
            speaking = asyncio.Event()
            # True once TTS audio chunks have started streaming to the browser.
            audio_playing = asyncio.Event()

            # Used to cancel the currently running AI response.
            current_turn_task = None
            current_turn_id: str | None = None
            flush_debounce_task: asyncio.Task | None = None

            _TRAILING_INCOMPLETE_WORDS = frozenset({
                "with", "for", "to", "on", "at", "in", "by", "from", "of",
                "and", "or", "a", "an", "the", "my", "our", "some",
                "appointment", "book", "schedule", "want", "need", "like", "have",
            })

            async def _debounced_flush():
                try:
                    await asyncio.sleep(0.30)
                    await stt.flush()
                except asyncio.CancelledError:
                    pass

            async def send_json(data: dict):
                """Safely send JSON to the browser."""
                try:
                    await websocket.send_text(
                        json.dumps(data)
                    )
                except Exception:
                    pass

            async def interrupt_ai(target_turn_id: str | None = None):
                nonlocal current_turn_id
                if not audio_playing.is_set() and not speaking.is_set():
                    return
                if target_turn_id and current_turn_id and target_turn_id != current_turn_id:
                    return

                print("AI interrupted by caller")

                await send_json({
                    "type": "interrupt",
                    **({"turn_id": current_turn_id} if current_turn_id else {}),
                })

                if current_turn_task is not None:
                    if not current_turn_task.done():
                        current_turn_task.cancel()

                audio_playing.clear()
                speaking.clear()
            async def mic_to_stt():
                """
                Browser client -> audio bytes or JSON text message.

                Receives both binary microphone chunks (forwarded to STT)
                and JSON text messages (inserted into turn_queue).
                """
                nonlocal speech_started_at, flush_debounce_task
                try:
                    while True:
                        msg = await websocket.receive()
                        if msg["type"] == "websocket.disconnect":
                            raise WebSocketDisconnect()

                        # 1. Binary audio chunk from microphone
                        if "bytes" in msg and msg["bytes"]:
                            await stt.send_pcm(msg["bytes"])

                        # 2. Text message from chat input box
                        elif "text" in msg and msg["text"]:
                            try:
                                payload = json.loads(msg["text"])
                                if payload.get("type") == "text_input":
                                    user_text = str(payload.get("text", "")).strip()
                                    if user_text:
                                        print(f"Text Turn ({selected_language}): {user_text}")
                                        # Caller sends text while AI is speaking -> barge-in
                                        await interrupt_ai()

                                        await send_json({
                                            "type": "transcript",
                                            "transcript": user_text,
                                            "is_final": True,
                                            "language": selected_language,
                                        })

                                        await persist_message("user", user_text)
                                        await turn_queue.put((user_text, selected_language, 0.0, None, None))
                                elif payload.get("type") == "select_option":
                                    sugg_id = str(payload.get("suggestion_id") or "").strip()
                                    opt_id = str(payload.get("option_id") or "").strip()
                                    if sugg_id and opt_id:
                                        await interrupt_ai()
                                        b_state = await get_booking_state(conversation_id)
                                        label = opt_id
                                        if b_state and b_state.get("suggestion_id") == sugg_id:
                                            matched = next(
                                                (o for o in (b_state.get("offered_options") or []) if o.get("id") == opt_id),
                                                None,
                                            )
                                            if matched:
                                                label = matched.get("label") or opt_id
                                        readable = f"Selected: {label}"
                                        await send_json({
                                            "type": "transcript",
                                            "transcript": readable,
                                            "is_final": True,
                                            "language": selected_language,
                                        })
                                        await persist_message("user", readable)
                                        await turn_queue.put((
                                            readable,
                                            selected_language,
                                            0.0,
                                            None,
                                            {"suggestion_id": sugg_id, "option_id": opt_id},
                                        ))
                                elif payload.get("type") == "speech_start":
                                    if flush_debounce_task is not None and not flush_debounce_task.done():
                                        flush_debounce_task.cancel()
                                        flush_debounce_task = None
                                    if speech_started_at is None:
                                        speech_started_at = time.perf_counter()
                                elif payload.get("type") == "speech_end":
                                    if flush_debounce_task is not None and not flush_debounce_task.done():
                                        flush_debounce_task.cancel()
                                    flush_debounce_task = asyncio.create_task(_debounced_flush())
                                elif payload.get("type") == "barge_in":
                                    await interrupt_ai(target_turn_id=payload.get("turn_id"))
                            except json.JSONDecodeError:
                                pass

                except WebSocketDisconnect:
                    print("Browser disconnected")
                    raise

            async def stt_to_queue():
                """
                Sarvam STT events -> barge-in + finished transcripts.
                Auto-reconnects on idle socket close (when VAD gates silence).
                """
                nonlocal speech_started_at, flush_debounce_task
                reconnects = 0
                try:
                    while True:
                        async for event in stt.events():
                            await _handle_stt_event(event)
                        reconnects += 1
                        if reconnects > 5:
                            raise RuntimeError("Sarvam STT connection closed repeatedly")
                        await asyncio.sleep(0.3)
                        await stt.reconnect()
                except asyncio.CancelledError:
                    raise
                except Exception as stt_err:
                    print(f"[STT] stream ended ({type(stt_err).__name__}): {stt_err!r}")
                    with contextlib.suppress(Exception):
                        await send_json({
                            "type": "error",
                            "message": f"Speech recognition unavailable: {stt_err}",
                        })
                    # Wait until WebSocket disconnects so text_input turns are not aborted mid-graph.
                    while True:
                        await asyncio.sleep(60)

            async def _handle_stt_event(event: dict):
                nonlocal speech_started_at, flush_debounce_task
                for _ in (0,):

                    event_type = event["type"]

                    # -------------------------------------------------
                    # CALLER STARTS TALKING (barge-in)
                    # -------------------------------------------------

                    if event_type == "speech_start":
                        speech_started_at = time.perf_counter()

                        await interrupt_ai()

                        continue

                    # -------------------------------------------------
                    # FINISHED USER TURN
                    # -------------------------------------------------

                    if event_type == "empty_transcript":
                        speech_started_at = None
                        increment_failure_count(conversation_id)
                        canned = get_localized_prompt(
                            HANDOFF_PROMPTS if should_offer_handoff(conversation_id) else EMPTY_STT_PROMPTS,
                            selected_language,
                        )
                        await turn_queue.put(("", selected_language, None, canned, None))
                        continue

                    if event_type == "transcript":

                        transcript = event["text"]
                        stt_ms = (
                            (time.perf_counter() - speech_started_at) * 1000.0
                            if speech_started_at is not None
                            else None
                        )
                        speech_started_at = None

                        # The caller picked the language up front, so use
                        # it rather than Sarvam's per-utterance guess.
                        language = selected_language

                        print(
                            "STT:",
                            language,
                            f"(detected {event.get('language')})",
                            "-",
                            transcript,
                        )

                        # Speech-start can be missed; a transcript
                        # while the AI is still talking is an interrupt.
                        await interrupt_ai()

                        norm = normalize_transcript(transcript)
                        if norm["changed"]:
                            print(f"[STT-NORM] {norm['original']!r} -> {norm['text']!r}")
                            transcript = norm["text"]

                        await send_json({
                            "type": "transcript",
                            "transcript": transcript,
                            "is_final": True,
                            "language": language,
                        })

                        quality = assess_transcript_quality(
                            transcript,
                            selected_language=language,
                            detected_language=event.get("language"),
                            audio_duration_ms=stt_ms,
                            language_probability=event.get("language_probability"),
                        )
                        canned_reply = None
                        if norm["ambiguous_doctors"]:
                            d1, d2 = norm["ambiguous_doctors"][:2]
                            if language == "hi-IN":
                                canned_reply = f"क्या आपका मतलब {d1} या {d2} से था?"
                            elif language == "kn-IN":
                                canned_reply = f"ನೀವು {d1} ಅಥವಾ {d2} ಅವರ ಬಗ್ಗೆ ಕೇಳುತ್ತಿದ್ದೀರಾ?"
                            else:
                                canned_reply = f"Did you mean {d1} or {d2}?"
                        elif not quality["ok"]:
                            print(f"[FAILSAFE] Low-quality STT ({quality['signals']}): {transcript!r}")
                            increment_failure_count(conversation_id)
                            canned_reply = get_localized_prompt(
                                HANDOFF_PROMPTS if should_offer_handoff(conversation_id) else NOISY_CLARIFY_PROMPTS,
                                language,
                            )
                        else:
                            reset_failure_count(conversation_id)

                        await persist_message("user", transcript)
                        await turn_queue.put(
                            (transcript, language, stt_ms, canned_reply, None)
                        )

                        continue

                    if event_type == "error":
                        print("Sarvam STT error:", event["message"])
                        continue

                    if event_type == "closed":
                        msg = event.get("message", "")
                        if "credits exhausted" in msg.lower() or "1003" in msg or "402" in msg:
                            raise RuntimeError("Sarvam STT connection closed: " + msg)
                        print("[STT] Sarvam STT closed (idle/transient), reconnecting:", msg)
                        return

                    # "speech_end": nothing to do, the transcript
                    # event carries the result.
            
            async def handle_turn(
                transcript: str,
                language: str,
                stt_ms: float | None = None,
                canned_reply: str | None = None,
                selection: dict | None = None,
            ):
                """
                Generate AI response and stream TTS.

                This entire function becomes cancellable when
                the caller interrupts the AI.
                """
                nonlocal current_turn_id
                turn_started = time.perf_counter()
                turn_id = uuid.uuid4().hex[:12]
                current_turn_id = turn_id
                metrics, metrics_token = start_turn_metrics(
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    stt_ms=stt_ms,
                )
                tts_started: float | None = None
                speaking.set()

                state = {
                    "started_at": None,
                    "bytes": 0,
                    "tts_started": None,
                }
                caller_language = speakable_language(language)

                # Pipeline queues: LLM -> text_queue -> TTS -> audio_queue -> WS sender.
                # Single consumer per queue guarantees strict chunk ordering.
                text_queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()
                audio_queue: asyncio.Queue[tuple[bytes, str] | None] = asyncio.Queue()

                generated_parts: list[str] = []
                actually_spoken: list[str] = []
                seen_spoken_pieces: set[int] = set()
                reply_lang_holder = [caller_language]
                final_answer_holder = [""]
                persisted_flag = [False]

                async def _llm_producer():
                    if canned_reply is not None:
                        reply_lang_holder[0] = caller_language
                        final_answer_holder[0] = canned_reply
                        generated_parts.append(canned_reply)
                        await send_json({
                            "type": "text_delta",
                            "delta": canned_reply,
                            "turn_id": turn_id,
                        })
                        await text_queue.put((canned_reply, caller_language))
                        return
                    buf = SentenceBuffer(first_chunk_words=7)
                    async for ev in run_turn_stream(
                        user_id=current_user["user_id"],
                        conversation_id=conversation_id,
                        language=caller_language,
                        language_name=LANGUAGE_NAMES.get(caller_language, "English"),
                        transcript=transcript,
                        user_name=current_user.get("name") or "",
                        user_email=current_user.get("email") or "",
                        user_role=current_user.get("role") or "patient",
                        selection=selection,
                    ):
                        if ev["type"] == "ui_event":
                            uev = dict(ev["event"])
                            uev["turn_id"] = turn_id
                            _spawn_bg(send_json(uev))
                        elif ev["type"] == "token":
                            delta = ev["delta"]
                            generated_parts.append(delta)
                            await send_json({
                                "type": "text_delta",
                                "delta": delta,
                                "turn_id": turn_id,
                            })
                            for ready in buf.push(delta):
                                state["handoff_at"] = state.get("handoff_at") or time.perf_counter()
                                await text_queue.put((ready, reply_lang_holder[0]))
                        elif ev["type"] == "final":
                            reply_lang_holder[0] = ev.get("reply_language") or caller_language
                            final_answer_holder[0] = ev.get("response") or "".join(generated_parts)
                            tail = buf.flush()
                            if tail:
                                state["handoff_at"] = state.get("handoff_at") or time.perf_counter()
                                await text_queue.put((tail, reply_lang_holder[0]))

                async def _tts_worker():
                    try:
                        piece_idx = 0
                        while True:
                            item = await text_queue.get()
                            if item is None:
                                break
                            piece, lang_code = item
                            piece_idx += 1
                            cur_idx = piece_idx

                            async def _enqueue_piece_audio(chunk: bytes, _idx=cur_idx, _txt=piece):
                                await audio_queue.put((chunk, f"{_idx}:{_txt}"))

                            if state["tts_started"] is None:
                                state["tts_started"] = time.perf_counter()
                                if state.get("handoff_at") is not None:
                                    metrics.tool_to_tts_handoff_ms = (state["tts_started"] - state["handoff_at"]) * 1000.0
                            try:
                                await tts.speak_chunk(
                                    piece,
                                    _enqueue_piece_audio,
                                    language_code=lang_code,
                                )
                            except asyncio.CancelledError:
                                raise
                            except Exception as tts_error:
                                print("TTS speak_chunk failed:", repr(tts_error))
                    finally:
                        with contextlib.suppress(Exception):
                            await audio_queue.put(None)

                async def _audio_sender():
                    while True:
                        item = await audio_queue.get()
                        if item is None:
                            break
                        chunk, tagged_piece = item
                        idx_str, _, piece_txt = tagged_piece.partition(":")
                        idx_int = int(idx_str)
                        if idx_int not in seen_spoken_pieces:
                            seen_spoken_pieces.add(idx_int)
                            actually_spoken.append(piece_txt)
                        if state["started_at"] is None:
                            now_perf = time.perf_counter()
                            state["started_at"] = time.monotonic()
                            audio_playing.set()
                            metrics.ttfa_ms = (now_perf - turn_started) * 1000.0
                            metrics.end_of_speech_to_first_audio_ms = (
                                (metrics.stt_ms or 0.0) + metrics.ttfa_ms
                            )
                            if state["tts_started"] is not None:
                                metrics.tts_first_audio_ms = (now_perf - state["tts_started"]) * 1000.0
                            print(
                                f"[LATENCY] First TTS audio: "
                                f"{now_perf - turn_started:.3f}s"
                            )
                        state["bytes"] += len(chunk)
                        await websocket.send_bytes(chunk)

                llm_task = None
                tts_task = None
                sender_task = None

                try:
                    await send_json({"type": "ai_thinking", "turn_id": turn_id})
                    llm_started = time.perf_counter()

                    sender_task = asyncio.create_task(_audio_sender())
                    tts_task = asyncio.create_task(_tts_worker())
                    llm_task = asyncio.create_task(_llm_producer())

                    try:
                        await asyncio.wait_for(llm_task, timeout=VOICE_TURN_TIMEOUT_SECONDS)
                    except asyncio.CancelledError:
                        raise
                    except Exception as turn_err:
                        print(f"[VOICE] Turn orchestration failed/timed out ({type(turn_err).__name__}): {turn_err!r}")
                        if not llm_task.done():
                            llm_task.cancel()
                            with contextlib.suppress(BaseException):
                                await llm_task
                        if not generated_parts and not final_answer_holder[0]:
                            if isinstance(turn_err, RateLimitBusyError):
                                clip_key = "daily_limit" if turn_err.reason == "daily_limit" else "busy"
                                fb_text = get_manifest_text(clip_key, caller_language)
                                state["fallback_clip_key"] = clip_key
                            else:
                                fb_text = get_localized_prompt(ERROR_FALLBACK_PROMPTS, caller_language)
                                state["fallback_clip_key"] = "fallback"
                            final_answer_holder[0] = fb_text
                            generated_parts.append(fb_text)
                            await send_json({
                                "type": "text_delta",
                                "delta": fb_text,
                                "turn_id": turn_id,
                            })
                            await text_queue.put((fb_text, caller_language))
                    await text_queue.put(None)

                    answer = final_answer_holder[0] or "".join(generated_parts)
                    reply_language = reply_lang_holder[0]
                    metrics.text_done_ms = (time.perf_counter() - turn_started) * 1000.0

                    print(f"[LATENCY] Orchestration total: {time.perf_counter() - llm_started:.3f}s")

                    persisted_flag[0] = True
                    _spawn_bg(persist_message("assistant", answer))
                    schedule_memory_update(
                        str(current_user["user_id"]),
                        conversation_id,
                        transcript,
                        answer,
                    )

                    await send_json({
                        "type": "ai_response",
                        "response": answer,
                        "language": reply_language,
                        "turn_id": turn_id,
                    })

                    await tts_task
                    await sender_task
                    metrics.last_audio_ms = (time.perf_counter() - turn_started) * 1000.0

                    # Never end a turn silently if TTS failed to produce any bytes.
                    if state["bytes"] == 0:
                        clip_key = state.get("fallback_clip_key") or "fallback"
                        disk_pcm = load_prerecorded_pcm(clip_key, reply_language)
                        if disk_pcm:
                            state["bytes"] += len(disk_pcm)
                            await websocket.send_bytes(disk_pcm)
                        else:
                            pre_chunks = get_pre_synth_chunks("error", reply_language)
                            for ch in pre_chunks:
                                state["bytes"] += len(ch)
                                await websocket.send_bytes(ch)

                    print(f"[LATENCY] Total turn: {time.perf_counter() - turn_started:.3f}s")

                    if state["started_at"] is not None:
                        audio_seconds = state["bytes"] / (SAMPLE_RATE * 2)
                        elapsed = time.monotonic() - state["started_at"]
                        await asyncio.sleep(
                            max(0.0, audio_seconds - elapsed) + SETTLE_SECONDS
                        )

                except asyncio.CancelledError:
                    for t in (llm_task, tts_task, sender_task):
                        if t is not None and not t.done():
                            t.cancel()
                    for q in (text_queue, audio_queue):
                        while not q.empty():
                            with contextlib.suppress(asyncio.QueueEmpty):
                                q.get_nowait()
                    await asyncio.gather(
                        *(t for t in (llm_task, tts_task, sender_task) if t is not None),
                        return_exceptions=True,
                    )
                    if not persisted_flag[0]:
                        partial = " ".join(actually_spoken).strip()
                        if partial:
                            _spawn_bg(persist_message("assistant", f"{partial} [interrupted]"))
                    print("Current AI response cancelled")
                    raise

                finally:
                    metrics.total_ms = (time.perf_counter() - turn_started) * 1000.0
                    metrics.log_json()
                    print(f"[CAPACITY] {json.dumps(get_capacity_state().snapshot())}", flush=True)
                    reset_turn_metrics(metrics_token)

                    audio_playing.clear()
                    speaking.clear()

                    with contextlib.suppress(Exception):
                        await send_json({"type": "ai_done", "turn_id": turn_id})

            async def turn_worker():

                nonlocal current_turn_task

                while True:

                    transcript, language, stt_ms, canned_reply, selection = (
                        await turn_queue.get()
                    )

                    # Coalesce rapid split-sentence STT fragments (e.g. caller paused mid-sentence)
                    if canned_reply is None and selection is None and transcript:
                        while True:
                            last_word = (
                                transcript.rstrip(" .,!?।॥").split()[-1].lower()
                                if transcript.rstrip(" .,!?।॥").split()
                                else ""
                            )
                            coalesce_wait = 1.15 if last_word in _TRAILING_INCOMPLETE_WORDS else 0.65
                            try:
                                next_item = await asyncio.wait_for(
                                    turn_queue.get(), timeout=coalesce_wait
                                )
                            except asyncio.TimeoutError:
                                break
                            n_text, n_lang, n_stt, n_canned, n_sel = next_item
                            if n_canned is not None or n_sel is not None:
                                await turn_queue.put(next_item)
                                break
                            if n_text:
                                left = transcript.rstrip()
                                if left.endswith("."):
                                    left = left[:-1].rstrip()
                                transcript = f"{left} {n_text.lstrip()}".strip()
                            if n_lang:
                                language = n_lang
                            if n_stt is not None:
                                stt_ms = n_stt

                    guard_status = session_guard.check_and_record()
                    if guard_status == "too_fast" and canned_reply is None:
                        # Brief cooldown wait instead of dropping natural speech fragments
                        await asyncio.sleep(0.55)
                        guard_status = session_guard.check_and_record()
                    if guard_status == "duration_exceeded":
                        bye_text = get_manifest_text("goodbye", language)
                        await send_json({
                            "type": "ai_response",
                            "response": bye_text,
                            "language": language,
                            "session_ended": "max_duration",
                        })
                        pcm = load_prerecorded_pcm("goodbye", language)
                        if pcm:
                            await websocket.send_bytes(pcm)
                        await send_json({"type": "ai_done"})
                        with contextlib.suppress(Exception):
                            await websocket.close(code=1000, reason="Max call duration reached")
                        return
                    if guard_status == "too_fast" and canned_reply is None:
                        canned_reply = "Please wait a moment before speaking again."

                    try:

                        # Create a separate task so that
                        # interrupt_ai() can cancel it.
                        current_turn_task = (
                            asyncio.create_task(
                                handle_turn(
                                    transcript,
                                    language,
                                    stt_ms,
                                    canned_reply,
                                    selection,
                                )
                            )
                        )

                        await current_turn_task

                    except asyncio.CancelledError:

                        # If the worker itself is being shut down, let the
                        # cancellation through. Swallowing it would leave
                        # this loop alive and hang the session cleanup.
                        if asyncio.current_task().cancelling():
                            raise

                        # Otherwise only the AI turn was cancelled (barge-in).
                        print(
                            "AI turn cancelled"
                        )

                    except Exception as error:

                        print(
                            "Turn error:",
                            repr(error),
                        )

                        speaking.clear()

                        # -----------------------------------------
                        # AI FALLBACK
                        # -----------------------------------------

                        await send_json({
                            "type": "fallback",
                            **({"turn_id": current_turn_id} if current_turn_id else {}),
                            "message": (
                                "I'm sorry, "
                                "I'm having trouble "
                                "processing that right now. "
                                "Could you please try again?"
                            ),
                        })

                    finally:

                        current_turn_task = None

            tasks = [
                asyncio.create_task(
                    mic_to_stt()
                ),
                asyncio.create_task(
                    stt_to_queue()
                ),
                asyncio.create_task(
                    turn_worker()
                ),
            ]

            try:

                await asyncio.wait(
                    tasks,
                    return_when=asyncio.FIRST_EXCEPTION,
                )

                for task in tasks:

                    if task.cancelled():
                        continue

                    # asyncio.wait() returns as soon as the FIRST
                    # exception is raised, so sibling tasks can still
                    # be pending. Calling .exception() on a pending
                    # task raises InvalidStateError, which would mask
                    # the original failure - cancel instead.
                    if not task.done():
                        task.cancel()
                        continue

                    error = task.exception()

                    if isinstance(
                        error,
                        WebSocketDisconnect,
                    ):
                        continue

                    if error is not None:
                        raise error

            finally:
                tts_warmup.cancel()

                if flush_debounce_task is not None and not flush_debounce_task.done():
                    flush_debounce_task.cancel()

                if current_turn_task is not None and not current_turn_task.done():
                    current_turn_task.cancel()

                for task in tasks:
                    task.cancel()

                cleanup_tasks = [tts_warmup, *tasks]
                if current_turn_task is not None:
                    cleanup_tasks.append(current_turn_task)

                await asyncio.gather(
                    *cleanup_tasks,
                    return_exceptions=True,
                )
        finally:
            with contextlib.suppress(Exception):
                await stt_client.close()

    except WebSocketDisconnect:

        print(
            "Browser disconnected"
        )

    except Exception as error:

        print(
            "Voice error:",
            repr(error),
        )

        # Tell the browser WHY the session died instead of
        # letting it show an empty WebSocket error.
        with contextlib.suppress(Exception):
            await websocket.send_text(
                json.dumps({
                    "type": "error",
                    "message": (
                        "Voice service is unavailable."
                    ),
                })
            )
    finally:
        await cap_state.release_call_slot()
        if conversation_id:
            with contextlib.suppress(Exception):
                await flush_conversation_checkpoint(conversation_id)
            try:
                await run_in_threadpool(
                    end_conversation,
                    conversation_id,
                    str(current_user["user_id"]),
                )
            except Exception as error:
                print("Could not end conversation:", repr(error))


async def authenticate_websocket(
    websocket: WebSocket
):
    # Read the HttpOnly session cookie.
    session_id = websocket.cookies.get(SESSION_COOKIE_NAME)

    if not session_id:
        return None

    # Validate the session using Redis.
    session_data = await get_session(session_id)

    if not session_data:
        return None

    return {
        "user_id": session_data.get("user_id"),
        "name": session_data.get("name"),
        "email": session_data.get("email"),
        "role": session_data.get("role", "user"),
    }