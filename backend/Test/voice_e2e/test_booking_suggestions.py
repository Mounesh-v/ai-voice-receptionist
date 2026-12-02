"""Unit tests for the suggestion-based booking flow (manual run only).

Run manually (never during static-check-only sessions):
    cd backend && .\venv\Scripts\python.exe Test\voice_e2e\test_booking_suggestions.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.booking_suggestions import (
    clear_booking_state,
    format_resume_line,
    get_booking_state,
    handle_booking_suggestion_turn,
    is_mid_booking_info_question,
    save_booking_state,
)


async def test_suggestion_flow_and_mid_booking_resume() -> None:
    conv_id = "test-sugg-conv-1"
    await clear_booking_state(conv_id)

    fake_docs = [
        {"id": "doc_1", "name": "Dr. Sarah Johnson", "specialization": "Cardiology", "qualification": "MD", "experience": 12},
        {"id": "doc_2", "name": "Dr. Raj Patel", "specialization": "Dermatology", "qualification": "MD", "experience": 8},
    ]

    def fake_avail(doc_id: str, appt_date, timezone_offset: str = "+05:30"):
        return {
            "doctor_id": doc_id,
            "date": appt_date.isoformat(),
            "slots": [
                {"start": f"{appt_date.isoformat()}T04:30:00+00:00", "available": True},  # 10:00 IST
                {"start": f"{appt_date.isoformat()}T05:00:00+00:00", "available": True},  # 10:30 IST
            ],
        }

    with patch("services.booking_suggestions._fetch_doctors_sync", return_value=fake_docs), \
         patch("services.booking_suggestions.get_doctor_availability", side_effect=fake_avail):
        # 1. Start booking -> doctor step with Dr. Sarah Johnson pre-selected
        r1 = await handle_booking_suggestion_turn(
            transcript="Book an appointment with a cardiologist",
            conversation_id=conv_id,
            user_id="u1",
            user_name="Test",
            user_email="t@example.com",
            user_role="patient",
            language="en-IN",
        )
        assert r1 and r1["events"][0]["stage"] == "doctor"
        assert r1["events"][0]["selected_id"] == "doc_0"

        # 2. Mid-booking info question -> preserves booking_state
        assert is_mid_booking_info_question("What are the visiting hours?")
        st_before = await get_booking_state(conv_id)
        assert st_before is not None and st_before["stage"] == "doctor"

        # 3. Tap doctor chip -> date step
        sugg_id = r1["events"][0]["suggestion_id"]
        r2 = await handle_booking_suggestion_turn(
            transcript="Selected: Dr. Sarah Johnson",
            conversation_id=conv_id,
            user_id="u1",
            user_name="Test",
            user_email="t@example.com",
            user_role="patient",
            language="en-IN",
            selection={"suggestion_id": sugg_id, "option_id": "doc_0"},
        )
        assert r2 and r2["events"][0]["stage"] == "date"

        # 4. Resume line check
        st_date = await get_booking_state(conv_id)
        assert "Dr. Sarah Johnson" in format_resume_line(st_date, "en-IN")

    await clear_booking_state(conv_id)
    print("test_suggestion_flow_and_mid_booking_resume OK")


if __name__ == "__main__":
    asyncio.run(test_suggestion_flow_and_mid_booking_resume())
