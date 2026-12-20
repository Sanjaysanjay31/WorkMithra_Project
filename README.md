# WorkMithra — Multilingual AI-Assisted Blue-Collar Services Marketplace

[![Expo](https://img.shields.io/badge/Expo-SDK%2054-000020?style=flat-square&logo=expo)](https://expo.dev)
[![React Native](https://img.shields.io/badge/React_Native-0.81.5-61DAFB?style=flat-square&logo=react)](https://reactnative.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-~5.9.2-3178C6?style=flat-square&logo=typescript)](https://www.typescriptlang.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.131.0-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0.46-D71F00?style=flat-square&logo=sqlalchemy)](https://www.sqlalchemy.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Supabase-336791?style=flat-square&logo=postgresql)](https://supabase.com)
[![Socket.IO](https://img.shields.io/badge/Socket.IO-Realtime-010101?style=flat-square&logo=socketdotio)](https://socket.io)
[![Razorpay](https://img.shields.io/badge/Razorpay-Orders%20%2B%20Webhooks-3395FF?style=flat-square&logo=razorpay)](https://razorpay.com)

**WorkMithra** is a full-stack mobile and web marketplace (Expo iOS, Android, and Web + FastAPI/Socket.IO + Supabase PostgreSQL/Storage) connecting residential and business **Clients** with nearby skilled blue-collar **Workers** — including plumbers, electricians, carpenters, painters, mechanics, and technicians — across India.

WorkMithra brings together three core pillars in a single cohesive platform:

- **Nearby local worker discovery** combining voice- or text-driven AI intent extraction with deterministic Haversine distance, availability, rate, and rating matching.
- **Multilingual voice-first experience** supporting 12 Indian language codes (`en-IN` through `as-IN`) with real-time translated chat, a floating context-aware AI assistant, and sequential multi-provider AI fallback across Sarvam AI, Groq, and Google Gemini.
- **Verified work-before-payment transactions** driven by a shared booking lifecycle, mutual price negotiation, photo-backed work completion proof, server-verified Razorpay payments and webhooks, and Fernet-encrypted worker payout management.

---

## Quick start

From a freshly extracted project folder, open a terminal beside `package.json`. Install Python 3.12 with pip and venv, Node.js 22 LTS or newer and npm. Use a short local directory on Windows. The first run needs internet access to install packages. Demo mode checks ports 8000 and 8081 first and automatically selects alternatives if occupied.

```sh
python start.py --demo
```

Open the printed web address (normally **http://localhost:8081**). Select **User** and sign in with `customer@example.com` or **Worker** with `worker@example.com` and the temporary password printed in the terminal. Search for **Plumber** as the customer to find the sample worker. Press **Ctrl+C** to stop both services. Demo records and credentials expire when the demo stops.

The launcher creates `backend/.venv`, installs `backend/requirements.txt`, installs JavaScript dependencies with `npm ci` when `node_modules` is missing, and starts FastAPI and Expo. The demo ignores project environment files and uses a disposable SQLite database. It needs no provider credentials. Live email OTP, cloud uploads, hosted AI and payment processing require [configured development services](#setup-deployment--configuration).

| From the project root | Purpose |
|---|---|
| `python start.py --smoke-test` | Install, start the isolated demo, verify the API, login, search and HTML, then stop |
| `python test.py --benchmark` | Run only the search benchmark |
| `python test.py` | Run the benchmark, backend tests, coverage gate, frontend tests and TypeScript |
| `python start.py --check-only` | Install and validate the required development configuration without serving |
| `python start.py` | Start both services using your configured development database |

Use `py -3.12` on Windows or `python3.12` on macOS/Linux if that is how Python 3.12 is installed. If you already have a different JavaScript dependency tree, run `npm ci` after a lockfile change. Python requirements are rechecked when their file changes.

## Table of Contents

- [Problem Statement & Solution](#problem-statement--solution)
- [Core Features](#core-features)
- [End-to-End User Journey](#end-to-end-user-journey)
- [Multilingual Experience & AI Capabilities](#multilingual-experience--ai-capabilities)
- [System Architecture](#system-architecture)
- [Technology Stack](#technology-stack)
- [Database & Data Architecture](#database--data-architecture)
- [Key Engineering Decisions](#key-engineering-decisions)
- [Authentication & Role Management](#authentication--role-management)
- [Booking & Payment Workflows](#booking--payment-workflows)
- [Security & Data Privacy](#security--data-privacy)
- [API Overview](#api-overview)
- [API Examples](#api-examples)
- [Project Folder Structure](#project-folder-structure)
- [Setup, Deployment & Configuration](#setup-deployment--configuration)
- [Testing & Verification](#testing--verification)
- [Phase 2 Requirements Tracking](#phase-2-requirements-tracking)
- [Future Scope](#future-scope)
- [Conclusion](#conclusion)

---

## Problem Statement & Solution

### The Real-World Problem

Hiring skilled local tradespeople in India remains fragmented across informal referrals and disconnected messaging apps:

- **Difficulty discovering nearby local workers:** Clients need reliable, available local workers filtered by skill, distance, hourly rate, experience, and rating, while independent tradespeople benefit from consistent local visibility.
- **Regional language barriers:** Clients and workers often speak different regional languages (such as Telugu, Hindi, Tamil, Kannada, or English), making text-heavy booking apps and direct coordination difficult.
- **Trust and payment uncertainty:** Paying upfront risks incomplete work, while informal post-work promises expose workers to payment disputes without documented proof.
- **Unstructured pricing and scheduling:** Verbal quotes lack an agreed record, and uncoordinated schedules lead to conflicting bookings.
- **Disjointed earnings management:** Independent workers benefit from a single view of verified job payments, available balances, and protected payout details.

### The WorkMithra Solution

| Challenge | How WorkMithra Addresses It |
|---|---|
| **Local worker discovery & reach** | Location-aware smart matching (`GET /workers/smart-match`) with Haversine radius search, voice/AI domain extraction, live availability filtering, multi-key sorting, and structured worker profiles. |
| **Multilingual communication** | Voice search, floating AI assistant, and live translated chat across 12 Indian BCP-47 language codes (`en-IN`–`as-IN`), powered by local Unicode script detection and sequential AI fallback. |
| **Trust & payment protection** | Mandatory photo-backed `WorkReport` and client confirmation before Razorpay Checkout unlocks, followed by server-side HMAC payment verification and webhook reconciliation. |
| **Quote clarity & scheduling** | Mutual `propose-price` / `accept-price` negotiation locks `final_price`, while row-locked worker availability validation prevents overlapping bookings. |
| **Worker earnings & payout safety** | SQL-aggregated earnings dashboard (`GET /payments/worker/summary`), Fernet-encrypted bank account numbers, masked API display, password re-authentication, and balance-locked withdrawal requests. |

---

## Core Features

- **Dual-Role Cross-Platform App:** One Expo Router codebase (`app/_layout.tsx` + 16 screens) delivering dedicated Client and Worker experiences across Android, iOS, and Web.
- **Voice & Smart Worker Matching:** Combines query cleanup, debounced AI service-category extraction, lazy device GPS lookup, Haversine radius filtering, multi-facet filters, and deterministic multi-key ranking.
- **Floating Multilingual AI Assistant:** Draggable route-aware assistant (`components/ai-assistant.tsx`) offering screen-specific suggestions, guided onboarding steps on registration and worker profile screens, voice input/output, and persisted per-role conversation history (`/assistant/`).
- **Real-Time Translated Chat:** REST-persisted messaging (`POST /chat/`) with Socket.IO live delivery, 30-second background reconciliation, typing indicators, automatic translation to the recipient's saved `preferred_language`, and on-demand text-to-speech playback.
- **Structured Booking & Negotiation Lifecycle:** Canonical states from `pending` to `completed`, mutual price negotiation, weekly Mon–Sun availability slots, work-completion proof photos (up to 5 URLs), dispute resolution (`not_completed_pending_review → not_completed`), and unpaid job escalation (`unpaid`).
- **Razorpay Orders, Checkout & Webhooks:** One `Payment` record per Razorpay order, hardened native WebView and web modal Checkout (`components/RazorpayCheckout.tsx`), constant-time HMAC signature verification (`/payments/verify`), deduplicated webhooks (`/payments/webhook`), and optional post-payment receipt attachments.
- **Worker Earnings & Payout Management:** Real-time SQL-computed balances (`total_received`, `completed_earnings`, `pending_earnings`, `withdrawn_amount`, `pending_withdrawals`, `available_balance`), validated bank/IFSC or UPI profiles, Fernet-encrypted account storage, and withdrawal request tracking.
- **Bidirectional Verified Reviews:** Clients review workers and workers review clients independently (unique per `(booking_id, reviewer_role)`), supporting up to 5 photos per review, pseudonymized public reviewer names (`First L.`), and atomic worker average rating updates.
- **Role-Scoped Notifications & Push Alerts:** In-app notification inbox, real-time Socket.IO unread badge updates, booking-linked notification scoping, Expo Push delivery in native builds with automatic dead-token cleanup, and push token unregistration on logout.

### Local Worker Discovery & Matching

`app/homePage.tsx` and `backend/routers/workers.py` (`GET /workers/smart-match`) implement structured nearby worker discovery:

- **Search & filters:** `q` (wildcard-escaped `LIKE` across skill, name, and city), `min_wage`, `max_wage`, `min_experience`, `min_rating`, `min_jobs`, `verified_only` (filters on `workers.aadhaar_verified`), `availability` (`now` or `today`), `skip`, and `limit`.
- **Geolocation radius matching:** Device GPS (`expo-location`) is requested only when the client applies a distance filter, passing `lat`, `lng`, and `radius` (default `10 km`, clamped `0–100 km`). The backend computes clamped Haversine distance (`acos(clamped) * 6371`) directly in SQL.
- **Priority multi-key sorting:** `sort_by` accepts a single key or comma-separated list (`location`, `wage_asc`, `wage_desc`, `experience`, `rating`, `jobs`) with `NULLS LAST` handling and deterministic `id ASC` pagination.
- **Live presence control:** Workers choose from a shared status whitelist (`online`, `available`, `busy`, `offline`) synchronized across REST (`PUT /workers/{id}`) and Socket.IO (`set_status`) and persisted so `offline` workers are excluded from new bookings.

---

## End-to-End User Journey

A complete client-to-worker plumbing engagement flows through the platform as follows:

1. **Describe the requirement:** An authenticated client opens the Home screen (`app/homePage.tsx`) and types or speaks a request such as *"Need a plumber to fix a leaking kitchen pipe."*
2. **AI extracts the service category:** Query cleanup strips filler phrasing, and a debounced call to `POST /ai/extract` maps the natural-language request to a service domain (`"Plumber"`).
3. **Discover nearby matching workers:** The app queries `GET /workers/smart-match` using the extracted domain along with optional filters, sorting, and device coordinates (when a distance radius is selected) to display active local workers.
4. **Select a worker & negotiate price:** The client opens the worker's profile (`app/worker_info.tsx`), reviews ratings and completed job history, chats in their preferred language (`app/chat.tsx`), creates a booking (`POST /bookings/`), and negotiates via `propose-price` / `accept-price` until both sides lock `final_price`.
5. **Booking progresses through active stages:** The worker accepts the request (`pending → upcoming`) via `PUT /bookings/{booking_id}` and completes the scheduled visit.
6. **Complete work & upload proof:** The worker marks physical work done (`POST /bookings/{booking_id}/mark-work-complete`), uploads proof photographs via `POST /upload-review-image`, and submits the work report (`POST /bookings/{booking_id}/work-report`), transitioning the booking to `work_reported`.
7. **Client reviews proof & confirms completion:** The client previews the uploaded photographs and note in `app/bookings.tsx` and confirms completion (`POST /bookings/{booking_id}/confirm-work`), moving the booking to `client_confirmed` and unlocking checkout.
8. **Razorpay checkout:** The client opens `RazorpayCheckout` from an order created by `POST /payments/order` for the locked `final_price` in INR paise.
9. **Server verification & webhook reconciliation:** The backend verifies the Razorpay signature (`POST /payments/verify`) and reconciles Razorpay server events (`POST /payments/webhook` with deduplicated `webhook_events`), updating the payment record to `paid`, completing the booking (`completed`), recording `job_history`, incrementing worker stats, notifying the worker via Socket.IO and Expo Push, and enabling bidirectional reviews.

---

## Multilingual Experience & AI Capabilities

WorkMithra applies AI where unstructured speech and regional language understanding deliver direct user value, while keeping pricing, scheduling, authorization, and financial state strictly deterministic.

### AI Processing Flow

```mermaid
flowchart LR
    Input["Voice or Text Input"]
    Pre["Clean Query / Script Check"]

    STT["STT: Sarvam -> Groq -> Gemini"]
    LLM["LLM: Groq -> Gemini (-> HF)"]
    TR["Translate: Sarvam -> LLM"]
    TTS["TTS: Sarvam -> Gemini"]

    Out["SQL Smart Match / Reply / Audio"]

    Input --> Pre
    Input -->|"Audio"| STT --> Pre
    Pre -->|"/ai/extract & /ai/chat"| LLM --> Out
    Pre -->|"/ai/translate"| TR --> Out
    LLM -->|"/ai/tts"| TTS --> Out
```

### Supported AI Capabilities & Sequential Provider Chains

Every fallback chain executes **strictly sequentially** inside `backend/services/providers/orchestrator.py`. Each provider applies one internal retry on transient HTTP errors (`408`, `429`, `5xx`, or network failures) before handing off to the next provider.

| Capability | Endpoint | Priority Chain | `backend/.env.example` Preset | Code Default | Limits & Safeguards |
|---|---|---|---|---|---|
| **Speech-to-Text** | `POST /ai/stt` | Sarvam → Groq → Gemini | `saaras:v4` → `whisper-large-v3-turbo` → `gemini-transcribe-1` | `saaras:v3` → `whisper-large-v3-turbo` → `gemini-3.5-transcribe` | `15/min`, `10 MB`, audio magic-byte validation |
| **LLM Chat** | `POST /ai/chat` | Groq → Gemini *(→ optional HF)* | `openai/gpt-oss-120b` → `gemma-4-31b-it` | `llama-3.3-70b-versatile` → `gemini-3.6-flash` | `20/min`, `2,000` chars prompt, server base persona |
| **Intent / Field Extraction** | `POST /ai/extract` | Groq → Gemini *(→ optional HF)* | `openai/gpt-oss-120b` → `gemma-4-31b-it` | `llama-3.3-70b-versatile` → `gemini-3.6-flash` | `20/min`, `2,000` chars text, strict JSON object parser |
| **Text-to-Speech** | `POST /ai/tts` | Sarvam → Gemini | `bulbul:v4-flash` (`kavitha_te_conversation`) → `gemini-3.8-flash-lite-tts` (`Kore`) | `bulbul:v3` (`ishita`) → `gemini-3.1-flash-tts-preview` (`Kore`) | `15/min`, `1,000` chars, returns `audio/wav` |
| **Translation** | `POST /ai/translate` | Sarvam → LLM (`Groq → Gemini`) | Sarvam `/translate` → LLM prompt fallback | Same (short-circuits when `src == tgt`) | `30/min`, `5,000` chars |
| **Language Detection** | `POST /ai/detect-lang` | Sarvam | Sarvam `/text-lang-detection` | Safe `en-IN` flagged fallback | `30/min`, `2,000` chars |

### Provider-Specific Engineering

- **Sarvam AI** (`services/providers/sarvam.py`): Uses `mode="transcribe"` on `saaras:v3`/`v4` to preserve code-mixed speech (e.g., Telugu–English), maps `or-IN` to `od-IN` for `bulbul` TTS, and skips unsupported TTS languages cleanly.
- **Groq** (`services/providers/groq.py`): Maps BCP-47 language tags to ISO-639-1 for Whisper (omitting language for `auto`/`unknown`), and retries reasoning-model completions with an expanded token budget when reasoning exhausts the initial cap.
- **Google Gemini** (`services/providers/gemini.py`): Integrates with the Interactions API (`/v1beta/interactions`), supports both `steps[].content[]` and `candidates[]` shapes, and wraps raw 16-bit mono PCM (24 kHz) TTS output into valid RIFF/WAV audio.
- **Prompt & Output Controls:** `POST /ai/chat` enforces a server-owned persona prompt with target-language directives and bounded client context (`500` chars), followed by response trimming for voice readability. `POST /ai/extract` uses an untrimmed completion path so structured JSON parses reliably.

### Multilingual Support

- **12 AI languages** (aligned across `lib/ai.ts` and `backend/services/ai.py`): `en-IN` (English), `hi-IN` (Hindi), `te-IN` (Telugu), `ta-IN` (Tamil), `kn-IN` (Kannada), `ml-IN` (Malayalam), `mr-IN` (Marathi), `gu-IN` (Gujarati), `bn-IN` (Bengali), `pa-IN` (Punjabi), `or-IN` (Odia), and `as-IN` (Assamese).
- **Zero-latency local script detection:** `lib/ai.ts` identifies Indian Unicode scripts and plain English locally before falling back to `/ai/detect-lang`.
- **Localized UI chrome (`lib/i18n.ts`):** Core navigation, confirmations, chat labels, and search prompts switch dynamically across English (`en`), Telugu (`te`), Hindi (`hi`), Tamil (`ta`), and Kannada (`kn`), persisted independently across account sessions.
- **Cross-platform voice I/O:** Web uses the browser Web Speech API and HTML5 Audio; native builds record via `expo-av` (uploaded with `XMLHttpRequest`) and play synthesized WAV clips with markdown cleanup and 450-character sentence chunking.

### AI Processing vs. Deterministic Business Logic

| Layer | Responsibility |
|---|---|
| **External AI Models** | Native STT (`/ai/stt`), service-domain extraction (`/ai/extract`), onboarding `skill`/`hourly_rate` extraction (with regex fallback), contextual assistant chat (`/ai/chat`), cross-language translation (`/ai/translate`), TTS (`/ai/tts`), and ambiguous-text language detection (`/ai/detect-lang`). |
| **Rule-Based Heuristics** | Filler-word removal (`cleanQuery`), local Unicode script regex detection, missing-OTP quick replies, markdown stripping for voice playback, and onboarding field parsing (`name`, `phone`, `role`, `experience`, `location`, `timings`). |
| **Deterministic SQL & Security** | Worker discovery (`GET /workers/smart-match`) with escaped `LIKE` filters and clamped Haversine math, booking transitions, price locking, `bcrypt`/JWT/HMAC/Fernet cryptography, `Decimal` payment math, and SQL earnings/rating aggregation. |

---

## System Architecture

FastAPI serves as the single orchestration, security, and database boundary, wrapped inside `python-socketio`'s `ASGIApp` so REST endpoints and WebSockets run on the same server and port.

```mermaid
flowchart TB
    App["Client & Worker App (Expo SDK 54: iOS / Android / Web)"]
    API["FastAPI Backend (REST + Socket.IO ASGI)"]

    DB[("Supabase PostgreSQL / SQLite")]
    Storage[("Supabase Storage (all_images)")]
    Auth["Supabase Auth (Email OTP)"]
    AI["AI Providers (Sarvam, Groq, Gemini)"]
    Rzp["Razorpay (Orders & Webhooks)"]
    Push["Expo Push Service"]

    App <-->|"REST + Socket.IO (JWT)"| API
    App -->|"Checkout JS"| Rzp
    API --> DB
    API --> Storage
    API --> Auth
    API --> AI
    API --> Push
    API --> Rzp
    Rzp -->|"Webhook (HMAC)"| API
```

- **Thread-Safe REST → Socket.IO Bridge:** Synchronous SQLAlchemy routes run inside FastAPI's worker threadpool so database and outbound HTTP calls stay off the event loop. `backend/main.py` captures the ASGI loop in `_lifespan`, allowing `emit_to_user()` to push committed events via `asyncio.run_coroutine_threadsafe()`.
- **Database-Backed Realtime Resilience:** Database persistence drives every screen load, while Socket.IO emits and Expo Push deliver immediate updates. `app/chat.tsx` also runs a 30-second REST reconciliation check to merge any missed messages by ID.
- **Centralized Client Networking:** `lib/api.ts` manages `BASE_URL` resolution, Bearer token attachment, request timeouts (30 s default; 60–90 s for AI routes), structured error parsing, and automatic `401` session recovery.

---

## Technology Stack

| Layer | Technologies & Key Versions |
|---|---|
| **Frontend** | Expo SDK 54 (`~54.0.37`), React `19.1.0`, React Native `0.81.5`, Expo Router `~6.0.24`, TypeScript `~5.9.2` (`strict: true`, `reactCompiler: false`) |
| **Client Capabilities** | `expo-secure-store`, `@react-native-async-storage/async-storage`, `expo-av`, `expo-audio`, `expo-location`, `expo-image-picker`, `expo-notifications`, `react-native-webview`, `socket.io-client` (`^4.8.3`) |
| **Backend API** | FastAPI `0.131.0`, Uvicorn `0.41.0`, `websockets==15.0.1`, `python-socketio==5.16.1`, `python-multipart==0.0.22`, `slowapi==0.1.9`, `python-dotenv==1.2.1` |
| **Security & Validation** | `PyJWT==2.12.1`, `bcrypt==4.0.1`, `passlib==1.7.4`, `cryptography==44.0.3` (Fernet), `email-validator==2.3.0`, Pydantic v2 (via FastAPI) |
| **Data & Cloud Services** | SQLAlchemy `2.0.46`, `psycopg2-binary==2.9.11`, Supabase PostgreSQL (TLS), SQLite (local dev/tests), Supabase Storage (`all_images`), Supabase Auth (Email OTP) |
| **AI & Payments** | Sarvam AI, Groq, Google Gemini (Interactions API), optional Hugging Face Router, Razorpay Orders API & Checkout JS, `requests==2.32.5`, `httpx==0.28.1` |
| **Testing** | Backend: `pytest==9.0.3` + FastAPI `TestClient`; Frontend: `jest` (`^29.7.0`), `jest-expo` (`~54.0.0`), `@testing-library/react-native` (`^13.3.3`) |

---

## Database & Data Architecture

`backend/models.py` defines **20 SQLAlchemy ORM models**, initialized on startup with `Base.metadata.create_all()` plus non-destructive, dialect-aware column and index upgrades for PostgreSQL and SQLite.

- **Solid lines (`--`)** represent database-enforced foreign keys.
- **Dashed lines (`..`)** represent composite `(id, role)` relationships linking records across separate `users` and `workers` ID spaces.

```mermaid
erDiagram
    users ||--o{ bookings : "books"
    workers ||--o{ bookings : "fulfills"
    services ||--o{ bookings : "category"
    users ||--o{ workers : "optional user_id"
    workers ||--o| worker_bank_accounts : "payout"
    workers ||--o{ worker_services : "offers"
    services ||--o{ worker_services : "service"
    workers ||--o{ worker_availability : "slots"
    workers ||--o{ withdrawal_requests : "withdraws"
    bookings ||--o| work_reports : "proof"
    bookings ||--o{ payments : "orders"
    bookings ||--o{ ratings_reviews : "reviews"
    bookings ||--o| job_history : "history"
    bookings ||--o{ chat_messages : "optional"

    users ||..o{ user_profiles : "role=user"
    workers ||..o{ user_profiles : "role=worker"
    users ||..o{ notifications : "role=user"
    workers ||..o{ notifications : "role=worker"
    users ||..o{ push_tokens : "role=user"
    workers ||..o{ push_tokens : "role=worker"
    users ||..o{ assistant_history : "role=user"
    workers ||..o{ assistant_history : "role=worker"

    webhook_events {
        string event_id UK
    }
    email_verification {
        string email
    }
    otp_verification {
        string phone
    }
```

### Key Constraints & Indexes

| Table | Constraint / Index | Purpose |
|---|---|---|
| `users` / `workers` | Unique `email` (and `users.phone`); `ix_workers_city`, `ix_workers_skill` | Prevents duplicate identifiers per role and speeds up discovery queries |
| `worker_services` | `uq_worker_services_pair (worker_id, service_id)` | Ensures idempotent worker–service associations |
| `worker_availability` | `uq_worker_availability_day (worker_id, available_day)` | Guarantees one schedule slot per worker per weekday |
| `bookings` | `ix_bookings_user_created`, `ix_bookings_worker_created`, `ix_bookings_status` | Accelerates paginated booking feeds and status filtering |
| `payments` | Unique `razorpay_order_id`, unique `razorpay_payment_id` | Prevents order collisions and duplicate capture settlement |
| `webhook_events` | Unique `event_id` | Provides atomic idempotent deduplication for Razorpay webhooks |
| `work_reports` / `job_history` | Unique `booking_id` | Enforces one proof report and one history entry per booking |
| `ratings_reviews` | `uq_ratings_reviews_booking_role (booking_id, reviewer_role)` | Allows one client review and one worker review per booking |
| `user_profiles` | `uq_user_profiles_user_role (user_id, role)` | Prevents duplicate extended profile rows during concurrent loads |
| `push_tokens` | Unique `token` | Cleanly reassigns a device token on account switch |

---

## Key Engineering Decisions

- **Separate Client and Worker Account Models:** Clients (`users`) and workers (`workers`) carry distinct schemas — workers maintain `skill`, `experience_years`, `hourly_rate`, `timings`, `availability`, `current_status`, `rating`, job counters, and 1:1 payout records (`worker_bank_accounts`), while clients maintain personal address and verification fields. Separating the tables keeps schemas focused and lets one individual maintain independent Client and Worker profiles on the same email address without merging accounts.
- **Composite `(id, role)` Identity & Role-Aware Authorization:** Because `users.id` and `workers.id` increment independently, every authorization check, database query, notification audience, push token mapping, Socket.IO private room (`user_{id}` / `worker_{id}`), and Expo Router screen guard validates `(id, role)` together. Polymorphic tables (`user_profiles`, `notifications`, `push_tokens`, `assistant_history`, and chat sender/receiver columns) intentionally store explicit role columns alongside numeric IDs.
- **Strict Token-Version Equality & Atomic OTP Reset:** Session JWTs embed `tv` (`token_version`), and both REST (`backend/auth.py`) and Socket.IO (`backend/socket_events.py`) enforce exact equality (`token_version == current_version`) against the database. `POST /reset-password` updates every matching email account (`users` and/or `workers`) atomically in a single transaction while bumping `token_version` and clearing single-use hashed `reset_jti` values; `POST /change-password` updates and revokes the currently authenticated `(sub, role)` account.
- **Sequential AI Provider Fallback:** STT, LLM, TTS, and translation pipelines execute strictly one provider after another rather than fanning out in parallel. This avoids multiplying paid API calls on normal requests while still recovering transparently from rate limits, timeouts, server errors, and empty responses.
- **LLM Intent Extraction Paired with Deterministic SQL Matching:** Unstructured voice and text queries route through `POST /ai/extract` (debounced 600 ms, capped at 6 calls/session) to normalize requests into clean service domains, while distance math (clamped Haversine), wage/rating/experience filters, availability checks, and priority sorting execute deterministically in PostgreSQL/SQLite.
- **FastAPI as the Security & Orchestration Boundary:** Expo client bundles only receive `EXPO_PUBLIC_API_URL`. All database credentials, Supabase secret keys, `JWT_SECRET`, `BANK_ENCRYPTION_KEY`, AI provider keys, and Razorpay secrets remain strictly server-side behind validated, rate-limited endpoints.
- **Shared Booking-Status Specification:** `shared/booking-status.json` acts as the single canonical status registry imported by both `backend/booking_status.py` and `lib/booking-status.ts`, keeping backend transitions, frontend badges, and legacy status normalization synchronized.
- **Per-Order Payment Records & Dual Verification:** One `Payment` record is created per Razorpay order. Its lifecycle status is updated during payment verification and webhook reconciliation, while separate checkout attempts retain their own order records. Foreground `POST /payments/verify` delivers immediate completion, while signed `POST /payments/webhook` guarantees reliable reconciliation across disconnects and retries.
- **Reliable Cross-Platform File Uploads:** `lib/upload.ts` sends multipart image and native audio uploads via `XMLHttpRequest` for consistent compatibility across iOS, Android, and Web, while FastAPI validates streaming chunks (5 MB cap, magic-byte inspection, SVG rejection) and offloads blocking Storage HTTP calls via `asyncio.to_thread()`.

---

## Authentication & Role Management

- **OTP-Verified Registration:** `POST /send-otp` (5/min, 60 s cooldown per email) sends an email OTP through Supabase Auth. `POST /verify-otp` (10/min) issues two distinct short-lived, single-purpose HS256 tokens:
  - `email_verify` (`10 min`, hashed `jti` stored in `email_verification`): required by `POST /register` (preferred via `X-Verify-Token` header; query param also supported) and consumed atomically with row locking.
  - `password_reset` (`15 min`, hashed `jti` stored on matching `users` and/or `workers` rows): required by `POST /reset-password` and cleared on use.
- **Role-Aware Session JWTs:** `POST /login` validates credentials against the requested role's table (case-insensitive email or phone), checks `bcrypt` (72-byte ceiling enforced), derives the JWT `role` claim strictly from the database row, and issues a 7-day token carrying `sub`, `role`, and `tv` (`token_version`). Single-purpose tokens carrying a `purpose` claim are rejected as session credentials on both REST and Socket.IO.
- **Client Session Storage & Route Guards:** Native builds store JWT sessions in `expo-secure-store` (sanitized key `workmithra_auth`); web uses per-tab `sessionStorage`. `app/_layout.tsx` guards `USER_ROUTES` (`/homePage`, `/bookings`, `/profile`) and `WORKER_ROUTES` (`/worker_dashboard`, `/worker_bookings`, `/worker_payments`, `/worker_availability`, `/worker_profile`). Logout, role switch, password change, and `401` handling unregister push tokens, close Socket.IO, and clear all `workmithra:*` storage keys.
- **Admin Catalog Management:** `backend/scripts/seed_admin.py` provisions an `admin` account in `users` (with an explicit email and generated one-time password when omitted) to authorize writes to `/services`.

---

## Booking & Payment Workflows

### Canonical Booking Lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> upcoming: Worker accepts
    pending --> rejected: Decline / Cancel
    upcoming --> in_progress: Start OTP verified
    in_progress --> work_completed: Worker marks complete
    work_completed --> work_reported: Proof photos + price submitted
    work_reported --> client_confirmed: Completion OTP verified (worker enters code from customer)
    client_confirmed --> completed: Razorpay payment verified
    completed --> [*]: Reviews enabled

    work_reported --> not_completed_pending_review: Dispute
    not_completed_pending_review --> not_completed: Review resolution
    client_confirmed --> unpaid: Non-payment reported
```

- **Price Negotiation & Mismatch Safety:** Before `final_price` is locked, either participant proposes an amount via `POST /bookings/{booking_id}/propose-price` (`0 < amount <= 10,000,000`); only the opposite participant can accept via `POST /bookings/{booking_id}/accept-price` (preserving `original_agreed_price`). If a worker submits a differing `final_price` at completion, the original agreed price stays intact and `price_approval_required=true` blocks confirmation/payment until the customer decides via `POST /bookings/{booking_id}/approve-final-price`.
- **Two-Stage Booking-Scoped OTPs:**
  - **Start OTP (`phase="start"`):** Worker presses **Reached Customer** (`POST /bookings/{booking_id}/otp/request`), customer views the active 6-digit code in-app (`GET /bookings/{booking_id}/otp`, customer-only, `Cache-Control: no-store`), and worker verifies it (`POST /bookings/{booking_id}/otp/verify`) to transition `upcoming → in_progress` (`started_at`).
  - **Completion OTP (`phase="completion"`):** Generated only after the customer reviews proof photos (and resolves any pending price change) and taps **Work Done · Give OTP** (`POST /bookings/{booking_id}/otp/request { phase: "completion" }`). Only the customer can view the 6-digit code (`GET /bookings/{booking_id}/otp`, `Cache-Control: no-store`) and share it with the worker; the assigned worker enters/pastes and verifies it (`POST /bookings/{booking_id}/otp/verify` or `/confirm-work`) to transition `work_reported → client_confirmed` (`ended_at`). Customers receive `403` on self-verification and workers receive `403` on viewing/requesting it.
  - Stored in `booking_otps` with salted HMAC-SHA256 hashes (`otp_hash`) and Fernet ciphertext (`otp_ciphertext`, cleared on consume/expire/invalidate/supersede/lockout). Plaintext OTPs are never stored in DB, notifications, Socket.IO payloads, or logs.
- **Stage Integrity:** Generic `PUT /bookings/{booking_id}` permits only `pending → upcoming` (worker), pre-delivery `rejected`, and validated reschedules, while ignoring `final_price` and refusing terminal modifications or skipping lifecycle stages (`in_progress`, `work_completed`, `work_reported`, `client_confirmed`, `completed`).
- **Completion Proof & Optional Receipts:** `POST /bookings/{booking_id}/upload-proof` uploads worker proof photos (5 MB cap, magic-byte check, SVG rejected) under `work_proof/{booking_id}/...` in Supabase Storage bucket `all_images`. `WorkReport` requires 1–5 proof image URLs (cross-booking `work_proof/` paths rejected). `PATCH /payments/{booking_id}/proof` attaches optional post-payment receipt screenshots (up to 3 URLs) after payment verification.
- **Disputes & Non-Payment:** Eligible active bookings (`upcoming`, `in_progress`, `work_completed`, `work_reported`, `client_confirmed`) can be flagged into `not_completed_pending_review` (invalidating active OTPs and finalizing to `not_completed` on review submission) or escalated via `POST /bookings/{booking_id}/report-nonpayment` (post-completion unpaid jobs only), which records a 1-star worker review referencing work-report photos.

### Razorpay Payment & Webhook Workflow

```mermaid
sequenceDiagram
    actor Client
    participant API as FastAPI Backend
    participant Rzp as Razorpay
    actor Worker

    Client->>API: POST /payments/order
    API->>Rzp: Create order (INR, paise)
    Rzp-->>API: order_id
    API-->>Client: Checkout details

    Client->>Rzp: Pay via Razorpay Checkout
    Rzp-->>Client: payment_id + signature

    Client->>API: POST /payments/verify
    API->>API: Verify HMAC + mark paid + complete booking
    API-->>Worker: Notify (Socket.IO + Push)

    Rzp->>API: POST /payments/webhook (HMAC + Event-Id)
    API->>API: Deduplicate & reconcile payment
    API-->>Rzp: 200 OK
```

- **Order Creation Outside DB Locks:** `POST /payments/order` validates the booking first, calls Razorpay Orders API with exact `Decimal` paise conversion (`INR`, `payment_capture=1`), then re-locks the booking and inserts a new `Payment` row (`payment_status="created"`).
- **Atomic Completion:** `POST /payments/verify` validates the signature with `hmac.compare_digest`, sets `payment_status="paid"`, runs `complete_booking()` (marking `completed`, inserting `job_history`, incrementing worker counters atomically, and queueing worker notifications) in one database transaction, and emits `payment_received` and `booking_status_changed`.
- **Webhook Deduplication & Reconciliation:** `POST /payments/webhook` requires dedicated `RAZORPAY_WEBHOOK_SECRET`, verifies raw-body HMAC signatures, records `event_id` + `payload_hash` in `webhook_events`, validates `INR` currency and exact captured paise, handles `payment.failed`, flags rare second captures on an already-paid booking as `duplicate_paid`, and preserves terminal booking states.
- **Worker Earnings, Saved Payment Records & Withdrawals (`/worker_payments`):** Every Razorpay order and payment attempt (`created`, `paid`, `failed`, legacy `pending`) is saved in the `payments` table with `amount`, `payment_method`, unique `razorpay_order_id`, unique `razorpay_payment_id`, `razorpay_signature`, optional `payment_proof_image`, and timestamps. `GET /payments/worker/summary` aggregates verified `paid` earnings and balances directly in SQL. `POST /payments/withdraw` checks saved encrypted bank+IFSC or UPI details, locks the worker row, validates `Decimal` available balance, and prevents concurrent duplicate `pending` requests. Workers track verified `Paid` booking payments (`Received` tab, with receipt proof viewer) and **`Pending` / `Success` / `Failed`** withdrawal records (`Withdraw` tab, with `admin_note`) on `/worker_payments`.

---

## Security & Data Privacy

| Domain | Implemented Protection & Data Purpose |
|---|---|
| **Personal & Profile Data** | Stores contact details, city/pincode, preferred language, and optional coordinates solely for booking coordination, translation targeting, and nearby discovery. `GET /workers/{id}` and `GET /profiles/user/{id}` restrict email to self and share phone, alternate phone, and exact coordinates only with active or completed booking participants. Public review responses pseudonymize reviewer names (`First L.`). |
| **Authentication & Session Control** | `bcrypt` hashing (72-byte ceiling), fail-fast `JWT_SECRET`, single-use hashed `jti` digests for OTP verification/reset, HS256 JWTs with exact `token_version == current_version` checks on REST and Socket.IO, and `is_active` enforcement. |
| **Bank Account Encryption** | `WorkerBankAccount.account_number` is encrypted at rest using Fernet (`enc:v1:` prefix) with required startup-validated `BANK_ENCRYPTION_KEY`. APIs return `account_number_masked` only (`XXXX1234`), validate account/IFSC/UPI formats via regex, and require `current_password` re-authentication on `PUT /payments/bank-account`. |
| **Payment & Checkout Security** | Server-locked `final_price` in `Decimal` paise, constant-time HMAC-SHA256 verification on `/verify` and `/webhook`, unique gateway ID constraints, and hardened `components/RazorpayCheckout.tsx` (JSON script escaping for `<`, `>`, `&`, `\u2028`, `\u2029`; `originWhitelist` restricted to `checkout.razorpay.com` and `api.razorpay.com`; `event.nativeEvent.url` check in `onMessage`). |
| **Media & Supabase Storage** | Uploads via `/upload-profile-image` and `/upload-review-image` enforce a 5 MB streaming limit, reject SVGs, inspect magic bytes (JPEG, PNG, GIF, WebP), and store files in Supabase Storage bucket `all_images` under timestamped UUID paths (`{role}_{uid}/...` and `review_{role}_{uid}/...`) with `x-upsert: false`, returning direct public Storage URLs for rendering in the app. |
| **Location Data Usage** | `expo-location` (with browser geolocation & saved profile fallback) passes coordinates to compute SQL Haversine distances server-side (`filter_by_radius=false` on default browse to display real distances without hiding workers missing coordinates; `Distance N/A` shown when unset, and strict radius filtering enabled during searches/distance filters). Exact coordinates remain private. |
| **Transport, CORS & Rate Limits** | Explicit `ALLOWED_ORIGINS` (REST) and `SOCKET_CORS_ORIGINS` (Socket.IO) allowlists; `slowapi` rate limiting across auth/OTP (`5–10/min`), booking actions (`5–20/min`), chat (`30/min`), payments/withdrawals (`5–10/min`), uploads (`10/min`), reviews (`10/min`), assistant (`30/min`), and AI routes (`15–30/min`); Supabase TLS (`sslmode=require`) enforced automatically; escaped SQL `LIKE` wildcards; sanitized `/health` responses and key-free provider error logging. |
| **Credential Isolation** | Database URLs, `JWT_SECRET`, `BANK_ENCRYPTION_KEY`, `SUPABASE_KEY` (sent as `apikey`, with `Authorization: Bearer` added only for legacy `eyJ...` keys), Razorpay secrets, and AI API keys live exclusively in `backend/.env`. |

---

## API Overview

FastAPI exposes **11 core/auth/upload routes** plus **13 domain routers** (**92 total endpoints**; interactive OpenAPI docs at `/docs`).

| Prefix / Source | Endpoints | Auth & Role Scope |
|---|---|---|
| **Core & Auth** (`main.py`) | `GET /health`, `POST /send-otp`, `POST /verify-otp`, `POST /register`, `POST /login`, `POST /refresh`, `POST /change-password`, `POST /reset-password` | Public except `/refresh` & `/change-password` (Bearer JWT) |
| **Media Uploads** (`main.py`) | `POST /upload-profile-image`, `POST /upload-review-image`, `POST /bookings/{booking_id}/upload-proof` | Bearer JWT; image magic-byte check, 5 MB max (`upload-proof` worker-only) |
| **`/workers`** | `GET /workers`, `GET /workers/smart-match` (`filter_by_radius`), `GET /workers/{worker_id}`, `PUT /workers/{worker_id}` | Bearer JWT; `PUT` self worker only |
| **`/profiles`** | `GET/POST/PUT /profiles/me`, `GET/PUT /profiles/user/{user_id}`, `GET /profiles/worker/{worker_id}/reviews` | Bearer JWT; `PUT /user/{id}` self client only |
| **`/bookings`** | `POST /`, `GET /` (`status`, `skip`, `limit`), `GET /{booking_id}`, `PUT /{booking_id}`, `POST /{booking_id}/propose-price`, `POST /{booking_id}/accept-price`, `POST /{booking_id}/otp/request`, `GET /{booking_id}/otp`, `POST /{booking_id}/otp/verify`, `POST /{booking_id}/mark-work-complete`, `POST /{booking_id}/complete`, `POST /{booking_id}/work-report`, `GET /{booking_id}/work-report`, `POST /{booking_id}/approve-final-price`, `POST /{booking_id}/confirm-work`, `POST /{booking_id}/confirm-not-completed`, `POST /{booking_id}/report-nonpayment`, `POST /{booking_id}/mark-incomplete` | Bearer JWT; participants only; strict client/worker stage & OTP guards |
| **`/payments`** | `POST /order`, `POST /verify`, `POST /webhook`, `PATCH /{booking_id}/proof`, `GET /booking/{booking_id}`, `GET /worker/summary`, `POST /withdraw`, `GET /withdraw/history`, `GET /bank-account`, `PUT /bank-account` | Client: order/verify/proof; Worker: summary/withdraw/bank; Webhook: HMAC header |
| **`/reviews`** | `POST /`, `GET /` (`worker_id`, `user_id`, `mine`), `GET /{review_id}`, `DELETE /{review_id}`, `GET /worker/{worker_id}/summary`, `GET /user/{user_id}/summary` | Bearer JWT; role-gated creation & owner-only delete |
| **`/chat`** | `POST /`, `GET /{user_id}/messages`, `GET /conversation/{user_id}/{other_user_id}` (`other_role`) | Bearer JWT; strict `(id, role)` & booking membership check when `booking_id` is supplied |
| **`/notifications`** | `POST /push-token`, `DELETE /push-token`, `POST /`, `GET /`, `GET /unread-count`, `POST /{id}/read`, `POST /mark-all-read`, `DELETE /` | Bearer JWT; audience matches token role; booking-linked anti-spoofing |
| **`/services`** | `GET /`, `GET /{service_id}`, `POST /`, `PUT /{service_id}`, `DELETE /{service_id}` | Public reads; `admin` role for writes (backend catalog API) |
| **`/worker-services`** | `GET /`, `POST /`, `DELETE /{link_id}`, `DELETE /` | Bearer JWT; own worker only for writes (backend catalog API) |
| **`/availability`** | `GET /`, `POST /`, `PUT /{slot_id}`, `DELETE /{slot_id}` | Bearer JWT; own worker only for writes |
| **`/job-history`** | `GET /` (`worker_id`, `user_id`, `booking_id`, `with_worker`), `GET /{entry_id}`, `POST /`, `DELETE /{entry_id}` | Bearer JWT; participant-scoped; own worker only for writes |
| **`/ai`** | `POST /stt`, `POST /tts`, `POST /translate`, `POST /detect-lang`, `POST /extract`, `POST /chat` | Bearer JWT; per-IP rate limits & input size caps |
| **`/assistant`** | `GET /` (`skip`, `limit`), `POST /`, `DELETE /` | Bearer JWT; scoped to `(sub, role)` |

---

## API Examples

All examples below use representative placeholder values and reflect the exact implemented FastAPI routes, request payloads, and response schemas.

### 1. Worker Smart Matching

**`GET /workers/smart-match?q=Plumber&availability=now&sort_by=location,rating&lat=17.44&lng=78.38&radius=10&limit=5`**  
Auth: `Authorization: Bearer <jwt>` (Client or Worker)

```json
[
  {
    "full_name": "Ramesh Kumar",
    "phone": null,
    "email": null,
    "age": 32,
    "alternate_phone": null,
    "skill": "Plumber",
    "experience_years": 5,
    "bio": "Pipe repair and bathroom fittings specialist",
    "timings": "Mon-Sat 9am-6pm",
    "hourly_rate": 500.0,
    "availability": true,
    "current_status": "available",
    "profile_image": "https://your-project.supabase.co/storage/v1/object/public/all_images/worker_12/avatar.jpg",
    "city": "Hyderabad",
    "pincode": "500081",
    "location": "Madhapur, Hyderabad",
    "latitude": null,
    "longitude": null,
    "preferred_language": "te-IN",
    "id": 12,
    "rating": 4.8,
    "total_jobs": 42,
    "completed_jobs": 42,
    "aadhaar_verified": true,
    "created_at": "2026-10-01T09:15:00"
  }
]
```

### 2. AI Intent Extraction

**`POST /ai/extract`**  
Auth: `Authorization: Bearer <jwt>` (Client or Worker)

Request:
```json
{
  "text": "Need a plumber to fix a leaking kitchen pipe",
  "schema": "{ \"domain\": one of: Plumber, Electrician, Carpenter, Painter, AC Repair, Mechanic, Cleaner, Cook, Gardener, Tailor, or null if not relevant }"
}
```

Response (`200 OK`):
```json
{
  "domain": "Plumber"
}
```

### 3. Booking Creation

**`POST /bookings/`**  
Auth: `Authorization: Bearer <client_jwt>` (**Client role `user` only**)

Request:
```json
{
  "worker_id": 12,
  "booking_date": "2026-12-20",
  "booking_time": "10:30:00",
  "problem_description": "Leaking pipe under kitchen sink",
  "estimated_price": 500,
  "customer_address": "Madhapur, Hyderabad",
  "latitude": 17.4486,
  "longitude": 78.3908
}
```

Response (`200 OK`):
```json
{
  "id": 101,
  "user_id": 7,
  "worker_id": 12,
  "service_id": null,
  "booking_date": "2026-12-20",
  "booking_time": "10:30:00",
  "status": "pending",
  "problem_description": "Leaking pipe under kitchen sink",
  "estimated_price": 500.0,
  "final_price": null,
  "price_proposed_by": "user",
  "customer_address": "Madhapur, Hyderabad",
  "latitude": 17.4486,
  "longitude": 78.3908,
  "created_at": "2026-12-17T10:00:00",
  "user": { "id": 7, "full_name": "Ananya Rao", "profile_image": null },
  "worker": {
    "id": 12,
    "full_name": "Ramesh Kumar",
    "skill": "Plumber",
    "hourly_rate": 500.0,
    "rating": 4.8,
    "profile_image": "https://your-project.supabase.co/storage/v1/object/public/all_images/worker_12/avatar.jpg"
  }
}
```

### 4. Price Negotiation

**Step A — Counter-offer: `POST /bookings/101/propose-price`**  
Auth: `Authorization: Bearer <worker_jwt>` (either booking participant may propose)

Request:
```json
{
  "amount": 650
}
```

Response (`200 OK`): returns `BookingResponse` with updated proposal fields:
```json
{
  "id": 101,
  "status": "pending",
  "estimated_price": 650.0,
  "final_price": null,
  "price_proposed_by": "worker"
}
```

**Step B — Accept: `POST /bookings/101/accept-price`**  
Auth: `Authorization: Bearer <client_jwt>` (only the non-proposing participant may accept; empty request body)

Response (`200 OK`): returns `BookingResponse` with the locked final price:
```json
{
  "id": 101,
  "status": "pending",
  "estimated_price": 650.0,
  "final_price": 650.0,
  "price_proposed_by": "worker"
}
```

### 5. Payment Verification

**`POST /payments/verify`**  
Auth: `Authorization: Bearer <client_jwt>` (**Booking's Client `role="user"` only**)

Request:
```json
{
  "booking_id": 101,
  "razorpay_order_id": "order_ExampleOrder123",
  "razorpay_payment_id": "pay_ExamplePay456",
  "razorpay_signature": "<hmac_sha256_signature_hex>"
}
```

Response (`200 OK`):
```json
{
  "id": 44,
  "booking_id": 101,
  "user_id": 7,
  "worker_id": 12,
  "amount": 650.0,
  "payment_method": "razorpay",
  "payment_status": "paid",
  "transaction_id": "pay_ExamplePay456",
  "razorpay_order_id": "order_ExampleOrder123",
  "razorpay_payment_id": "pay_ExamplePay456",
  "paid_at": "2026-12-20T12:10:00",
  "payment_proof_image": null,
  "created_at": "2026-12-20T12:08:00"
}
```

---

## Project Folder Structure

```text
WorkMithra_Project/
├── app/                         # Expo Router (root _layout.tsx + 16 screens)
│   ├── _layout.tsx              # Auth/role guards, Socket.IO, push, i18n, AI assistant
│   ├── index.tsx                # Landing screen
│   ├── login.tsx                # Client/Worker login
│   ├── register.tsx             # OTP-verified role-based registration
│   ├── forgot-password.tsx      # 3-step OTP password reset
│   ├── homePage.tsx             # Client discovery, voice search, smart-match filters
│   ├── worker_info.tsx          # Worker details, booking form, history & reviews
│   ├── bookings.tsx             # Client bookings, negotiation, proof preview, Razorpay
│   ├── profile.tsx              # Client profile, UI language, password change, logout
│   ├── user_profile.tsx         # Worker-facing client profile & shared bookings
│   ├── worker_dashboard.tsx     # Worker overview, ratings, live presence toggle
│   ├── worker_bookings.tsx      # Worker job management & work-report upload
│   ├── worker_payments.tsx      # Earnings summary, masked bank/UPI form, withdrawals
│   ├── worker_availability.tsx  # Weekly availability slots
│   ├── worker_profile.tsx       # Worker profile, skills, language, password change
│   ├── chat.tsx                 # Real-time translated chat with STT/TTS & reconcile
│   └── notifications.tsx        # Role-scoped notification inbox
├── components/                  # 9 reusable UI components
│   ├── ai-assistant.tsx         # Draggable voice assistant & onboarding overlay
│   ├── RazorpayCheckout.tsx     # Hardened WebView (native) & modal (web) checkout
│   ├── booking-status-badge.tsx # Status pills across lifecycle states
│   ├── bottom-nav.tsx           # Role-specific bottom navigation
│   └── language-picker.tsx, avatar.tsx, frame-modal.tsx, themed-text.tsx, themed-view.tsx
├── lib/                         # 20 shared frontend helpers
│   ├── api.ts, auth-api.ts, ai.ts, upload.ts, socket.ts, storage.ts,
│   └── booking-status.ts, assistant-context.ts, assistant-history.ts, i18n.ts, push.ts, ...
├── shared/
│   └── booking-status.json      # Canonical booking statuses shared by FE + BE
├── backend/
│   ├── main.py                  # FastAPI + Socket.IO ASGI app, startup DDL, auth & uploads
│   ├── database.py              # SQLAlchemy engine, Supabase TLS, SQLite FK pragma
│   ├── models.py                # 20 SQLAlchemy ORM models
│   ├── schemas.py               # Pydantic v2 validation schemas
│   ├── auth.py                  # bcrypt, JWT, exact token_version, hashed single-use jti
│   ├── booking_status.py        # Python loader for shared/booking-status.json
│   ├── rate_limit.py            # Shared slowapi limiter
│   ├── socket_manager.py        # (role, id) connection & presence registry
│   ├── socket_events.py         # JWT socket handshake, private rooms, presence, CORS
│   ├── routers/                 # 13 domain routers
│   ├── services/                # ai.py, crypto.py, providers/{base,orchestrator,sarvam,groq,gemini}.py
│   ├── scripts/                 # seed_admin.py, seed_workers.py, verify_providers.py, legacy/
│   └── tests/                   # 24 pytest modules + conftest.py
├── __tests__/                   # 18 Jest + React Testing Library suites
├── Workmithra_phase_2_requirements.md # Phase-by-phase requirements & progress (R1–R5, NFR)
├── .env.example                 # Frontend environment template
├── app.json                     # Expo SDK 54 config & permissions
├── eas.json                     # EAS build profiles (development, preview, production)
└── package.json                 # Frontend scripts & dependencies
```

---

## Setup, Deployment & Configuration

### Configured development setup

Use the [quick start](#quick-start) for a self-contained demo. To connect external services, prepare a development database, Supabase Auth and Storage, Razorpay test credentials and any AI providers you need. The following manual steps are an alternative to the launcher. Keep existing environment files.

**1. Backend (Windows PowerShell):**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
cd ..
```

**macOS / Linux:**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp -n .env.example .env
cd ..
```

For a new database only, generate `JWT_SECRET` and `BANK_ENCRYPTION_KEY` in that order. Store them in `backend/.env` and set `DATABASE_URL`. Keep existing bank keys to preserve access to encrypted records.

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

**2. Frontend:**

```powershell
npm ci
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

**3. Optional Seeding:**

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\seed_admin.py --email admin@example.com
.\.venv\Scripts\python.exe scripts\seed_workers.py   # Seeds 6 sample Bangalore workers if empty
```

**4. Run Locally:**

```powershell
# Terminal 1 — Backend (REST + Socket.IO ASGI)
cd backend
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 0.0.0.0 --port 8000

# Terminal 2 — Frontend (Expo SDK 54)
npm start          # Interactive Expo dev server
npm run web        # Web preview
npm run android    # Native Android build
npm run ios        # Native iOS build (macOS)
npm run lint       # ESLint check
```

### Deployment & Configuration

| Service / Category | Required Configuration |
|---|---|
| **Frontend (`.env`)** | `EXPO_PUBLIC_API_URL` (auto-resolves Metro LAN IPv4 `:8000`, `10.0.2.2:8000`, or `127.0.0.1:8000` in dev; set explicitly for release builds). |
| **Security & Crypto (`backend/.env`)** | `JWT_SECRET` and `BANK_ENCRYPTION_KEY` (32-byte URL-safe base64 Fernet key) — validated on startup. |
| **Database (`backend/.env`)** | `DATABASE_URL` pointing to Supabase PostgreSQL (`5432` session / `6543` transaction pooler with `?sslmode=require`) or a local `sqlite:///...` URL. Tables and indexes initialize automatically on startup. |
| **Supabase (`backend/.env`)** | `SUPABASE_URL`, `SUPABASE_KEY` (backend-only), and `SUPABASE_BUCKET_NAME` (`all_images`). Enable Email OTP in Supabase Auth and create the `all_images` Storage bucket. |
| **AI Providers (`backend/.env`)** | `SARVAM_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, optional model/timeout overrides, and optional `HF_TOKEN`/`MODEL_NAME`. At least one configured provider must be available for each AI capability required by the deployment. Provider availability differs across STT, LLM, TTS, translation, and language detection. |
| **Razorpay (`backend/.env`)** | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and dedicated `RAZORPAY_WEBHOOK_SECRET`. Configure Razorpay webhooks to target `https://<your-backend>/payments/webhook` for `payment.captured`, `order.paid`, and `payment.failed`. |
| **Traffic & CORS (`backend/.env`)** | `RATE_LIMITING` (`1` default), `ALLOWED_ORIGINS`, `SOCKET_CORS_ORIGINS` (defaults to `ALLOWED_ORIGINS`), and `SOCKET_CORS_ALLOW_ALL` (`0` default). |
| **Production Backend Server** | Root directory `backend`, install via `pip install -r requirements.txt` (includes `websockets==15.0.1` for WebSocket upgrades), start with `uvicorn main:app --host 0.0.0.0 --port $PORT`, health probe `GET /health`. |
| **Expo & Native Builds (`app.json`, `eas.json`)** | `eas.json` defines `development`, `preview` (internal Android APK), and `production` (auto-increment) profiles, with `preview` and `production` setting `EXPO_PUBLIC_API_URL=https://workmithra.onrender.com`. Native `expo-av` audio and Expo Push Notifications run inside development/production builds; Android FCM builds use a per-environment `./google-services.json`. |

---

## Testing & Verification

Run `python test.py` from the project root. The same dependency installer runs on first use. Tests disable dotenv and use separate temporary SQLite databases. No running development server is needed. A failed stage returns a nonzero exit code.

- **Performance** — `python test.py --benchmark` seeds 100 workers, runs eight query cases six times and checks response content. Every measured request must finish in under 2,000 ms. The first cycle is excluded from warm median and nearest-rank p95. The maximum includes all 48 requests. SQL time includes cursor execution only. These local FastAPI TestClient timings exclude network latency, database seeding and server startup.
- **Backend** — pytest includes the [search-to-review integration test](backend/tests/test_work_report_flow.py). It covers Telugu search, worker selection, booking acceptance, both OTP phases, proof, mocked Razorpay verification and a customer review. Coverage.py measures statements and branches across the backend, excluding the virtual environment, migrations and tests. The runner enforces **60%** on the combined figure. See `backend/.coverage`.
- **Frontend** — Jest runs the component and logic suites, reports separate coverage for `app`, `components` and `lib` in `coverage/coverage-summary.json`, then TypeScript runs with `--noEmit`. The optional [browser journey](#browser-integration) measures query input through rendered results including the debounce.

- **Authentication & security coverage:** Tests validate email-verification gating, role isolation across overlapping `users`/`workers` IDs, exact `token_version` revocation, atomic dual-role OTP password reset with rollback, masked/encrypted bank details, and PII scoping.
- **Booking & payment coverage:** Tests verify sequential workflow guards, price negotiation locking, Razorpay order creation, HMAC verification, webhook deduplication, amount/currency rejection, withdrawal balance checks, and bidirectional review constraints.
- **AI integration coverage:** Automated test coverage validates AI integration flows, provider orchestration, fallback handling, response parsing, and multilingual request processing.

---

## Phase 2 Requirements Tracking

WorkMithra Phase 2 enhancements are implemented and tracked phase-by-phase in [Workmithra_phase_2_requirements.md](Workmithra_phase_2_requirements.md), covering **R1–R5** and **NFR** (status tables, database migrations, API changes, security guarantees, acceptance checklists, and verified test results).

- **R1 (Service Booking Flow — R1.1–R1.4):** Complete and verified in automated tests (multilingual Telugu/English search, homepage worker cards with rating/normal price/distance, two-stage OTP booking handover with mandatory proof photos and saved payment/withdrawal ledger on `/worker_payments`, and mutual 1–5 star ratings).
- **R2–R5 & NFR:** Implementation details, measurements and verification scope are recorded in [Workmithra_phase_2_requirements.md](Workmithra_phase_2_requirements.md).

---

## Future Scope

- **Automated Worker Payouts:** Integrate RazorpayX (or equivalent UPI/IMPS disbursement APIs) with webhook-driven settlement updates for `withdrawal_requests`.
- **Redis-Backed Horizontal Scaling:** Extend `slowapi` rate limiting, Socket.IO room broadcasts, and OTP cooldown tracking with Redis for multi-instance deployments.
- **Expanded Full-App Localization:** Build on `lib/i18n.ts` to cover all screen labels and workflows across all 12 supported Indian languages, alongside persisted per-language chat translations.
- **Admin Operations Dashboard:** Dedicated web console for managing the `/services` catalog, reviewing dispute escalations (`not_completed_pending_review`), and reconciling `duplicate_paid` payment records.
- **Live KYC & Semantic Discovery:** Pair the existing `aadhaar_verified` flag with authorized identity-verification workflows and explore embedding-based search alongside SQL Haversine matching.
- **Offline Action Sync:** Expand local `AsyncStorage` caching with an idempotent mutation queue for low-connectivity regions.

---

## Conclusion

**WorkMithra** delivers a complete, practical foundation for trustworthy local service hiring across India. By uniting **location-aware nearby worker discovery**, **multilingual voice-first AI with resilient sequential fallback**, **role-aware `(id, role)` security across separate Client and Worker accounts**, **proof-backed work-before-payment workflows**, **server-verified Razorpay transactions with deduplicated webhooks**, and **Fernet-encrypted worker payout management**, the project demonstrates cohesive full-stack architecture backed by automated testing and clean engineering discipline.


## Web demo and integration checks

### Environment variables

Use [backend/.env.example](backend/.env.example) and [.env.example](.env.example) as templates for configured development. The isolated demo generates its own keys.

| Location | Variables | Use |
|---|---|---|
| Backend | `DATABASE_URL`, `JWT_SECRET`, `BANK_ENCRYPTION_KEY` | Development database, session signing and durable Fernet key. Startup creates tables and applies schema changes. |
| Backend | `ALLOWED_ORIGINS`, `SOCKET_CORS_ORIGINS`, `RATE_LIMITING` | Local web origin `http://localhost:8081` and API limits |
| Backend | `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_BUCKET_NAME` | Email verification and file storage |
| Backend | `SARVAM_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY` | Optional speech and AI providers |
| Backend | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Payment sandbox and webhook verification |
| Frontend | `EXPO_PUBLIC_API_URL`, `EXPO_PUBLIC_CARTO_API_KEY` | Public API address and optional map key. Configured startup uses `http://127.0.0.1:8000`. |

Keep secrets out of public Expo variables. Use a dedicated development database. Never use production data in the demo or tests.

### Browser integration

After the quick start, use a separate PowerShell window with Chrome installed. This optional test requires a web export and Playwright.

```powershell
$env:EXPO_NO_DOTENV='1'
$env:EXPO_PUBLIC_API_URL='http://127.0.0.1:8000'
npx expo export --platform web --output-dir dist
Push-Location backend
.\.venv\Scripts\python.exe -m pip install playwright==1.66.1
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -q -s tests/browser_journey.py
Pop-Location
```

Close the test shell to clear the overrides. The browser journey uses installed Chrome, the static export and intercepted HTTP calls routed to FastAPI TestClient. It injects an isolated authenticated session, selects Telugu, measures input through two animation frames after rendering, opens the worker and books at 360 px. API helpers continue the same booking through acceptance, both OTPs, proof, simulated Razorpay and review. No live OTP delivery, payment, network SLA or production database is exercised.

### Accessibility demo

Use the web toolbar to select English, తెలుగు or हिन्दी. Language is stored on the device independently of chat translation. The four-step guide opens on the first visit to customer home and worker dashboard independently. Skip or finish to remember the choice. Replay with Guide from any screen, including Profile. Search for ప్లంబర్, then press వినండి on the results. Use ఆపండి to stop. Listen uses matching en-IN, te-IN or hi-IN browser voices. When the selected voice is unavailable or fails to start, Listen loads the matching synthetic MP3 and clip index from public/ on demand using Web Audio. Serve these files from the site root. To regenerate them, install espeakng-loader==0.2.4 and ffmpeg, then run python scripts/build_voice_pack.py. The app does not read OTP digits or credentials. This feature targets web. Existing assistant and chat audio remain separate.

Serve the static build in one terminal and run Lighthouse in another.

```powershell
npx serve dist -l 8891
npx lighthouse@13.9.1 http://localhost:8891/ --chrome-flags="--headless" --output=html --output-path=./lighthouse.html
```

Check accessibility separately from performance. Use Chrome responsive mode at 360×800, 375×812, 390×844 and desktop. Inspect controls and dialogs in all languages, including focus, speech and long labels. A public landing-page audit does not certify authenticated screens. User messages and names retain their original text. System notifications use fixed templates. Job details, typed reasons, externally authored course content and third-party UI can retain the original language. Unknown server failures use a localized retry prompt.
