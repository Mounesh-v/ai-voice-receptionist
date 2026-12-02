"""Repeatable TTFA & per-stage benchmark for /api/voice (Phase 2 & Phase 6).

Replays 10 fixed utterances through the real /api/voice WebSocket pipeline
using FastAPI TestClient (including auth, MongoDB, Redis, LangGraph, Groq,
Qdrant/Gemini, and Sarvam TTS) and computes p50 / p95 per stage from [PERF]
JSON logs.

Usage (from backend/):
    python Test/benchmark_ttfa.py [--label baseline] [--out Test/baseline_metrics.json]
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
import uuid
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient
from main import app

UTTERANCES: list[dict[str, str]] = [
    {"name": "greeting", "lang": "en-IN", "text": "Hello"},
    {"name": "thanks", "lang": "en-IN", "text": "Thank you"},
    {
        "name": "rag_hospital_info",
        "lang": "en-IN",
        "text": "What are the hospital's visiting hours and emergency department timings?",
    },
    {
        "name": "doctor_availability",
        "lang": "en-IN",
        "text": "Which cardiologists are available tomorrow?",
    },
    {
        "name": "booking",
        "lang": "en-IN",
        "text": "I want to book an appointment with a General Physician tomorrow at 10 AM",
    },
    {
        "name": "cancellation",
        "lang": "en-IN",
        "text": "I want to cancel my appointment",
    },
    {
        "name": "followup",
        "lang": "en-IN",
        "text": "What did I just ask you about?",
    },
    {
        "name": "hindi",
        "lang": "hi-IN",
        "text": "नमस्ते, अस्पताल का समय क्या है?",
    },
    {
        "name": "kannada",
        "lang": "kn-IN",
        "text": "ನಮಸ್ಕಾರ, ಆಸ್ಪತ್ರೆಯ ಸಮಯ ಏನು?",
    },
    {
        "name": "rag_pharmacy_fees",
        "lang": "en-IN",
        "text": "Where is the pharmacy located and what are the consultation fees?",
    },
    {
        "name": "novel_uncached",
        "lang": "en-IN",
        "text": "Do you offer wheelchair assistance and ambulance pickup near the main gate?",
    },
]

STAGE_FIELDS = [
    "stt_ms",
    "intent_classification_ms",
    "intent_llm_ms",
    "checkpoint_load_ms",
    "checkpoint_save_ms",
    "checkpoint_save_complete_ms",
    "redis_ms",
    "mongo_ms",
    "tool_exec_ms",
    "whole_graph_ms",
    "graph_transition_ms",
    "tool_to_tts_handoff_ms",
    "embedding_ms",
    "qdrant_search_ms",
    "rag_embedding_ms",
    "rag_qdrant_search_ms",
    "memory_embedding_ms",
    "memory_qdrant_search_ms",
    "memory_search_ms",
    "llm_first_token_ms",
    "llm_first_content_token_ms",
    "llm_generation_ms",
    "llm_calls_count",
    "groq_retries",
    "groq_429s",
    "tts_first_audio_ms",
    "ttfa_ms",
    "end_of_speech_to_first_audio_ms",
    "text_done_ms",
    "last_audio_ms",
    "total_ms",
]


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return round(s[0], 2)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(s[int(k)], 2)
    return round(s[f] * (c - k) + s[c] * (k - f), 2)


class _Tee(io.TextIOBase):
    def __init__(self, orig):
        self.orig = orig
        self.buf = io.StringIO()

    def write(self, s):
        self.buf.write(s)
        return self.orig.write(s)

    def flush(self):
        self.orig.flush()


def run_benchmark(
    label: str,
    out_path: str | None,
    runs: int = 5,
    stt_runs: int = 2,
    pace_seconds: float = 20.0,
) -> dict:
    import time as _pace_time
    records: list[dict] = []

    with TestClient(app) as client:
        email = f"bench-{uuid.uuid4().hex[:8]}@example.com"
        password = "BenchUser!12345"
        r = client.post(
            "/api/auth/register",
            json={"name": "Bench User", "email": email, "password": password},
        )
        assert r.status_code == 201, r.text
        r = client.post(
            "/api/auth/login",
            json={"email": email, "password": password},
        )
        assert r.status_code == 200, r.text

        # Warm-up turn (excluded from p50/p95 stats).
        try:
            with client.websocket_connect("/api/voice?lang=en-IN") as ws:
                ws.send_text(json.dumps({"type": "text_input", "text": "Hello"}))
                while True:
                    msg = ws.receive()
                    if "text" in msg and msg["text"]:
                        data = json.loads(msg["text"])
                        if data.get("type") in ("ai_done", "error", "fallback"):
                            break
        except Exception as exc:
            print(f"[BENCH] Warm-up WS skipped: {exc!r}")

        # Keep one WS session per language (en-IN session carries followup context).
        by_lang: dict[str, list[dict[str, str]]] = {}
        for item in UTTERANCES:
            by_lang.setdefault(item["lang"], []).append(item)

        for run_idx in range(1, runs + 1):
            print(f"\n--- Run {run_idx}/{runs} ---")
            for lang, items in by_lang.items():
                ws_failed = False
                try:
                    with client.websocket_connect(f"/api/voice?lang={lang}") as ws:
                        for item in items:
                            tee = _Tee(sys.stdout)
                            audio_bytes = 0
                            ai_text = ""
                            ws_err = False
                            _NOVEL_QUESTIONS = [
                                "Do you offer wheelchair assistance and ambulance pickup near the main gate?",
                                "Are MRI and CT scan reports available online on Sundays?",
                                "Can family members stay overnight in the general ward?",
                                "Do you accept cashless health insurance for maternity admissions?",
                                "Is there a pediatric vaccination clinic open on Saturday mornings?",
                            ]
                            query_text = (
                                _NOVEL_QUESTIONS[(run_idx - 1) % len(_NOVEL_QUESTIONS)]
                                if item["name"] == "novel_uncached"
                                else item["text"]
                            )
                            with redirect_stdout(tee):
                                ws.send_text(
                                    json.dumps({"type": "text_input", "text": query_text})
                                )
                                while True:
                                    msg = ws.receive()
                                    if "bytes" in msg and msg["bytes"]:
                                        audio_bytes += len(msg["bytes"])
                                    elif "text" in msg and msg["text"]:
                                        data = json.loads(msg["text"])
                                        if data.get("type") == "ai_response":
                                            ai_text = data.get("response", "")
                                        elif data.get("type") in ("ai_done", "error", "fallback"):
                                            if data.get("type") == "error":
                                                ws_err = True
                                                print(f"[BENCH] WS ERROR for {item['name']}: {data}")
                                            break

                            if ws_err:
                                ws_failed = True
                                break

                            captured = tee.buf.getvalue()
                            perf_matches = re.findall(r"\[PERF\] (\{.*\})", captured)
                            perf = json.loads(perf_matches[-1]) if perf_matches else {}
                            perf["name"] = item["name"]
                            perf["lang"] = lang
                            perf["run"] = run_idx
                            perf["audio_bytes"] = audio_bytes
                            perf["response_len"] = len(ai_text)
                            perf["succeeded"] = audio_bytes > 0 and not ws_err
                            perf["text_succeeded"] = len(ai_text) > 0 and not ws_err
                            records.append(perf)
                            print(
                                f"[{item['name']:20s}] run={run_idx} lang={lang} route={perf.get('route','?'):14s} "
                                f"ttfa={perf.get('ttfa_ms')}ms text_done={perf.get('text_done_ms')}ms "
                                f"last_audio={perf.get('last_audio_ms')}ms llm_gen={perf.get('llm_generation_ms')}ms "
                                f"429s={perf.get('groq_429s',0)} audio={audio_bytes}B"
                            )
                            if pace_seconds > 0 and (perf.get("llm_calls_count") or 0) > 0:
                                _pace_time.sleep(pace_seconds)
                except Exception as exc:
                    ws_failed = True
                    print(f"[BENCH] WS session failed for {lang}: {exc!r}")

                if ws_failed:
                    import asyncio
                    import time as _time
                    from services.orchestrator import run_turn
                    from services.perf_metrics import reset_turn_metrics, start_turn_metrics
                    from services.text_to_speech import StreamingSpeech

                    async def _run_direct():
                        conv_id = str(uuid.uuid4())
                        uid = f"bench-{uuid.uuid4().hex[:8]}"
                        async with StreamingSpeech(lang) as tts:
                            for item in items:
                                t0 = _time.perf_counter()
                                metrics, tok = start_turn_metrics(conversation_id=conv_id, stt_ms=0.0)
                                audio_bytes = 0
                                ai_text = ""
                                tts_t0: float | None = None

                                async def _on_chunk(b: bytes):
                                    nonlocal audio_bytes
                                    if audio_bytes == 0:
                                        now = _time.perf_counter()
                                        metrics.ttfa_ms = (now - t0) * 1000.0
                                        if tts_t0 is not None:
                                            metrics.tts_first_audio_ms = (now - tts_t0) * 1000.0
                                    audio_bytes += len(b)

                                try:
                                    res = await run_turn(
                                        user_id=uid,
                                        conversation_id=conv_id,
                                        language=lang,
                                        language_name={"en-IN": "English", "hi-IN": "Hindi", "kn-IN": "Kannada"}.get(lang, "English"),
                                        transcript=item["text"],
                                        user_name="Bench User",
                                        user_email=email,
                                    )
                                    ai_text = res.get("response") or ""
                                    metrics.route = str(res.get("route") or "")
                                    tts_t0 = _time.perf_counter()
                                    try:
                                        await tts.speak(ai_text, _on_chunk, language_code=res.get("reply_language") or lang)
                                    except Exception as tts_exc:
                                        print(f"[BENCH] TTS failed for {item['name']}: {tts_exc!r}")
                                except Exception as turn_exc:
                                    print(f"[BENCH] Direct turn failed for {item['name']}: {turn_exc!r}")
                                finally:
                                    metrics.total_ms = (_time.perf_counter() - t0) * 1000.0
                                    perf = metrics.to_dict()
                                    metrics.log_json()
                                    reset_turn_metrics(tok)
                                    perf["name"] = item["name"]
                                    perf["lang"] = lang
                                    perf["run"] = run_idx
                                    perf["audio_bytes"] = audio_bytes
                                    perf["response_len"] = len(ai_text)
                                    records.append(perf)
                                    print(
                                        f"[{item['name']:20s}] run={run_idx} lang={lang} route={perf.get('route','?'):14s} "
                                        f"ttfa={perf.get('ttfa_ms')}ms intent_llm={perf.get('intent_llm_ms')}ms "
                                        f"llm_gen={perf.get('llm_generation_ms')}ms 429s={perf.get('groq_429s',0)} "
                                        f"tts_first={perf.get('tts_first_audio_ms')}ms audio={audio_bytes}B"
                                    )

                    asyncio.run(_run_direct())

        # Real-audio STT runs using Test/Audio/sample.wav (16kHz PCM16) if present.
        sample_wav = Path(__file__).resolve().parents[1] / "Audio" / "sample.wav"
        if stt_runs > 0 and sample_wav.exists():
            import wave
            with wave.open(str(sample_wav), "rb") as wf:
                raw_pcm = wf.readframes(wf.getnframes())
            silence_tail = b"\x00" * (16000 * 2)  # 1s silence for VAD end-of-speech
            pcm_stream = raw_pcm + silence_tail
            print(f"\n--- Real-Audio STT Runs ({stt_runs}x) ---")
            for idx in range(1, stt_runs + 1):
                try:
                    with client.websocket_connect("/api/voice?lang=en-IN") as ws:
                        tee = _Tee(sys.stdout)
                        audio_bytes = 0
                        with redirect_stdout(tee):
                            for off in range(0, len(pcm_stream), 3200):
                                ws.send_bytes(pcm_stream[off : off + 3200])
                            while True:
                                msg = ws.receive()
                                if "bytes" in msg and msg["bytes"]:
                                    audio_bytes += len(msg["bytes"])
                                elif "text" in msg and msg["text"]:
                                    data = json.loads(msg["text"])
                                    if data.get("type") in ("ai_done", "error", "fallback"):
                                        break
                        captured = tee.buf.getvalue()
                        perf_matches = re.findall(r"\[PERF\] (\{.*\})", captured)
                        if perf_matches:
                            perf = json.loads(perf_matches[-1])
                            perf["name"] = "real_audio_stt"
                            perf["lang"] = "en-IN"
                            perf["run"] = idx
                            perf["audio_bytes"] = audio_bytes
                            perf["succeeded"] = audio_bytes > 0
                            records.append(perf)
                            print(
                                f"[{'real_audio_stt':20s}] run={idx} stt_ms={perf.get('stt_ms')}ms "
                                f"ttfa={perf.get('ttfa_ms')}ms eos_to_audio={perf.get('end_of_speech_to_first_audio_ms')}ms audio={audio_bytes}B"
                            )
                            if pace_seconds > 0:
                                _pace_time.sleep(pace_seconds)
                except Exception as exc:
                    print(f"[BENCH] Real-audio STT run {idx} skipped/failed: {exc!r}")

    summary: dict[str, dict[str, float | None]] = {}
    for field in STAGE_FIELDS:
        vals = [float(r[field]) for r in records if r.get(field) is not None]
        summary[field] = {
            "count": len(vals),
            "p50": percentile(vals, 50),
            "p95": percentile(vals, 95),
        }

    total_turns = len(records)
    succeeded_turns = sum(1 for r in records if (r.get("audio_bytes") or 0) > 0)
    text_succeeded_turns = sum(1 for r in records if (r.get("response_len") or 0) > 0)
    success_rate = round((succeeded_turns / total_turns) * 100.0, 2) if total_turns else 0.0
    text_success_rate = round((text_succeeded_turns / total_turns) * 100.0, 2) if total_turns else 0.0

    per_turn_type: dict[str, dict] = {}
    for r in records:
        per_turn_type.setdefault(r.get("name", "unknown"), []).append(r)

    per_type_summary: dict[str, dict] = {}
    for tname, trows in per_turn_type.items():
        tsucc = sum(1 for x in trows if (x.get("audio_bytes") or 0) > 0)
        ttfa_vals = [float(x["ttfa_ms"]) for x in trows if x.get("ttfa_ms") is not None]
        eos_vals = [float(x["end_of_speech_to_first_audio_ms"]) for x in trows if x.get("end_of_speech_to_first_audio_ms") is not None]
        td_vals = [float(x["text_done_ms"]) for x in trows if x.get("text_done_ms") is not None]
        la_vals = [float(x["last_audio_ms"]) for x in trows if x.get("last_audio_ms") is not None]
        per_type_summary[tname] = {
            "count": len(trows),
            "success_rate_pct": round((tsucc / len(trows)) * 100.0, 2),
            "ttfa_p50_ms": percentile(ttfa_vals, 50),
            "ttfa_p95_ms": percentile(ttfa_vals, 95),
            "eos_to_first_audio_p50_ms": percentile(eos_vals, 50),
            "text_done_p50_ms": percentile(td_vals, 50),
            "last_audio_p50_ms": percentile(la_vals, 50),
        }

    print(
        f"\n=== {label.upper()} SUMMARY (p50 / p95 ms) | "
        f"audio_success={success_rate}% ({succeeded_turns}/{total_turns}) | "
        f"text_success={text_success_rate}% ({text_succeeded_turns}/{total_turns}) ==="
    )
    for field, stats in summary.items():
        if stats["count"]:
            print(f"  {field:32s}: p50={stats['p50']}  p95={stats['p95']}  (n={stats['count']})")

    print("\n--- Per Turn Type ---")
    for tname, ts in per_type_summary.items():
        print(
            f"  {tname:22s}: ok={ts['success_rate_pct']}% ttfa_p50={ts['ttfa_p50_ms']}ms "
            f"text_done_p50={ts['text_done_p50_ms']}ms last_audio_p50={ts['last_audio_p50_ms']}ms (n={ts['count']})"
        )

    payload = {
        "label": label,
        "success_rate_pct": success_rate,
        "succeeded_turns": succeeded_turns,
        "total_turns": total_turns,
        "records": records,
        "summary": summary,
        "per_turn_type": per_type_summary,
    }
    if out_path:
        Path(out_path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nSaved {out_path}")
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--out", default="Test/baseline_metrics.json")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--stt-runs", type=int, default=2)
    parser.add_argument("--pace-seconds", type=float, default=20.0)
    args = parser.parse_args()
    run_benchmark(args.label, args.out, runs=args.runs, stt_runs=args.stt_runs, pace_seconds=args.pace_seconds)
