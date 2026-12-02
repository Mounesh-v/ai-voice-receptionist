from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from middleware.auth import AuthenticatedUser, require_authenticated_user
from services.orchestrator import run_turn

router = APIRouter()

_LANGUAGE_NAMES = {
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


class ChatRequest(BaseModel):
    transcript: str = Field(
        default="",
        description="The caller's message (can be empty when selecting a suggestion chip)",
    )
    conversation_id: str | None = None
    language: str | None = "en-IN"
    selection: Optional[dict[str, str]] = None


class ChatResponse(BaseModel):
    response: str
    reply_language: str = "en-IN"
    route: str = ""
    conversation_id: str = ""
    ui_events: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: AuthenticatedUser = Depends(require_authenticated_user),
):
    if not (request.transcript or "").strip() and not request.selection:
        raise HTTPException(
            status_code=422,
            detail="Either transcript or selection must be provided.",
        )

    try:
        lang = request.language or "en-IN"
        lang_name = _LANGUAGE_NAMES.get(lang, "English")
        conv_id = request.conversation_id or f"text_{current_user.user_id}"

        result = await run_turn(
            user_id=current_user.user_id,
            conversation_id=conv_id,
            language=lang,
            language_name=lang_name,
            transcript=request.transcript or "",
            user_name=current_user.name or "",
            user_email=current_user.email or "",
            user_role=current_user.role or "patient",
            selection=request.selection,
        )

        answer = result.get("response") or "I am here to assist you with our hospital services."
        reply_lang = result.get("reply_language") or lang
        ui_events = result.get("ui_events") or []
        route = str(result.get("route") or "")

        return ChatResponse(
            response=answer,
            reply_language=reply_lang,
            route=route,
            conversation_id=conv_id,
            ui_events=ui_events,
        )

    except Exception as error:
        print("Chat API error:", repr(error))
        raise HTTPException(
            status_code=500,
            detail=str(error),
        )
