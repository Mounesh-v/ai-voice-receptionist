from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from middleware.auth import AuthenticatedUser, require_authenticated_user
from services.orchestrator import run_turn

router = APIRouter()


class ChatRequest(BaseModel):
    transcript: str = Field(
        ...,
        min_length=1,
        description="The caller's message"
    )
    conversation_id: str | None = None
    language: str | None = "en-IN"


class ChatResponse(BaseModel):
    response: str
    reply_language: str = "en-IN"


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: AuthenticatedUser = Depends(require_authenticated_user),
):
    try:
        conv_id = request.conversation_id or f"text_{current_user.user_id}"
        result = await run_turn(
            user_id=current_user.user_id,
            conversation_id=conv_id,
            language=request.language or "en-IN",
            language_name="English",
            transcript=request.transcript,
            user_name=current_user.name or "",
            user_email=current_user.email or "",
            user_role=current_user.role or "patient",
        )

        answer = result.get("response") or "I am here to assist you with our hospital services."
        reply_lang = result.get("reply_language") or "en-IN"

        return ChatResponse(response=answer, reply_language=reply_lang)

    except Exception as error:
        print("Chat API error:", error)
        raise HTTPException(
            status_code=500,
            detail=str(error)
        )