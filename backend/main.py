import sys

# Windows consoles/redirects default to cp1252, so printing a
# transcript in Hindi, Kannada, Tamil, etc. would raise
# UnicodeEncodeError and kill the whole voice session. Force UTF-8
# with replacement so logging can never crash a request.
for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.voice import router as voice_router
from api.chat import router as chat_router
from api.tts import router as tts_router
from api.auth import router as auth_router
from api.admin import router as admin_router
from api.doctors import router as doctors_router
from api.appointments import router as appointments_router
from api.customers import router as customers_router
from api.settings import router as settings_router
from database.redis import close_redis

# For RAG API
from api.documents import router as documents_router

# Strong references for fire-and-forget warmup tasks (avoids GC).
_background_tasks: set[asyncio.Task] = set()


def _spawn(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize all clients and warm external connections once at startup."""
    from config import GROQ_API_KEY, GROQ_MODEL, RAG_DEFAULT_BUSINESS_ID
    from database.redis import get_redis_client
    from services.embeddings import generate_embeddings, pre_warm_faq_embeddings
    from services.memory import semantic
    from services.orchestrator import _get_graph, flush_all_checkpoints
    from services.vector_store import init_vector_store, search_chunks

    try:
        await get_redis_client()
    except Exception as error:
        print("Redis warmup failed:", repr(error))

    try:
        from services.stt_normalization import refresh_hospital_keyterms
        refresh_hospital_keyterms()
    except Exception as error:
        print("Keyterms warmup skipped:", repr(error))

    try:
        _get_graph()
    except Exception as error:
        print("Graph warmup failed:", repr(error))

    def _warm_vector_stores():
        init_vector_store()
        try:
            semantic._ensure_collection()
        except Exception as error:
            print("Memory collection warmup failed:", repr(error))
        try:
            from services.semantic_doctor_search import (
                sync_doctors_to_qdrant,
                sync_hospital_info_to_qdrant,
            )
            sync_doctors_to_qdrant(force=False)
            sync_hospital_info_to_qdrant(RAG_DEFAULT_BUSINESS_ID, force=False)
        except Exception as error:
            print("Semantic doctor/hospital Qdrant sync skipped:", repr(error))
        try:
            pre_warm_faq_embeddings()
            vec = generate_embeddings(["warmup"])[0]
            if RAG_DEFAULT_BUSINESS_ID:
                search_chunks(vec, RAG_DEFAULT_BUSINESS_ID, limit=1)
        except Exception as error:
            print("Embedding/Qdrant warmup skipped:", repr(error))

    async def _warm_groq():
        if not GROQ_API_KEY:
            return
        try:
            from langchain_groq import ChatGroq
            warm_llm = ChatGroq(
                model=GROQ_MODEL,
                api_key=GROQ_API_KEY,
                temperature=0.0,
                max_tokens=5,
                request_timeout=5,
                max_retries=0,
            )
            await warm_llm.ainvoke([("human", "hi")])
        except Exception as error:
            print("Groq warmup skipped:", repr(error))

    async def _warm_tts_phrases():
        try:
            from services.failsafe import (
                EMPTY_STT_PROMPTS,
                ERROR_FALLBACK_PROMPTS,
                NOISY_CLARIFY_PROMPTS,
                warm_pre_synth_prompts,
            )
            from services.orchestrator import SOCIAL_REPLIES
            from services.text_to_speech import StreamingSpeech, warm_fixed_phrases

            phrases: dict[str, list[str]] = {
                "en-IN": [
                    ERROR_FALLBACK_PROMPTS["en-IN"],
                    EMPTY_STT_PROMPTS["en-IN"],
                    NOISY_CLARIFY_PROMPTS["en-IN"],
                ],
                "hi-IN": [ERROR_FALLBACK_PROMPTS["hi-IN"], EMPTY_STT_PROMPTS["hi-IN"], NOISY_CLARIFY_PROMPTS["hi-IN"]],
                "kn-IN": [ERROR_FALLBACK_PROMPTS["kn-IN"], EMPTY_STT_PROMPTS["kn-IN"], NOISY_CLARIFY_PROMPTS["kn-IN"]],
            }
            for kind_map in SOCIAL_REPLIES.values():
                for lang_code, lines in kind_map.items():
                    phrases.setdefault(lang_code, []).extend(lines)
            await warm_fixed_phrases(phrases)
            await warm_pre_synth_prompts(StreamingSpeech())
        except Exception as error:
            print("TTS phrase warmup skipped:", repr(error))

    # Run network-bound warmups concurrently in background so startup/health stays fast.
    _spawn(asyncio.to_thread(_warm_vector_stores))
    _spawn(_warm_groq())
    _spawn(_warm_tts_phrases())

    yield

    await flush_all_checkpoints()
    await close_redis()


app = FastAPI(
    title="AI Voice Receptionist for Hospitals",
    description="Backend API with Voice Receptionist, Authentication, and RBAC",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Teammate Voice router (Existing - DO NOT BREAK)
app.include_router(
    voice_router,
    prefix="/api"
)
app.include_router(chat_router, prefix="/api")
app.include_router(tts_router, prefix="/api")

# Authentication router (Auth, Sessions, RBAC)
app.include_router(
    auth_router,
    prefix="/api"
)

# Admin router (RBAC protected)
app.include_router(
    admin_router,
    prefix="/api"
)

# Appointment and customer management modules
app.include_router(appointments_router, prefix="/api")
app.include_router(customers_router, prefix="/api")
app.include_router(settings_router, prefix="/api")


#RAG module
app.include_router(
    documents_router,
    prefix="/api",
    tags=["Documents"],
)

#Getting Doctor ID
app.include_router(
    doctors_router,
    prefix="/api"
)


@app.get("/")
def home():
    return {
        "message": "AI Voice Receptionist API"
    }


@app.get("/health")
def health():
    return {
        "status": "ok"
    }