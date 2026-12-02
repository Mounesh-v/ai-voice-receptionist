# AI Voice Receptionist

An AI-powered voice receptionist for hospitals and businesses. Handles real-time, multilingual voice conversations (English + 10 Indian languages), answers questions using a Retrieval-Augmented Generation (RAG) system built on indexed business documents, and manages patient appointments through a continuous, hands-free voice interface — plus a full patient portal and admin dashboard.

> **Design Credits:** Frontend UI system guided by [unslop](https://github.com/heydamir/unslop) by Damir Sokolovsky ([@heydamir](https://x.com/heydamir)), licensed under CC BY 4.0.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Tech Stack](#2-tech-stack)
3. [System Architecture](#3-system-architecture)
4. [Project Structure](#4-project-structure)
5. [Data Models](#5-data-models)
6. [Features and Workflows](#6-features-and-workflows)
7. [Installation and Setup](#7-installation-and-setup)
8. [Environment Variables](#8-environment-variables)
9. [Production Build and Deployment](#9-production-build-and-deployment)
10. [API Reference](#10-api-reference)
11. [Development Guidelines](#11-development-guidelines)

---

## 1. Project Overview

### Purpose

The AI Voice Receptionist replaces a human front-desk receptionist for hospitals and businesses. Callers speak naturally in their preferred language — the system listens continuously, understands context from indexed business documents, and responds with a synthesised voice in real time.

### Key Features

| Feature | Description |
|---|---|
| **Real-time voice conversation** | Continuous microphone streaming (16 kHz PCM16 via AudioWorklet) with sub-second response latency |
| **Multilingual voice** | 11 languages: English, Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Punjabi, Odia |
| **Barge-in interruption** | Caller can interrupt the AI mid-sentence (Sarvam VAD speech signals) and playback stops immediately |
| **RAG-powered answers** | Responses grounded in indexed business/hospital PDF documents (Qdrant + Gemini embeddings) |
| **Voice appointment agent** | Deterministic suggestion-based booking flow (doctor, date, time chips + voice) & LLM tool-calling CRUD agent |
| **Appointment management** | REST endpoints for slot availability, booking, cancellation, rescheduling with slot-conflict prevention |
| **Customer profiles** | Persistent patient profile storage (phone, address, DOB, emergency contact) |
| **Conversation history** | Every voice turn persisted to MongoDB (`conversations` + `conversation_messages`) |
| **Conversational memory** | LangGraph turn orchestrator with rolling per-user summaries, long-term facts, and semantic recall that survives across sessions |
| **Authentication & RBAC** | Session-based auth with `user` and `admin` roles (HttpOnly cookie, Redis-backed) |
| **Patient portal** | Eucalyptus & Warm Ivory UI: dashboard, live AI receptionist, booking, appointment history, profile, PDF-synced hospital info |
| **Admin dashboard** | Admins manage appointments, doctors, patients, knowledge base, reports, AI receptionist analytics, and settings |
| **Document indexing** | Upload PDFs that are chunked, embedded, stored in Qdrant, and synced to user-facing Hospital Information |

### Application Responsibilities

| Application | Responsibility |
|---|---|
| **Frontend (Next.js)** | Patient portal + admin dashboard, WebSocket voice client, audio capture/playback |
| **Backend (FastAPI)** | API gateway, voice pipeline orchestration, business logic, auth, RAG, appointment agent |
| **MongoDB** | Persistent storage for users, appointments, slots, profiles, doctors, conversations |
| **Redis** | Session storage with TTL-based expiry for stateless, scalable auth |
| **Qdrant** | Vector database for semantic search over indexed business documents |

---

## 2. Tech Stack

### Backend

| Category | Technology | Version / Notes |
|---|---|---|
| **Framework** | FastAPI | `>=0.115.0` |
| **Server** | Uvicorn | `>=0.30.0` — ASGI server with hot reload |
| **Language** | Python | 3.11+ recommended |
| **LLM** | Groq (via LangChain) | `langchain-groq>=1.1.0`, model: `openai/gpt-oss-120b` |
| **LLM Orchestration** | LangChain Core | `langchain-core>=1.8.5` |
| **Turn Orchestration** | LangGraph | `langgraph>=1.2.0` — StateGraph turn pipeline with MongoDB checkpointer |
| **Checkpointing** | LangGraph MongoDB | `langgraph-checkpoint-mongodb>=0.5.0` — durable per-conversation state |
| **Tokenization** | tiktoken | `>=0.14.0` — context budgeting (`o200k_base`) |
| **Speech-to-Text** | Sarvam AI | `sarvamai` SDK — streaming STT, model `saaras:v4`, 16 kHz, VAD signals for barge-in |
| **Text-to-Speech** | Sarvam AI | `sarvamai>=0.1.49` — model `bulbul:v3`, speaker `ishita` (default), linear PCM @ 24 kHz |
| **Embeddings** | Google Gemini | `google-genai`, model: `gemini-embedding-2`, 768 dimensions |
| **Vector Database** | Qdrant | `qdrant-client>=1.12.0` — Cloud or self-hosted, cosine similarity (`business_documents` & `conversation_memories`) |
| **Primary Database** | MongoDB | `pymongo[srv]>=4.8.0` |
| **Cache / Sessions** | Redis | `redis>=5.0.0` async client; falls back to `fakeredis>=2.25.0` in dev |
| **Password Hashing** | bcrypt | `>=4.2.0`, 12 rounds |
| **Data Validation** | Pydantic v2 | `>=2.8.0` |
| **PDF Processing** | PyMuPDF | `pymupdf>=1.28.2` |
| **Text Splitting** | LangChain Text Splitters | `langchain-text-splitters>=1.1.3` |
| **Fuzzy Matching** | RapidFuzz | `>=3.0.0` — deterministic doctor/option matching & STT normalization |
| **HTTP Client** | HTTPX | `>=0.27.0` |
| **WebSockets** | websockets | `>=13.0` |
| **Config** | python-dotenv | `>=1.0.0` |

> **Note:** `requirements.txt` still carries legacy entries (`deepgram-sdk`, `faster-whisper`, `chromadb`) from the previous voice stack. The live pipeline uses `sarvamai>=0.1.49`.

### Frontend

| Category | Technology | Version / Notes |
|---|---|---|
| **Framework** | Next.js | `16.3.5` (App Router) |
| **Language** | JavaScript (portal) + TypeScript (admin, `lib/`, `types/`) | React 19 |
| **UI Library** | React | `19.2.8` |
| **Styling & Theme** | Tailwind CSS | `^4` — "Eucalyptus & Warm Ivory" (`#F7F8F5`, `#1C352D`, `#2A7B67`, `#D97736`) |
| **Typography** | `next/font/google` | `Bricolage Grotesque` (headings), `Plus Jakarta Sans` (body), `JetBrains Mono` (IDs/timers) |
| **Animations** | GSAP + `@gsap/react` | `gsap@^3.15.1`, `@gsap/react@^2.1.2` (`useGSAP`, `AnimatedCounter`, checkmark draw-in, `prefers-reduced-motion`) |
| **Notifications** | Sonner | `sonner@^2.0.8` — unified Eucalyptus & Warm Ivory toast system |
| **Icons** | lucide-react | `^1.79.0` |
| **Charts** | Recharts | `^3.10.1` (admin dashboard & reports) |
| **Client VAD** | `@ricky0123/vad-web` + `onnxruntime-web` | `^0.0.31` / `^1.31.1` — Silero VAD gating before STT |
| **Audio capture** | Web Audio API + AudioWorklet | `public/pcm-worklet.js` downsamples mic to 16 kHz PCM16 |
| **Audio playback** | Web Audio API | Buffer scheduler for 24 kHz TTS chunks |
| **Transport** | WebSocket (native) | Binary PCM frames + JSON events |

### External Services

| Service | Purpose | Plan |
|---|---|---|
| **Sarvam AI** | Streaming STT + TTS | Pay-as-you-go |
| **Groq** | LLM inference (fast) | Free tier / Pay-as-you-go |
| **Google Gemini** | Text embeddings | Free tier / Pay-as-you-go |
| **Qdrant Cloud** | Managed vector database | Free tier / Managed |

---

## 3. System Architecture

### Overall Project Architecture

The system follows a **decoupled full-stack, event-driven architecture** split across a Next.js 16 frontend (Patient Portal + Admin Practice Management), a FastAPI backend (REST + WebSocket voice gateway + LangGraph orchestrator), persistent/vector data stores (MongoDB, Redis, Qdrant), and external AI providers (Sarvam AI, Groq, Google Gemini):

```mermaid
flowchart LR
    subgraph Client["🖥️ Presentation Layer (Next.js 16 + Tailwind 4 + GSAP)"]
        direction TB
        PP["Patient Portal (/)\nDashboard · Voice Receptionist\nBooking · Appointments · Profile · Hospital Info"]
        AP["Admin Portal (/admin/*)\nDashboard · Appointments · Doctors\nPatients · Knowledge Base · Reports · Settings"]
        AU["Client Audio & VAD\nAudioWorklet (16 kHz PCM16) · Silero VAD\n24 kHz Web Audio Playback"]
        PP <--> AU
    end

    subgraph Gateway["🛡️ API & Auth Gateway (FastAPI)"]
        direction TB
        MW["Session & RBAC Middleware\nHttpOnly Cookie / Bearer · user | admin"]
        REST["REST Routers (/api/*)\nauth · appointments · doctors · customers\ndocuments · hospital-info · admin · chat · tts"]
        WS["WebSocket Voice Gateway\n/api/voice (MAX_ACTIVE_CALLS limiter)"]
    end

    subgraph Core["🧠 Orchestration & AI Services"]
        direction TB
        LG["LangGraph Turn Orchestrator\nload_memory → decide_route\n(appointment | crud | conversational | rag)"]
        BS["Deterministic Booking & CRUD\nbooking_suggestions · crud_tools (8 tools)\nappointment_agent"]
        RAG["RAG & Hospital Info Sync\nPyMuPDF → Splitter → Embeddings\nrag.py · hospital_info.py"]
        VPIPE["Voice Pipeline\nSarvamSTT (saaras:v4) · StreamingSpeech (bulbul:v3)\nsentence_buffer · failsafe · stt_normalization"]
    end

    subgraph Data["🗄️ Data & Cache Layer"]
        direction TB
        MONGO[("MongoDB\nusers · appointments · booking_slots\ndoctors · customer_profiles · conversations\nknowledge_documents · hospital_info · checkpoints")]
        REDIS[("Redis / FakeRedis\nsession:<id> (TTL)")]
        QDRANT[("Qdrant Vector DB\nbusiness_documents (768-d)\nconversation_memories (768-d)")]
    end

    subgraph Ext["☁️ External AI Providers"]
        SARVAM["Sarvam AI\nStreaming STT & TTS"]
        GROQ["Groq Cloud\nopenai/gpt-oss-120b"]
        GEMINI["Google Gemini\ngemini-embedding-2"]
    end

    PP & AP -- "HTTPS JSON / Multipart" --> MW --> REST
    AU <-- "WSS PCM16 Audio + JSON Events" --> WS
    WS --> VPIPE --> LG
    REST --> BS & RAG
    LG --> BS & RAG
    MW --> REDIS
    REST & BS & LG --> MONGO
    RAG --> QDRANT
    VPIPE <--> SARVAM
    LG <--> GROQ
    RAG --> GEMINI
```

| Architectural Layer | Responsibility | Key Modules |
|---|---|---|
| **1. Presentation & Audio** | Patient Portal, Admin Dashboard, Eucalyptus & Warm Ivory UI, GSAP choreography, Sonner toasts, Silero VAD + 16 kHz mic capture / 24 kHz playback | `frontend/app/*`, `frontend/components/*`, `public/pcm-worklet.js` |
| **2. API & Auth Gateway** | Cookie/Bearer session validation, RBAC (`user` vs `admin`), REST endpoints, WebSocket voice upgrade, active-call capacity guard | `backend/main.py`, `backend/middleware/auth.py`, `backend/api/*.py` |
| **3. Voice & Turn Orchestration** | Streaming STT/TTS, barge-in cancellation, deterministic intent routing, suggestion-based booking, 8 Pydantic CRUD tools, LangGraph memory | `services/orchestrator.py`, `services/intent_router.py`, `services/booking_suggestions.py`, `services/crud_tools.py` |
| **4. RAG & Knowledge Sync** | PDF extraction/chunking, Gemini embeddings, Qdrant vector search with TTL caches, automatic Hospital Info extraction for Patient Portal | `services/rag.py`, `services/embeddings.py`, `services/vector_store.py`, `services/hospital_info.py` |
| **5. Persistence & Vector Stores** | Transactional slot locking (`booking_slots`), durable LangGraph checkpoints, Redis sessions, Qdrant cosine collections | `database/mongodb.py`, `database/redis.py`, Qdrant |

### Detailed Service & Voice Pipeline Flow

```mermaid
flowchart TD
    subgraph Browser["🌐 Browser (Next.js Frontend)"]
        UI["AiReceptionistView.jsx\nVoice UI + language picker + state"]
        AW["AudioWorklet pcm-downsampler\n16 kHz mono PCM16 frames"]
        PB["Web AudioContext\n24 kHz playback scheduler"]
        UI --> AW
        UI --> PB
    end

    subgraph Backend["⚙️ FastAPI Backend"]
        direction TB
        VP["api/voice.py\nWebSocket /api/voice (cookie auth, ?lang=)\n[mic_to_stt · stt_to_queue · turn_worker]"]
        CS["services/chat.py\nLangChain + Groq Chain\nSystem Prompt + RAG injection"]
        AG["services/appointment_agent.py\nLLM tool-calling agent\nbook / cancel / reschedule"]
        RS["services/rag.py\nRAG retrieval orchestrator"]
        ES["services/embeddings.py\nGemini embed_content()"]
        VS["services/vector_store.py\nQdrant client"]
        STT["services/speech_to_text.py\nSarvamSTT (saaras:v4)\nVAD signals → barge-in"]
        TTS["services/text_to_speech.py\nStreamingSpeech (bulbul:v3)\nsentence-split streaming"]
        MEM["services/conversation_memory.py\npersist turns to MongoDB"]
        AUTH["api/auth.py\nRegister · Login · Logout · Me"]
        MW["middleware/auth.py\nSession extraction + RBAC"]
        APPT["api/appointments.py\nSlot availability · Book · Cancel · Reschedule"]
        DOC["api/doctors.py\nDoctor directory"]
        CUST["api/customers.py\nProfile · History"]
        DOCS["api/documents.py\nPDF extract · chunk · index"]
    end

    subgraph Databases["🗄️ Data Layer"]
        MONGO[("MongoDB\nusers · appointments\nbooking_slots · customer_profiles\ndoctors · conversations\nconversation_messages")]
        REDIS[("Redis\nsession:<id> → JSON + TTL")]
        QDRANT[("Qdrant\nbusiness_documents\n768-dim cosine vectors")]
    end

    subgraph External["☁️ External AI Services"]
        SARVAM["Sarvam AI\nSTT saaras:v4 (wss)\nTTS bulbul:v3 (24 kHz)"]
        GROQ["Groq API\nopenai/gpt-oss-120b\ntemp=0.3"]
        GEMINI["Google Gemini\ngemini-embedding-2\n768 dimensions"]
    end

    AW -- "binary PCM frames (16 kHz)" --> VP
    VP -- "JSON events + PCM bytes (24 kHz)" --> PB

    VP --> STT
    STT --> SARVAM
    SARVAM -- "transcripts + VAD signals" --> STT
    STT --> CS
    STT --> AG
    VP --> MEM
    MEM --> MONGO
    CS --> RS
    RS --> ES
    ES --> GEMINI
    RS --> VS
    VS --> QDRANT
    CS --> GROQ
    AG --> GROQ
    GROQ -- "AI response text" --> CS
    CS --> TTS
    TTS --> SARVAM
    SARVAM -- "linear16 PCM chunks" --> TTS

    AUTH --> MONGO
    AUTH --> REDIS
    MW --> REDIS
    APPT --> MONGO
    DOC --> MONGO
    CUST --> MONGO
    DOCS --> ES
    DOCS --> VS
```

### Conversational Memory & Turn Routing (LangGraph)

Every voice turn runs through a LangGraph `StateGraph` keyed by `thread_id = conversation_id`, with a `MongoDBSaver` checkpointer (and `MemorySaver` fallback in `services/checkpoint_saver.py`) persisting graph state:

```mermaid
flowchart TD
    VP["api/voice.py\nhandle_turn()"] --> LG["services/orchestrator.py\nrun_turn_stream() · LangGraph StateGraph\nthread_id = conversation_id"]

    subgraph Graph["LangGraph turn pipeline"]
        LM["load_memory\nsummary + facts + recent history"] --> DR["decide_route\nintent_router → appointment | crud | conversational | rag"]
        DR -->|appointment| AP["appointment_node\nsuggestion-based booking + agent"]
        DR -->|crud| CRUD["crud_node\n8 Pydantic-validated MongoDB tools"]
        DR -->|conversational| CONV["conversational_node\nsocial / greeting fast-path"]
        DR -->|rag| RET["retrieve_rag\nQdrant business_documents"]
        RET --> BC["build_context\ntoken-budgeted prompt"]
        BC --> GEN["generate_node\nGroq openai/gpt-oss-120b"]
    end

    LM --> MONGO[("MongoDB\nuser_conversation_summaries\nuser_memory_facts")]
    LM --> SEM[("Qdrant\nconversation_memories")]
    LG --> CP[("MongoDB\ncheckpoints + checkpoint_writes")]
    GEN --> TTS["StreamingSpeech\n→ browser PCM"]

    VP --> BG["schedule_memory_update()\nfire-and-forget background task"]
    BG --> UPD["services/memory/updater.py"]
    UPD --> MONGO
    UPD --> SEM
```

| Component | File | Role |
|---|---|---|
| Orchestrator | `services/orchestrator.py` | LangGraph nodes (`load_memory` → `decide_route` → route nodes → `generate_node`), checkpointer, voice prompt trimming |
| Intent router | `services/intent_router.py` | Deterministic keyword/regex routing (`appointment`, `crud`, `conversational`, `rag`) |
| Booking suggestions | `services/booking_suggestions.py` | Deterministic doctor/date/slot option builder, matcher, and mid-booking info resume |
| CRUD tools | `services/crud_tools.py` | 8 predefined Pydantic-validated `StructuredTool`s bound to caller session |
| Token budgeting | `services/memory/tokens.py` | tiktoken `o200k_base` counting with chars/4 fallback |
| Stores | `services/memory/stores.py` | Rolling summary + long-term facts CRUD (deduped, capped at `MEMORY_MAX_FACTS`) |
| Context builder | `services/memory/context_builder.py` | Trims history/summary/facts/retrieved docs to `MEMORY_CONTEXT_TOKEN_BUDGET` (RAG reserve 40%, memory block 55%) |
| Semantic recall | `services/memory/semantic.py` | Indexes exchanges into Qdrant `conversation_memories`, retrieves with score ≥ 0.25 |
| Background updater | `services/memory/updater.py` | After each turn: rolling summary past `MEMORY_SUMMARY_TRIGGER_TOKENS`, fact extraction every N turns, semantic indexing |

**Memory layers per turn:**

1. **Short-term** — recent messages (`MEMORY_RECENT_MESSAGES`) from the conversation store + LangGraph checkpoint state.
2. **Rolling summary** — LLM-distilled summary of older history (`user_conversation_summaries`, per `user_id`, with `cutoff_at` so recent messages are never double-counted).
3. **Long-term facts** — stable attributes ("Name is Samuel", "Allergic to penicillin") extracted in the background into `user_memory_facts` (per `user_id`, survives across conversations).
4. **Semantic recall** — optional Qdrant search over past exchanges (`MEMORY_SEMANTIC_ENABLED`, defaults to `QDRANT_ENABLED`).

All layers are assembled by the context builder into a `CALLER CONTEXT` block injected into the system prompt; `/api/chat` remains stateless and does not use the memory layer.

---

## 4. Project Structure

```
ai-voice-receptionist/
│
├── README.MD
│
├── backend/                         # FastAPI Python application
│   ├── main.py                      # App factory, lifespan warmup, CORS, router registration
│   ├── config.py                    # Environment variable loading (single source of truth)
│   ├── limits_config.py             # Bounded history, cache, and concurrency limits
│   ├── requirements.txt             # Python dependencies (includes legacy Deepgram entries)
│   ├── .env                         # Local secrets (git-ignored)
│   ├── AUTHENTICATION.md            # Auth module documentation
│   ├── APPOINTMENT_CUSTOMER_MODULE.md # Appointments + customers module documentation
│   │
│   ├── api/                         # Route layer — thin HTTP/WS handlers
│   │   ├── voice.py                 # ★ Core WebSocket voice pipeline + /api/voice/capacity
│   │   ├── chat.py                  # POST /api/chat — REST text chat
│   │   ├── tts.py                   # POST /api/tts — REST text-to-speech → WAV
│   │   ├── auth.py                  # /api/auth/* — register, login, logout, me
│   │   ├── admin.py                 # /api/admin/* — RBAC-protected admin ops, reports, settings
│   │   ├── appointments.py          # /api/appointments/* — full appointment CRUD
│   │   ├── customers.py             # /api/customers/* — patient profiles & history
│   │   ├── doctors.py               # /api/doctors/* — doctor directory CRUD
│   │   └── documents.py             # /api/documents/* + GET /api/hospital-info
│   │
│   ├── services/                    # Business logic layer — reusable, testable
│   │   ├── orchestrator.py          # ★ LangGraph turn pipeline + checkpointer
│   │   ├── intent_router.py         # Deterministic intent classification
│   │   ├── crud_tools.py            # 8 Pydantic-validated MongoDB CRUD tools
│   │   ├── booking_suggestions.py   # Suggestion-based booking options & resolution
│   │   ├── hospital_info.py         # Extracts & caches hospital info from active PDFs
│   │   ├── chat.py                  # LangChain chain: system prompt + RAG context + Groq
│   │   ├── rag.py                   # RAG orchestrator with TTL query/answer caches
│   │   ├── embeddings.py            # Gemini embedding-2 client (768-dim) + LRU cache
│   │   ├── vector_store.py          # Qdrant: collection init, batched upsert, cosine search
│   │   ├── speech_to_text.py        # ★ SarvamSTT: streaming STT (saaras:v4, 16 kHz, VAD)
│   │   ├── text_to_speech.py        # ★ StreamingSpeech: Sarvam TTS (bulbul:v3, 24 kHz)
│   │   ├── appointment_agent.py     # LLM tool-calling appointment flow (state machine)
│   │   ├── appointment_tools.py     # find_doctors / check_doctor_availability tools
│   │   ├── checkpoint_saver.py      # MongoDBSaver wrapper with MemorySaver fallback
│   │   ├── conversation_memory.py   # Persist conversations + messages to MongoDB
│   │   ├── failsafe.py              # STT quality heuristics & fallback prompts
│   │   ├── perf_metrics.py          # Per-turn latency instrumentation
│   │   ├── prerecorded_audio.py     # Pre-synthesized audio phrase cache
│   │   ├── rate_limiter.py          # Active call slot limiter (MAX_ACTIVE_CALLS)
│   │   ├── sentence_buffer.py       # Streaming sentence boundary splitter for TTS
│   │   ├── stt_normalization.py     # Fuzzy hospital/doctor keyterm normalization
│   │   ├── memory/                  # LangGraph memory layer
│   │   │   ├── tokens.py            # tiktoken budgeting (o200k_base)
│   │   │   ├── stores.py            # Rolling summary + long-term facts CRUD
│   │   │   ├── context_builder.py   # Token-budgeted prompt assembly
│   │   │   ├── semantic.py          # Qdrant conversation_memories index/search
│   │   │   └── updater.py           # Background summary/facts/semantic updates
│   │   └── security.py              # bcrypt password hashing + secrets session ID
│   │
│   ├── database/                    # Database connection singletons
│   │   ├── mongodb.py               # MongoClient + users/conversations/messages collections
│   │   ├── redis.py                 # Async Redis client + session CRUD + FakeRedis fallback
│   │   └── __init__.py
│   │
│   ├── middleware/                  # FastAPI dependency functions
│   │   ├── auth.py                  # Session extraction, AuthenticatedUser, RBAC checkers
│   │   └── __init__.py
│   │
│   ├── models/                      # Pydantic request/response schemas
│   │   ├── user.py                  # UserRole, UserRegisterRequest, UserLoginRequest, etc.
│   │   └── __init__.py
│   │
│   ├── scripts/
│   │   ├── create_admin.py          # CLI script to seed first admin account
│   │   └── seed_doctors.py          # CLI script to seed the doctors collection
│   │
│   └── Test/                        # Test suites, fixtures, and benchmarks
│       ├── appointments/            # test_appointment_agent.py, test_availability.py, test_doctor_lookup.py
│       ├── auth_db/                 # test_auth.py, test_db.py
│       ├── benchmarks/              # benchmark_ttfa.py, load_test.py
│       ├── fixtures/                # generate_fixtures.py
│       ├── memory_orchestrator/     # test_orchestrator.py, test_context_builder.py, test_memory_*.py
│       ├── rag/                     # test_embeddings.py, test_qdrant_connection.py, test_rag_chat.py
│       └── voice_e2e/               # test_voice_e2e.py, test_booking_suggestions.py, test_robustness.py, test_sarvam.py
│
└── frontend/                        # Next.js 16 application (portal + admin)
    ├── package.json                 # Next.js 16, React 19, Tailwind 4, GSAP, Sonner, Recharts
    ├── next.config.mjs
    ├── tsconfig.json                # TypeScript (admin dashboard + lib + ui)
    ├── eslint.config.mjs
    │
    ├── public/
    │   └── pcm-worklet.js           # ★ AudioWorklet: downsample mic → 16 kHz PCM16
    │
    ├── lib/
    │   ├── api.ts                   # API base URL + apiFetch/apiRequest/api.upload
    │   ├── gsap.ts                  # GSAP plugin setup + reduced-motion + tactile press helpers
    │   ├── mappers.ts               # Backend → UI model mappers
    │   └── navigation.ts            # Admin sidebar navigation
    ├── data/                        # Static/fallback datasets for admin pages
    ├── types/                       # Shared TS types (appointment, doctor, reports, ...)
    │
    ├── components/
    │   ├── ui/                      # Shared UI primitives
    │   │   ├── AnimatedCounter.tsx  # GSAP KPI number roll-up with tabular-nums
    │   │   ├── BookingConfirmedBadge.tsx # Animated SVG checkmark + booking summary
    │   │   ├── MotionPrimitives.tsx # PageReveal + useTableRowStagger
    │   │   ├── Skeleton.tsx         # #EEF1EC shimmer skeletons (Dashboard, Table, Chart, Form)
    │   │   └── ToastProvider.tsx    # Sonner toaster in Eucalyptus & Warm Ivory
    │   └── admin/                   # Admin dashboard components (TSX)
    │       ├── AdminLayout.tsx · Header.tsx · Sidebar.tsx
    │       └── dashboard|appointments|doctors|patients|
    │           knowledge-base|reports|ai-receptionist|settings/
    │
    └── app/
        ├── layout.js                # Root layout — Bricolage Grotesque, Plus Jakarta Sans, JetBrains Mono + ToastProvider
        ├── template.tsx             # Route-level PageReveal transition wrapper
        ├── loading.js               # Patient portal route skeleton
        ├── page.js                  # Patient portal — tabs (dashboard / AI receptionist / booking / ...)
        ├── globals.css              # Eucalyptus & Warm Ivory tokens, @theme inline, global cursor-pointer
        ├── login/page.js            # Login screen
        ├── signup/page.js           # Registration screen
        ├── admin/                   # Admin dashboard routes + loading.tsx skeletons
        │   ├── layout.tsx           # Admin shell (sidebar + header)
        │   ├── page.tsx             # Redirects to /admin/dashboard
        │   └── dashboard|appointments|doctors|patients|
        │       knowledge-base|reports|ai-receptionist|settings/
        └── components/
            ├── AiReceptionistView.jsx # ★ Live voice UI: WS client, VAD, booking chips, GSAP waveform
            ├── AuthProvider.jsx       # Session state (login/logout/useAuth)
            ├── AuthShell.jsx          # Shared login/signup layout
            ├── micPcmStream.js        # startPcmStream(): mic → 16 kHz PCM16 chunks
            ├── vadConfig.js           # Silero VAD & barge-in thresholds
            ├── Sidebar.jsx            # Patient portal navigation
            ├── DashboardView.jsx      # Portal dashboard with KPI counters & highlight fade
            ├── BookAppointmentView.jsx # Booking flow with checkmark confirmation animation
            ├── MyAppointmentsView.jsx # Appointment history, reschedule, cancel
            ├── ProfileView.jsx        # Patient profile editor
            ├── HospitalInfoView.jsx   # Hospital information synced from Knowledge Base PDFs
            └── VoiceRecorder.jsx      # Legacy voice UI (superseded by AiReceptionistView)
```

---

## 5. Data Models

### MongoDB — `users` collection

```json
{
  "_id": "ObjectId",
  "name": "Jane Doe",
  "email": "jane@example.com",
  "password_hash": "$2b$12$...",
  "role": "user | admin"
}
```

| Field | Type | Constraints |
|---|---|---|
| `_id` | ObjectId | Auto-generated |
| `name` | String | 2–100 chars, whitespace-trimmed |
| `email` | String | Valid email, lowercased, **unique index** |
| `password_hash` | String | bcrypt hash (12 rounds) — never plaintext |
| `role` | Enum | `"user"` (default) \| `"admin"` |

---

### MongoDB — `appointments` collection

```json
{
  "appointment_id": "uuid4-string",
  "user_id": "ObjectId-string",
  "customer_name": "Jane Doe",
  "customer_email": "jane@example.com",
  "doctor_id": "DOC001",
  "service": "General Consultation",
  "reason": "Annual checkup",
  "appointment_start": "2026-10-10T09:00:00+00:00",
  "appointment_end": "2026-10-10T09:30:00+00:00",
  "status": "scheduled",
  "created_at": "2026-10-08T12:00:00+00:00",
  "updated_at": null
}
```

| Field | Type | Constraints |
|---|---|---|
| `appointment_id` | String (UUID4) | Application-generated unique ID |
| `user_id` | String | References `users._id` |
| `doctor_id` | String | 1–100 chars |
| `service` | String | 2–150 chars |
| `reason` | String \| null | Max 1000 chars |
| `appointment_start` | ISO 8601 UTC | Must be future, on :00 or :30 boundary |
| `appointment_end` | ISO 8601 UTC | `start + 30 minutes` |
| `status` | Enum | `"scheduled"` \| `"cancelled"` |

---

### MongoDB — `booking_slots` collection

```json
{
  "_id": "DOC001:2026-10-10T09:00:00+00:00",
  "doctor_id": "DOC001",
  "appointment_start": "2026-10-10T09:00:00+00:00"
}
```

The `_id` compound key (`doctor_id:ISO_time`) enforces double-booking prevention atomically via MongoDB's unique `_id` index. A `DuplicateKeyError` on insert signals a conflict.

---

### MongoDB — `customer_profiles` collection

```json
{
  "user_id": "ObjectId-string",
  "phone": "9876543210",
  "address": "123 Main St, City",
  "date_of_birth": "1990-05-20",
  "emergency_contact": "9876500000",
  "created_at": "2026-10-01T10:00:00+00:00",
  "updated_at": "2026-10-08T14:30:00+00:00"
}
```

| Field | Type | Constraints |
|---|---|---|
| `user_id` | String | References `users._id`, upsert key |
| `phone` | String \| null | 7–20 chars |
| `address` | String \| null | Max 300 chars |
| `date_of_birth` | String \| null | `YYYY-MM-DD` format |
| `emergency_contact` | String \| null | Max 100 chars |

---

### MongoDB — `doctors` collection

```json
{
  "doctor_id": "doc-sarah-johnson",
  "name": "Dr. Sarah Johnson",
  "specialization": "General Physician",
  "qualification": "MBBS, MD - General Medicine",
  "experience": 12,
  "available": true,
  "created_at": "2026-10-08T12:00:00+00:00"
}
```

Seeded via `python scripts/seed_doctors.py`. The voice appointment agent uses this directory to match caller requests to doctors.

---

### MongoDB — `conversations` + `conversation_messages`

Every WebSocket voice session creates a conversation record and persists each turn:

```json
// conversations
{
  "_id": "uuid4-string",
  "user_id": "ObjectId-string",
  "status": "active | completed",
  "started_at": "ISODate",
  "ended_at": null
}

// conversation_messages
{
  "conversation_id": "uuid4-string",
  "user_id": "ObjectId-string",
  "role": "user | assistant",
  "content": "…",
  "timestamp": "ISODate"
}
```

Indexes: `conversations.user_id`, `conversation_messages(conversation_id, timestamp)`, `conversation_messages.user_id`.

---

### Redis — Session Store

```
Key:    session:<session_id>
Value:  {"user_id": "...", "role": "user|admin", "email": "...", "name": "..."}
TTL:    SESSION_TTL seconds (default: 3600)
```

Session IDs are generated with `secrets.token_urlsafe(32)` (256-bit entropy).

---

### Qdrant — `business_documents` collection

```json
{
  "id": "uuid4-string",
  "vector": [0.123, -0.456, ...],
  "payload": {
    "text": "The hospital's emergency department operates 24/7...",
    "business_id": "hospital-abc",
    "filename": "hospital-info.pdf",
    "page": 3,
    "chunk_index": 1
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `vector` | float[768] | Gemini `gemini-embedding-2` output |
| `text` | String | Raw chunk text |
| `business_id` | String | Filter key — isolates documents per tenant |
| `filename` | String | Source PDF filename |
| `page` | Int | Page number in source PDF |
| `chunk_index` | Int | Chunk position within the page |

Distance metric: **Cosine similarity**. Chunks are produced by `RecursiveCharacterTextSplitter` (chunk size: 800, overlap: 120).

---

### MongoDB — `user_conversation_summaries` (LangGraph memory)

Rolling summary of a user's older conversation history, rewritten after each turn when history exceeds `MEMORY_SUMMARY_TRIGGER_TOKENS`:

```json
{
  "user_id": "ObjectId-string",
  "summary": "Samuel asked about cardiology appointments…",
  "cutoff_at": "ISODate",
  "updated_at": "ISODate"
}
```

Unique index on `user_id` (one summary per user). `cutoff_at` marks where the summary ends so only newer messages are summarized next time.

---

### MongoDB — `user_memory_facts` (LangGraph memory)

Stable, long-term facts extracted from conversations (background task, every `MEMORY_FACT_EXTRACT_EVERY` user turns):

```json
{
  "user_id": "ObjectId-string",
  "facts": ["Name is Samuel", "Allergic to penicillin", "Prefers Hindi replies"],
  "updated_at": "ISODate"
}
```

Unique index on `user_id`. Deduplicated on insert and capped at `MEMORY_MAX_FACTS` (oldest dropped first).

---

### MongoDB — `checkpoints` + `checkpoint_writes` (LangGraph)

LangGraph `MongoDBSaver` collections holding the per-conversation graph state (`thread_id = conversation_id`): message list, route decisions, and node writes. Written on every `run_turn()` so a conversation can resume mid-graph.

---

### Qdrant — `conversation_memories` collection (LangGraph memory)

Semantic index of past user/assistant exchanges for cross-session recall:

```json
{
  "vector": [0.123, -0.456, ...],
  "payload": {
    "text": "User: I'm allergic to penicillin. Assistant: Noted…",
    "user_id": "ObjectId-string",
    "conversation_id": "uuid4-string",
    "role": "user | assistant",
    "timestamp": "ISODate"
  }
}
```

Retrieval uses cosine similarity with score ≥ `0.25`, limited to `MEMORY_SEMANTIC_TOP_K` results, filtered by `user_id`. Created lazily on first use; enabled by `MEMORY_SEMANTIC_ENABLED` (defaults to `QDRANT_ENABLED`).

---

### Pydantic Request/Response Schemas (`models/user.py`)

| Schema | Used In | Fields |
|---|---|---|
| `UserRegisterRequest` | `POST /api/auth/register` | `name`, `email`, `password` |
| `UserLoginRequest` | `POST /api/auth/login` | `email`, `password` |
| `UserResponse` | GET `/api/auth/me` response | `id`, `name`, `email`, `role` |
| `UserRegisterResponse` | Register response | `message`, `user: UserResponse` |
| `AppointmentCreate` | `POST /api/appointments` | `doctor_id`, `service`, `appointment_start`, `reason?` |
| `RescheduleRequest` | `PATCH /appointments/{id}/reschedule` | `new_start` |
| `CustomerProfileUpdate` | `PUT /api/customers/me` | `phone?`, `address?`, `date_of_birth?`, `emergency_contact?` |
| `DoctorCreate` | `POST /api/doctors` | `name`, `specialization`, `experience?`, `available` |

---

## 6. Features and Workflows

### 🎤 Real-Time Multilingual Voice Conversation

```
Browser mic → AudioWorklet (pcm-downsampler) → 16 kHz mono PCM16 frames
    → WebSocket /api/voice?lang=en-IN   (session cookie required)
        │
    └── mic_to_stt task ──────────────────────────→ Sarvam STT (saaras:v4, wss)
                                                          │
                                        transcripts + VAD START/END speech events
    └── stt_to_queue task ← ──────────────────────────────┘
           │  transcript event → push (transcript, language) to asyncio.Queue
           │  START_SPEECH (or transcript while AI talks) → BARGE-IN
           │       └── cancel current_turn_task + send {"type":"interrupt"} to browser
           │
    └── turn_worker task
           │  1. send {"type":"ai_thinking"}
           │  2. if appointment intent → appointment_agent (LLM tool-calling state machine)
           │     else → generate_response(transcript, business_id)
           │       └── RAG: embed question → Qdrant search → inject top-5 chunks
           │       └── Groq: system prompt + RAG context + transcript → AI text
           │  3. persist turn → MongoDB conversation_messages
           │  4. send {"type":"ai_response", "response":"..."}
           │  5. StreamingSpeech.speak(answer) → sentence-split Sarvam TTS (bulbul:v3)
           │       → forward 24 kHz PCM chunks to browser
           │  6. Wait for audio settle time + 400 ms
           │  7. send {"type":"ai_done"}
```

**Language selection:** the UI exposes a language picker persisted in `localStorage`; the chosen code is sent as `?lang=` (e.g. `hi-IN`). The same language drives STT, the LLM reply (via prompt hinting), and the TTS voice. Supported: `en-IN`, `hi-IN`, `bn-IN`, `ta-IN`, `te-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `gu-IN`, `pa-IN`, `od-IN`.

### 📄 Document Indexing & Hospital Information Sync

```
Admin uploads PDF → POST /api/documents/index (multipart: business_id, category, file)
    └── PyMuPDF extracts text per page (up to 20 MB)
    └── RecursiveCharacterTextSplitter → chunks (800 chars, 120 overlap)
    └── Gemini embed_content() → 768-dim vectors per chunk
    └── Qdrant batched upsert with business_id + doc_id payload filters
    └── MongoDB knowledge_documents insert + RAG cache invalidation
    └── services/hospital_info.py extracts structured hospital details → MongoDB hospital_info
    └── Patient Portal HospitalInfoView fetches GET /api/hospital-info & formats for UI
```

### 🔐 Authentication Flow

```
Register:  POST /api/auth/register → bcrypt(password) → MongoDB insert (role="user")
Login:     POST /api/auth/login → bcrypt verify → secrets.token_urlsafe(32) → Redis set
           → Set-Cookie: session_id=<token>; HttpOnly; SameSite=lax
Protected: middleware extracts session_id (cookie > Bearer > X-Session-ID header)
           → Redis get → deserialize → AuthenticatedUser context
Voice WS:  cookie read before accept → Redis session lookup
           → missing/invalid session closes the socket with code 1008
Logout:    POST /api/auth/logout → Redis delete session → clear cookie
```

### 📅 Appointment Booking Flow

**Voice path** — `services/appointment_agent.py` drives a stage machine:

```
collecting_details → ready_for_availability → awaiting_doctor_selection
    → awaiting_time_selection → awaiting_confirmation
    (plus awaiting_cancel_* / awaiting_reschedule_* branches)
```

The agent uses LLM tool calls (`find_doctors`, `check_doctor_availability`) and calls the same create/cancel/reschedule records as the REST API.

**REST path:**

```
1. GET /api/appointments/availability?doctor_id=DOC001&appointment_date=2026-10-10
   → Returns available 30-min slots (09:00–17:00) excluding already-reserved slots

2. POST /api/appointments
   Body: { doctor_id, service, appointment_start, reason }
   → Validate UTC time (future, on :00 or :30)
   → booking_slots.insert_one({_id: "DOC001:2026-10-10T09:00:00Z"}) — atomic conflict check
   → appointments.insert_one({...}) — full appointment record
   → Return appointment document

3. PATCH /api/appointments/{id}/cancel
   → Validate status == "scheduled"
   → Update status to "cancelled"
   → booking_slots.delete_one(slot_key) — release the slot

4. PATCH /api/appointments/{id}/reschedule
   → Reserve new slot (conflict check)
   → Release old slot
   → Update appointment_start/end in appointments
```

---

## 7. Installation and Setup

### Prerequisites

- Python 3.11+
- Node.js 20+
- MongoDB (local or Atlas)
- Redis (local or managed — falls back to in-memory FakeRedis if unavailable)
- Qdrant (local Docker or Qdrant Cloud)
- API keys: **Sarvam AI**, **Groq**, **Google Gemini**, **Qdrant**

---

### Backend Setup

```powershell
# 1. Navigate to backend
cd backend

# 2. Create and activate virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1       # PowerShell (Windows)
# source venv/bin/activate         # bash (Linux/macOS)

# 3. Install dependencies
pip install -r requirements.txt
pip install sarvamai                # Sarvam STT/TTS SDK (voice pipeline)

# 4. Configure environment
copy .env.example .env
# Edit .env with your actual API keys and connection URIs

# 5. Create first admin account
python scripts/create_admin.py --name "Hospital Admin" --email "admin@hospital.com" --password "Admin@123"

# 6. (Optional) Seed the doctors directory
python scripts/seed_doctors.py

# 7. Start the backend
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

API docs available at: `http://localhost:8000/docs` · Health check: `http://localhost:8000/health`

---

### Frontend Setup

```bash
# 1. Navigate to frontend
cd frontend

# 2. Install dependencies
npm install

# 3. Start the development server
npm run dev
```

Frontend available at: `http://localhost:3000` (patient portal at `/`, admin at `/admin`)

---

## 8. Environment Variables

Create `backend/.env` from `backend/.env.example`:

```env
# ── MongoDB ──────────────────────────────────────────────
MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=ai_voice_receptionist

# ── Redis ────────────────────────────────────────────────
REDIS_URL=redis://localhost:6379/0
SESSION_TTL=3600                    # Session lifetime in seconds (default: 1 hour)
SESSION_COOKIE_NAME=session_id
SESSION_COOKIE_SECURE=False         # Set True in production (requires HTTPS)
SESSION_COOKIE_SAMESITE=lax

# ── Sarvam AI (STT + TTS) ───────────────────────────────
SARVAM_API_KEY=your_sarvam_api_key
SARVAM_STT_MODEL=saaras:v4          # Streaming speech-to-text model
SARVAM_TTS_MODEL=bulbul:v3          # Text-to-speech model
SARVAM_TTS_SPEAKER=ishita           # Default TTS voice

# ── Groq (LLM) ───────────────────────────────────────────
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
GROQ_REASONING_EFFORT=low
CHAT_MAX_TOKENS=120
GROQ_VOICE_TIMEOUT_SECONDS=6.0
GROQ_MAX_RETRIES=0
VOICE_TURN_TIMEOUT_SECONDS=9.0

# ── Google Gemini (Embeddings) ───────────────────────────
GEMINI_API_KEY=your_gemini_api_key

# ── Qdrant (Vector Store) ────────────────────────────────
QDRANT_URL=http://127.0.0.1:6333    # Or Qdrant Cloud URL (https://...)
QDRANT_API_KEY=                     # Required for Qdrant Cloud
QDRANT_COLLECTION_NAME=business_documents
QDRANT_PREFER_GRPC=True
QDRANT_CLIENT_TIMEOUT_SECONDS=2.0

# ── RAG & Caching ────────────────────────────────────────
RAG_DEFAULT_BUSINESS_ID=your-hospital-id    # Used by voice sessions to scope Qdrant search
RAG_TOP_K=3
RAG_CACHE_TTL_SECONDS=300
EMBEDDING_CACHE_MAXSIZE=2000
EMBEDDING_CACHE_TTL_SECONDS=3600

# ── Conversational Memory (LangGraph) ────────────────────
MEMORY_ENABLED=True                         # Master switch for the memory layer
MEMORY_CONTEXT_TOKEN_BUDGET=3000            # Total prompt budget (tokens)
MEMORY_SUMMARY_TRIGGER_TOKENS=1800          # Roll history into summary past this size
MEMORY_RECENT_MESSAGES=10                   # Recent messages always kept verbatim
MEMORY_MAX_FACTS=25                         # Cap on long-term facts per user
MEMORY_FACT_EXTRACT_EVERY=1                 # Extract facts every N user turns (0 = off)
MEMORY_SEMANTIC_ENABLED=True                # Defaults to QDRANT_ENABLED when unset
MEMORY_SEMANTIC_TOP_K=3                     # Qdrant hits injected per turn
QDRANT_MEMORY_COLLECTION_NAME=conversation_memories

# ── Capacity & Voice Heuristics ──────────────────────────
MAX_ACTIVE_CALLS=10                         # Concurrent WebSocket call limit
CONFIRMATION_TTL_SECONDS=300
BARGE_IN_MIN_SPEECH_MS=180

# ── Legacy (still read by config.py, unused by the voice pipeline) ──
DEEPGRAM_API_KEY=
```

> **Note:** When `QDRANT_URL` is configured (defaults to `http://127.0.0.1:6333`), Qdrant is enabled; if Qdrant is unreachable at startup, the server logs a warning and continues without blocking startup.

### Optional Frontend Environment

Create `frontend/.env.local` to override defaults:

```env
# REST API base (defaults to http://<hostname>:8000)
NEXT_PUBLIC_API_URL=http://localhost:8000

# Voice WebSocket URL (defaults to ws://<hostname>:8000/api/voice)
NEXT_PUBLIC_VOICE_WS_URL=ws://localhost:8000/api/voice
```

---

## 9. Production Build and Deployment

### Backend

```powershell
# Install production dependencies
pip install -r requirements.txt
pip install sarvamai

# Run with Uvicorn (production: no --reload, multiple workers)
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```

**Production checklist:**

- [ ] Set `SESSION_COOKIE_SECURE=True` (requires HTTPS)
- [ ] Use a managed MongoDB (Atlas) and Redis instance
- [ ] Use Qdrant Cloud or a self-hosted, persistent Qdrant instance
- [ ] Set `GROQ_MODEL` to your desired model
- [ ] Ensure `RAG_DEFAULT_BUSINESS_ID` matches the `business_id` used when indexing documents
- [ ] Place the backend behind a reverse proxy (Nginx, Caddy) with TLS
- [ ] Use a process manager (systemd, PM2, or Docker) to keep uvicorn running
- [ ] Enable CORS only for your production frontend origin in `main.py`

**Update `main.py` CORS for production:**

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://your-frontend-domain.com"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

---

### Frontend

```bash
# Build for production
npm run build

# Start the production server
npm start
```

**Production checklist:**

- [ ] Set `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_VOICE_WS_URL=wss://your-backend-domain.com/api/voice` in `.env.production`
- [ ] Deploy to Vercel, Netlify, or a Node.js server
- [ ] Ensure the backend CORS origin matches the frontend domain

---

### Docker (Optional)

**Backend Dockerfile (example):**

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip install sarvamai
COPY . .
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
```

---

## 10. API Reference

### Authentication — `/api/auth`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/api/auth/register` | None | Register a new user (`role="user"` enforced) |
| POST | `/api/auth/login` | None | Login → sets `session_id` HttpOnly cookie |
| POST | `/api/auth/logout` | Session | Invalidate session and clear cookie |
| GET | `/api/auth/me` | Session | Return current user's profile |

### Admin — `/api/admin`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| GET | `/api/admin/test` | Admin | Verify admin RBAC access |
| POST | `/api/admin/create-admin` | Admin | Create a new admin account |
| GET | `/api/admin/ai-receptionist` | Admin | Call logs, conversion stats, and service status |
| GET | `/api/admin/reports` | Admin | Hospital & AI analytics report data |
| GET | `/api/admin/settings` | Admin | Fetch hospital/admin workspace settings |
| PUT | `/api/admin/settings` | Admin | Update hospital/admin workspace settings |
| PUT | `/api/admin/profile` | Admin | Update admin profile details |
| POST | `/api/admin/change-password` | Admin | Change authenticated admin password |

### Voice & Chat — `/api`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| WS | `/api/voice?lang=en-IN` | Session cookie | Real-time voice session (closes `1008` without a valid session) |
| GET | `/api/voice/capacity` | None | Current active voice calls vs `MAX_ACTIVE_CALLS` |
| POST | `/api/chat` | None | Text chat — body `{ "transcript": "..." }` → `{ "response": "..." }` |
| POST | `/api/tts` | None | Text → WAV audio (REST) |

### Doctors — `/api/doctors`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/api/doctors` | Admin | Create a doctor (201) |
| GET | `/api/doctors` | User | List doctors |
| GET | `/api/doctors/{doctor_id}` | User | Fetch a single doctor |
| PATCH | `/api/doctors/{doctor_id}` | Admin | Update doctor details / availability / schedule |
| DELETE | `/api/doctors/{doctor_id}` | Admin | Delete a doctor |

### Appointments — `/api/appointments`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| GET | `/api/appointments/availability` | User | Available 30-min slots for a doctor on a date |
| POST | `/api/appointments` | User | Book a new appointment |
| GET | `/api/appointments/my` | User | My appointments (sorted by date desc) |
| GET | `/api/appointments` | Admin | All appointments |
| GET | `/api/appointments/{id}` | Owner/Admin | Single appointment detail |
| GET | `/api/appointments/{id}/status` | Owner/Admin | Appointment status only |
| PATCH | `/api/appointments/{id}/cancel` | Owner/Admin | Cancel a scheduled appointment |
| PATCH | `/api/appointments/{id}/reschedule` | Owner/Admin | Reschedule to a new time |
| PATCH | `/api/appointments/{appointment_id}` | Admin | Update appointment fields/status |

### Customers — `/api/customers`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| GET | `/api/customers/me` | User | My customer profile |
| PUT | `/api/customers/me` | User | Update my profile (upsert) |
| GET | `/api/customers/{id}` | Owner/Admin | Get a customer's profile |
| GET | `/api/customers/{id}/appointments` | Owner/Admin | A customer's appointment history |
| GET | `/api/customers` | Admin | List all customers |
| POST | `/api/customers` | Admin | Create a patient record (201) |
| PUT | `/api/customers/{id}` | Admin | Update a patient record |
| PATCH | `/api/customers/{id}/status` | Admin | Update patient Active/Inactive status |
| DELETE | `/api/customers/{id}` | Admin | Delete a patient record |

### Documents & Hospital Info — `/api`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/api/documents/extract` | None | Extract text from a PDF (page-by-page) |
| POST | `/api/documents/chunk` | None | Extract + chunk a PDF |
| POST | `/api/documents/index` | None | Extract + chunk + embed + store in Qdrant + sync hospital info |
| GET | `/api/documents` | Admin | List indexed Knowledge Base documents |
| PATCH | `/api/documents/{doc_id}` | Admin | Update document metadata/status + sync hospital info |
| DELETE | `/api/documents/{doc_id}` | Admin | Delete document + Qdrant vectors + sync hospital info |
| GET | `/api/hospital-info` | None | Return formatted hospital info derived from active PDFs |

### WebSocket Message Protocol (`/api/voice`)

**Server → Browser (JSON):**

| `type` | Payload | Meaning |
|---|---|---|
| `transcript` | `transcript`, `is_final`, `language` | User's interim or final transcript |
| `ai_thinking` | — | Transcript sent to orchestrator, awaiting response |
| `text_delta` | `delta` | Streaming AI text token delta |
| `ai_response` | `response`, `language`, `appointment?` | AI's complete text response |
| `ai_done` | — | TTS audio fully delivered |
| `booking_suggestions` | `stage`, `options`, `selected_id`, `suggestion_id`, `allow_other` | Selectable doctor/date/time chips |
| `booking_suggestions_clear` | — | Clear active booking suggestion chips |
| `booking_confirmed` | `appointment` | Confirmed booking payload for UI badge & highlight |
| `interrupt` | — | Stop all queued audio (barge-in) |
| `fallback` | `message` | Degraded response (e.g. turn processing error) |
| `error` | `message` | Fatal session error |

**Browser → Server (JSON / Binary):**

- Binary: Raw 16 kHz mono PCM16 frames from the `pcm-downsampler` AudioWorklet (3200-byte / 100 ms frames)
- JSON: `select_option` (`suggestion_id`, `option_id`), `text_input` (`text`), `speech_start`, `barge_in`

---

## 11. Development Guidelines

### Available Scripts

**Backend:**

```powershell
# Start with hot reload
uvicorn main:app --reload

# Run test scripts
cd backend
python Test/auth_db/test_auth.py
python Test/auth_db/test_db.py
python Test/rag/test_embeddings.py
python Test/rag/test_qdrant_connection.py
python Test/rag/test_rag_chat.py
python Test/appointments/test_appointment_agent.py
python Test/appointments/test_doctor_lookup.py
python Test/voice_e2e/test_booking_suggestions.py
python Test/voice_e2e/test_sarvam.py
python Test/benchmarks/benchmark_ttfa.py

# Create an admin account
python scripts/create_admin.py --name "Admin" --email "admin@example.com" --password "secure123"

# Seed doctors
python scripts/seed_doctors.py
```

**Frontend:**

```bash
npm run dev       # Start development server (http://localhost:3000)
npm run build     # Production build (webpack)
npm start         # Serve production build
npm run lint      # Run ESLint
```

---

### Adding RBAC Protection to New Endpoints

Import the dependency and add it to your route:

```python
from fastapi import APIRouter, Depends
from middleware.auth import require_authenticated_user, require_admin, AuthenticatedUser

router = APIRouter()

# Any logged-in user OR admin
@router.get("/my-resource")
async def get_resource(user: AuthenticatedUser = Depends(require_authenticated_user)):
    return {"user_id": user.user_id}

# Admin only
@router.get("/admin-resource")
async def admin_only(admin: AuthenticatedUser = Depends(require_admin)):
    return {"role": admin.role}
```

---

### RBAC Response Codes

| Code | Meaning |
|---|---|
| `401 Unauthorized` | No session, invalid token, or expired Redis session |
| `403 Forbidden` | Authenticated but role is insufficient |
| `1008 (WS close)` | Voice WebSocket opened without a valid session cookie |

---

### Indexing Business Documents for RAG

Before voice sessions can answer business-specific questions, index the relevant PDFs:

```bash
curl -X POST http://localhost:8000/api/documents/index \
  -F "business_id=your-hospital-id" \
  -F "file=@hospital-brochure.pdf"
```

Set `RAG_DEFAULT_BUSINESS_ID=your-hospital-id` in `.env` so voice sessions use these documents.

---

### NLP-Based MongoDB CRUD Tools (Groq GPT-OSS-120B + LangGraph)

`backend/services/crud_tools.py` exposes 8 predefined, Pydantic-validated hospital database tools bound to the authenticated caller's session (`user_id`, `user_name`, `user_email`, `user_role`) and integrated into `backend/services/orchestrator.py` via `crud_node`:

| Tool | Intent | Pydantic Schema | Confirmation Required |
|---|---|---|---|
| `check_doctor_availability` | READ | `CheckDoctorAvailabilityInput` | No |
| `get_doctor_details` | READ | `GetDoctorDetailsInput` | No |
| `get_patient_profile` | READ | `GetPatientProfileInput` | No |
| `update_patient_profile` | UPDATE | `UpdatePatientProfileInput` | No |
| `lookup_appointments` | READ | `LookupAppointmentsInput` | No |
| `book_appointment` | CREATE | `BookAppointmentInput` | Yes (`confirmed=True`) |
| `reschedule_appointment` | UPDATE | `RescheduleAppointmentInput` | Yes (`confirmed=True`) |
| `cancel_appointment` | DELETE | `CancelAppointmentInput` | Yes (`confirmed=True`) |

- **No arbitrary DB access:** The LLM only invokes these 8 predefined `StructuredTool`s and never accesses MongoDB directly.
- **Auth & Ownership:** Unauthenticated calls return `unauthorized`, and write operations delegate to `api.appointments` service functions which enforce ownership/RBAC.
- **Confirmation Gate:** `CREATE`, `UPDATE`, and `DELETE` tools return `confirmation_required` until `confirmed=True` is passed after explicit user confirmation.

---

### Pre-Production Considerations

- **Requirements hygiene:** remove the legacy `deepgram-sdk` / `faster-whisper` / `chromadb` entries from `requirements.txt` and pin `sarvamai` once the migration is final.
- **Doctor scheduling:** the current slot system uses a fixed 09:00–17:00 grid. Integrate real doctor calendars and service-specific durations before going live.
- **Appointment transactions:** for high-concurrency scenarios, use MongoDB multi-document transactions across `appointments` and `booking_slots`.
- **Document auth:** the `/api/documents/*` endpoints currently have no authentication — restrict them in production to admin-only access.
- **Cancellation policy:** add time-based rules for how close to the appointment time cancellation is allowed.
- **Notifications:** add email/SMS confirmation for bookings, cancellations, and reminders.
- **CORS:** restrict `allow_origins` in `main.py` to your specific production domain.
