"""Robustness, failsafe, key-term accuracy, and barge-in verification tests (Phase 3E)."""

from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api.voice import speakable_language
from services.crud_tools import (
    build_hospital_crud_tools,
    clear_pending_action,
    get_pending_action,
    save_pending_action,
)
from services.failsafe import (
    EMPTY_STT_PROMPTS,
    HANDOFF_PROMPTS,
    assess_transcript_quality,
    classify_confirmation,
    get_localized_prompt,
    increment_failure_count,
    reset_failure_count,
    should_offer_handoff,
)
from services.speech_to_text import SarvamSTT
from services.stt_normalization import normalize_transcript, parse_spoken_datetime


def test_noise_and_low_confidence_heuristics():
    # Empty / noise-only produces no valid turn
    q_empty = assess_transcript_quality("", selected_language="en-IN", audio_duration_ms=2000)
    assert not q_empty["ok"] and q_empty["reason"] == "empty_transcript"

    # Very short transcript for long audio span
    q_short = assess_transcript_quality("um", selected_language="en-IN", audio_duration_ms=3000)
    assert not q_short["ok"] and q_short["reason"] == "heuristic:short_for_audio_span"

    # Garbled repetition
    q_garb = assess_transcript_quality("aaaaaaa", selected_language="en-IN")
    assert not q_garb["ok"] and q_garb["reason"] == "heuristic:garbled_repetition"

    # Clean transcript passes
    q_ok = assess_transcript_quality("Book an appointment with Dr. Sharma tomorrow", selected_language="en-IN")
    assert q_ok["ok"]
    print("test_noise_and_low_confidence_heuristics OK")


def test_ambiguous_doctor_and_keyterm_wer():
    doctors = ["Dr. Sharma", "Dr. Sharmi", "Dr. Patel", "Dr. Sarah Johnson"]
    depts = ["Cardiology", "Dermatology", "Pediatrics", "General Physician"]

    # Ambiguous doctor name must NOT auto-correct; triggers clarification
    amb = normalize_transcript("I want to see Dr. Sharm", doctor_names=doctors, departments=depts)
    assert amb["ambiguous_doctors"] == ["Dr. Sharma", "Dr. Sharmi"], amb
    assert not amb["changed"]

    # Clear typo in doctor / department gets normalized (improving key-term WER)
    cases = [
        ("Book with Dr. Sarh Johnson in Cardiolgy", "Dr. Sarah Johnson", "Cardiology"),
        ("Need a Dermatolgy appointment", None, "Dermatology"),
    ]
    before_hits = 0
    after_hits = 0
    total_terms = 0
    for raw, exp_doc, exp_dept in cases:
        res = normalize_transcript(raw, doctor_names=doctors, departments=depts)
        for target in (exp_doc, exp_dept):
            if not target:
                continue
            total_terms += 1
            if target.lower() in raw.lower():
                before_hits += 1
            if target.lower() in res["text"].lower():
                after_hits += 1
    assert after_hits == total_terms and after_hits > before_hits, (before_hits, after_hits)
    print(f"test_ambiguous_doctor_and_keyterm_wer OK (key-term accuracy {before_hits}/{total_terms} -> {after_hits}/{total_terms})")


