"""Two-mode concurrency load test for the AI Voice Receptionist capacity guards.

Mode A (default, zero API cost):
    Stub LLM + stub TTS simulating realistic latency (~450ms LLM, ~220ms TTS)
    and x-ratelimit-* headers for N=1, 3, 5, 10 concurrent callers.
    Usage: python Test/benchmarks/load_test.py

Mode B (opt-in real APIs, N=1 and N=3, 3 turns each):
    Prints estimated Groq tokens/requests & Sarvam chars and requires --confirm-real.
    Usage: python Test/benchmarks/load_test.py --real --confirm-real
"""

from __future__ import annotations

import argparse
import asyncio
import math
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from limits_config import MAX_ACTIVE_CALLS
from services.rate_limiter import RateLimitBusyError, SessionRateGuard, get_capacity_state


def _percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f, c = math.floor(k), math.ceil(k)
    if f == c:
        return round(s[int(k)], 2)
    return round(s[f] * (c - k) + s[c] * (k - f), 2)


async def _simulate_stub_caller(caller_idx: int, turns: int) -> dict:
    cap = get_capacity_state()
    if not await cap.try_acquire_call_slot():
        return {"admitted": False, "turns": 0, "ok": 0, "busy": 0, "ttfas": []}

    guard = SessionRateGuard(min_interval_s=0.1)
    ok = 0
    busy = 0
    ttfas: list[float] = []
    try:
        for _ in range(turns):
            t0 = time.perf_counter()
            guard.check_and_record()
            try:
                async with cap.acquire_llm_budget(estimated_tokens=550):
                    await asyncio.sleep(0.45)  # Simulated Groq TTFB + gen
                    cap.record_actual_tokens(520, estimated_tokens=550)
                await asyncio.sleep(0.22)  # Simulated Sarvam TTS first audio
                ttfas.append((time.perf_counter() - t0) * 1000.0)
                ok += 1
            except RateLimitBusyError:
                await asyncio.sleep(0.02)  # Pre-recorded busy clip
                ttfas.append((time.perf_counter() - t0) * 1000.0)
                busy += 1
    finally:
        await cap.release_call_slot()

    return {"admitted": True, "turns": turns, "ok": ok, "busy": busy, "ttfas": ttfas}


async def run_mode_a(levels: list[int], turns_per_caller: int = 3) -> None:
    print(f"=== MODE A (STUB, 0 API COST) | MAX_ACTIVE_CALLS={MAX_ACTIVE_CALLS} ===")
    for n in levels:
        results = await asyncio.gather(*(_simulate_stub_caller(i, turns_per_caller) for i in range(n)))
        admitted = sum(1 for r in results if r["admitted"])
        rejected = n - admitted
        total_turns = sum(r["turns"] for r in results)
        ok_turns = sum(r["ok"] for r in results)
        busy_turns = sum(r["busy"] for r in results)
        all_ttfa = [x for r in results for x in r["ttfas"]]
        succ_rate = round((ok_turns / total_turns) * 100.0, 1) if total_turns else 0.0
        busy_rate = round((busy_turns / total_turns) * 100.0, 1) if total_turns else 0.0
        print(
            f"  N={n:2d}: admitted={admitted}/{n} rejected={rejected} "
            f"success_rate={succ_rate}% busy_fallback={busy_rate}% "
            f"ttfa_p50={_percentile(all_ttfa, 50)}ms ttfa_p95={_percentile(all_ttfa, 95)}ms"
        )


def run_mode_b(confirm_real: bool) -> None:
    # N=1 (3 turns) + N=3 (3 turns each) = 12 turns total
    est_turns = 12
    est_llm_turns = 8  # excluding deterministic greeting/availability
    est_groq_reqs = est_llm_turns
    est_groq_tokens = est_llm_turns * 550
    est_sarvam_chars = est_turns * 95
    print("=== MODE B (REAL APIs: N=1 and N=3, 3 turns each) ===")
    print(f"Estimated cost: ~{est_groq_reqs} Groq requests (~{est_groq_tokens} tokens), ~{est_sarvam_chars} Sarvam TTS chars.")
    if not confirm_real:
        print("ABORTED: pass --confirm-real to execute live API calls.")
        return

    from fastapi.testclient import TestClient
    from main import app

    prompts = [
        "Hello",
        "What are the hospital's visiting hours and emergency department timings?",
        "Which cardiologists are available tomorrow?",
    ]
    with TestClient(app) as client:
        email = f"load-{uuid.uuid4().hex[:8]}@example.com"
        pw = "LoadTest!12345"
        client.post("/api/auth/register", json={"name": "Load User", "email": email, "password": pw})
        client.post("/api/auth/login", json={"email": email, "password": pw})
        for n in (1, 3):
            print(f"Running live N={n} ...")
            for idx in range(n):
                with client.websocket_connect("/api/voice?lang=en-IN") as ws:
                    for p in prompts:
                        ws.send_text(f'{{"type": "text_input", "text": "{p}"}}')
                        while True:
                            msg = ws.receive()
                            if "text" in msg and '"ai_done"' in msg["text"]:
                                break
            print(f"  Completed N={n}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", action="store_true", help="Run Mode B against real Groq/Sarvam APIs")
    parser.add_argument("--confirm-real", action="store_true", help="Required confirmation for Mode B")
    args = parser.parse_args()
    if args.real:
        run_mode_b(args.confirm_real)
    else:
        asyncio.run(run_mode_a([1, 3, 5, 10]))


if __name__ == "__main__":
    main()
