from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from middleware.auth import AuthenticatedUser, require_authenticated_user
from services.text_to_speech import generate_speech


router = APIRouter()


class TTSRequest(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        max_length=1500,
        description="Text to convert into speech"
    )


@router.post("/tts")
async def text_to_speech(
    request: TTSRequest,
    current_user: AuthenticatedUser = Depends(require_authenticated_user),
):

    try:
        audio = await generate_speech(request.text)

        return Response(
            content=audio,
            media_type="audio/wav",
        )

    except Exception as error:
        print("TTS error:", repr(error))

        raise HTTPException(
            status_code=502,
            detail="Text-to-speech service is unavailable."
        )