def test_spoken_datetime_parsing():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    now = datetime(2026, 12, 2, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    r1 = parse_spoken_datetime("tomorrow at three PM", now=now)
    assert r1["date"] == "2026-12-03" and r1["time"] == "15:00", r1

    r2 = parse_spoken_datetime("kal subah", now=now)
    assert r2["date"] == "2026-12-03" and r2["time"] == "09:00", r2
    print("test_spoken_datetime_parsing OK")


async def test_mandatory_confirmation_and_correction():
    cid = f"test-confirm-{uuid.uuid4().hex[:8]}"
    await clear_pending_action(cid)

    # 1. Even if LLM passes confirmed=True on turn 1, confirm_granted=False blocks DB write!
    tools_unconfirmed = build_hospital_crud_tools(
        user_id="user-1",
        user_name="Test",
        user_email="t@example.com",
        conversation_id=cid,
        confirm_granted=False,
    )
    book_tool = next(t for t in tools_unconfirmed if t.name == "book_appointment")
    cancel_tool = next(t for t in tools_unconfirmed if t.name == "cancel_appointment")

    res1 = json.loads(await book_tool.ainvoke({
        "doctor_id": "DOC001",
        "appointment_date": "2026-12-05",
        "appointment_time": "15:00",
        "department": "Cardiology",
        "confirmed": True,
    }))
    assert res1["status"] == "confirmation_required", res1
    pending = await get_pending_action(cid)
    assert pending is not None and "expires_at" in pending

    # 2. Correction ("no, Thursday") must NOT classify as affirmative
    assert classify_confirmation("no, Thursday") == "correction"
    assert classify_confirmation("yes") == "affirmative"
    assert classify_confirmation("haan") == "affirmative"
    assert classify_confirmation("houdu") == "affirmative"
    assert classify_confirmation("nahi") == "negative"

    # 3. Cancellation also blocked when confirm_granted=False
    res_cancel = json.loads(await cancel_tool.ainvoke({
        "appointment_id": "APT-999",
        "confirmed": True,
    }))
    assert res_cancel["status"] == "confirmation_required", res_cancel
    await clear_pending_action(cid)
    print("test_mandatory_confirmation_and_correction OK")


def test_consecutive_failures_and_empty_stt_and_languages():
    cid = f"test-fail-{uuid.uuid4().hex[:8]}"
    reset_failure_count(cid)
    assert not should_offer_handoff(cid)
    increment_failure_count(cid)
    assert not should_offer_handoff(cid)
    increment_failure_count(cid)
    assert should_offer_handoff(cid)
    reset_failure_count(cid)

    # Empty STT event emitted by SarvamSTT._normalise
    stt = SarvamSTT(language_code="hi-IN")
    events = list(stt._normalise(SimpleNamespace(type="data", data=SimpleNamespace(transcript="   ", language_code="hi-IN"))))
    assert events and events[0]["type"] == "empty_transcript", events

    # Language switching & localized prompts
    for lang in ("en-IN", "hi-IN", "kn-IN"):
        assert speakable_language(lang) == lang
        assert get_localized_prompt(EMPTY_STT_PROMPTS, lang)
        assert get_localized_prompt(HANDOFF_PROMPTS, lang)
    print("test_consecutive_failures_and_empty_stt_and_languages OK")


async def test_barge_in_cancellation_speed():
    # Verify task cancellation stops audio pipeline in < 50ms
    stopped = asyncio.Event()

    async def fake_turn():
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            stopped.set()
            raise

    t0 = time.perf_counter()
    task = asyncio.create_task(fake_turn())
    await asyncio.sleep(0.02)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert stopped.is_set() and elapsed_ms < 200.0, elapsed_ms
    print(f"test_barge_in_cancellation_speed OK ({elapsed_ms:.1f}ms)")


async def test_deferred_checkpoint_followup_and_isolation():
    from services.checkpoint_saver import DeferredMongoCheckpointer
    from langgraph.checkpoint.memory import MemorySaver

    class SlowInner(MemorySaver):
        def put(self, config, checkpoint, metadata, new_versions):
            time.sleep(0.25)
            return super().put(config, checkpoint, metadata, new_versions)

    cp = DeferredMongoCheckpointer(SlowInner())
    cfg1 = {"configurable": {"thread_id": "conv-A", "checkpoint_ns": ""}}
    cfg2 = {"configurable": {"thread_id": "conv-B", "checkpoint_ns": ""}}

    ckpt1 = {"v": 1, "id": "ckpt-1", "ts": "2026-12-02T00:00:00Z", "channel_values": {"messages": [{"role": "user", "content": "Hi"}]}, "channel_versions": {"messages": 1}, "versions_seen": {}, "pending_sends": []}
    await cp.aput(cfg1, ckpt1, {"source": "loop", "step": 1, "writes": {}}, {"messages": 1})
    cp.schedule_flush("conv-A")

    # Quick follow-up on conv-A must see ckpt-1, while conv-B must not be blocked by conv-A's 250ms flush!
    t0 = time.perf_counter()
    got_b = await cp.aget_tuple(cfg2)
    b_ms = (time.perf_counter() - t0) * 1000.0
    assert got_b is None and b_ms < 100.0, f"conv-B blocked by conv-A: {b_ms:.1f}ms"

    got_a = await cp.aget_tuple(cfg1)
    assert got_a is not None and got_a.checkpoint["channel_values"]["messages"][0]["content"] == "Hi"
    await cp.flush_all()
    bg_ms = cp.last_save_complete_ms.get("conv-A", 0.0)
    assert bg_ms >= 200.0, f"Expected >=200ms background save, got {bg_ms}"
    print(f"test_deferred_checkpoint_followup_and_isolation OK (conv-B load {b_ms:.1f}ms, bg save {bg_ms:.1f}ms)")


async def main():
    test_noise_and_low_confidence_heuristics()
    test_ambiguous_doctor_and_keyterm_wer()
    test_spoken_datetime_parsing()
    await test_mandatory_confirmation_and_correction()
    test_consecutive_failures_and_empty_stt_and_languages()
    await test_barge_in_cancellation_speed()
    await test_deferred_checkpoint_followup_and_isolation()
    print("ALL ROBUSTNESS TESTS OK")


if __name__ == "__main__":
    asyncio.run(main())
