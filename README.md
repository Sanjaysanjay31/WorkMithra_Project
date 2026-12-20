# WorkMithra — Multilingual AI-Assisted Blue-Collar Services Marketplace

[![Expo](https://img.shields.io/badge/Expo-SDK%2054-000020?style=flat-square&logo=expo)](https://expo.dev)
[![React Native](https://img.shields.io/badge/React_Native-0.81.5-61DAFB?style=flat-square&logo=react)](https://reactnative.dev)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.131.0-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Supabase-336791?style=flat-square&logo=postgresql)](https://supabase.com)

**HackWithAditya 2026 · Phase 2 · Team Idempotent · HWA26-BVMR**

**WorkMithra** connects households and businesses in India with nearby plumbers, electricians, carpenters, painters, mechanics and technicians across web and mobile.

- **Local worker discovery.** Customers can search by voice or text, compare prices and find available workers nearby.
- **Multilingual communication.** English, Telugu and Hindi screens, translated chat, spoken alerts and a guided introduction help customers and workers coordinate.
- **Verified work before payment.** Agreed prices, two-stage OTP verification and photo reports give both parties a record of the job.
- **Skill development.** Local booking demand guides workers toward short Telugu lessons, quizzes and certificates.

[Quick start](#quick-start) · [3-minute demo](docs/WorkMithra-demo.mp4) · [Phase 2 requirements](Workmithra_phase_2_requirements.md) · [Evidence and logs](EVIDENCE.md)

Run `python start.py --demo` from the project root with Python 3.12 and Node.js 22+. The demo generates its own credentials.

## Problem Statement & Solution

### The Real-World Problem

Hiring tradespeople in India often depends on referrals and conversations scattered across messaging apps.

- **Finding nearby workers.** Customers need to compare skills, distance, availability, rates, experience and ratings. Workers with few reviews struggle to get noticed.
- **Regional language barriers.** A Telugu-speaking customer and a Hindi-speaking worker may struggle to explain a repair, agree on a price or follow written booking instructions.
- **Trust and payment uncertainty.** Customers risk paying for unfinished work. Workers need proof of completion and the agreed price to resolve payment disputes.
- **Pricing and scheduling conflicts.** Verbal quotes are hard to verify, and appointments arranged across chats can lead to double bookings.
- **Tracking earnings.** Independent workers need one place to check verified payments, available balances and pending withdrawals while keeping bank details private.

### The WorkMithra Solution

| Challenge | How WorkMithra addresses it |
|---|---|
| **Local worker discovery and reach** | Voice or text search identifies the trade. `GET /workers/smart-match` uses Haversine distance, availability and service profiles to rank nearby workers. Qualified newcomers can appear in the top three. |
| **Multilingual communication** | Customers can ask **“నాకు ప్లంబర్ కావాలి”** (*I need a plumber*). Voice search, translated chat and a floating AI assistant help both parties coordinate. The AI layer recognizes 12 language codes. The web app offers English, Telugu and Hindi. |
| **Trust and payment protection** | A start OTP confirms arrival. The customer reviews the photo report before issuing a completion OTP. Verification unlocks Razorpay Checkout. The server checks payment signatures and reconciles webhooks. |
| **Quote clarity and scheduling** | Both parties can propose and accept a price. WorkMithra records the agreed amount, requires customer approval for changes and checks the worker’s schedule before reserving a slot. |
| **Earnings and payout safety** | `GET /payments/worker/summary` shows earnings and available balances. WorkMithra encrypts bank account numbers with Fernet, masks them on screen, requires a password for payout changes and checks the balance before withdrawals. |

## System Architecture

FastAPI and Socket.IO share one server. The API stores booking and payment records, while Socket.IO delivers live updates. Demo mode uses SQLite. Configured deployments can connect to PostgreSQL and the external services shown below.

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

## Technology Stack and Engineering Decisions

| Layer | Technology | Purpose |
|---|---|---|
| Client | Expo SDK 54, React Native, Expo Router, TypeScript | Shared screens for Android, iOS and web |
| API | FastAPI, Uvicorn, Pydantic | Request validation, role checks and booking workflows |
| Real-time updates | Socket.IO, Expo Push | Chat, worker presence, booking alerts and notifications |
| Data | SQLAlchemy, PostgreSQL, SQLite | Persistent bookings and payments, isolated local demos and tests |
| Authentication and storage | JWT, bcrypt, Supabase Auth and Storage | Role-based sessions, email verification and proof photos |
| AI and language | Sarvam, Groq, Gemini, Web Speech API | Voice search, translation, guided help and read-aloud |
| Payments | Razorpay Orders, Checkout and webhooks | Payment verification and reconciliation |
| Testing | pytest, Jest, TypeScript, Playwright | API, component, type and browser checks |

### Key engineering decisions

- **Role-aware identity.** Customer and worker IDs can overlap. The API checks both ID and role when authorizing a booking, opening a private chat or delivering a notification.
- **Shared booking states.** The app and API use [one status map](shared/booking-status.json) to decide which actions are available at each stage.
- **Reliable scheduling.** PostgreSQL row locks serialize competing requests for the same worker while the server checks the selected date and time.
- **Persistent chat.** Messages are saved through REST and delivered through Socket.IO. The chat screen periodically fetches recent messages and merges them by ID after a connection interruption.
- **AI-assisted search.** AI interprets the request. Explicit rules determine worker ranking, price approval, access permissions and payment status.

## Quick start

Install **Python 3.12** with pip and venv, **Node.js 22+** and **npm**. Run from the project root.

```sh
python start.py --demo
```

The first run needs internet. No `.env` file is required. If needed, replace `python` with `py -3.12` on Windows or `python3.12` on macOS and Linux.

1. Open the printed web address, usually [localhost:8081](http://localhost:8081). Both demo accounts use the temporary password printed in the terminal.
2. Select **User** and sign in as `customer@example.com`. Search for **Plumber** or **ప్లంబర్**, open the worker’s profile and request a booking.
3. In a separate browser profile, select **Worker** and sign in as `worker@example.com`. Open **My Requests**, switch to Telugu or Hindi and press **Listen**. Accept the request and check the customer’s booking status.
4. Press **Ctrl+C** to stop both services and discard the demo data.

The launcher installs dependencies, seeds a temporary SQLite database and selects free ports. Live email OTPs, cloud uploads, hosted AI and Razorpay require [service configuration](#environment-variables). The [booking integration test](backend/tests/test_work_report_flow.py) covers the full flow with simulated payment responses.

## Phase 2 at a glance

| Requirement | Max points | What to check |
|---|---:|---|
| R1 · Service booking | 10 | [Booking workflow](#booking-and-payment-workflow) with a verified-only filter, start and completion OTPs, photo proof, payment and mutual ratings. |
| R2 · Worker matching | 9 | [Ranking](#worker-matching-and-price-comparison) found a relevant worker in the first three results in **29/30 (96.67%)** labelled cases and **38/40 (95%)** harder synthetic cases. |
| R3 · Skill development | 7 | [Local demand](#skill-development-from-local-demand) leads to Telugu lessons, five-question quizzes and certificates at **60%**. |
| R4 · Security | 7 | [Role checks](#security-and-privacy), private contact details, encrypted payout data and admin audit logs. |
| R5 · Accessibility | 5 | [English, Telugu and Hindi](#multilingual-search-and-accessibility), spoken requests, a replayable guide and **22 routes** checked at 360 px. |
| NFR · Engineering | 4 | [356 automated tests passed](#testing--verification), **70.57%** backend coverage and a **433.6 ms** maximum across 11 local Chrome searches. |

## Core Features

| Role | Main tasks |
|---|---|
| Customer | Search by voice or text, compare workers, negotiate, book, review proof, pay and rate the service. |
| Worker | Publish skills and availability, listen to requests, submit proof, track earnings and learn from local demand. |
| Administrator | Review complaints, manage service records and inspect audit history. |

### End-to-End User Journey

A customer types or says **“నాకు ప్లంబర్ కావాలి”** (*I need a plumber*). WorkMithra identifies the trade and displays nearby workers. The customer compares local prices, chooses a time and sends a request. The worker can listen to the booking in a preferred language and discuss the job in translated chat.

The customer and worker use separate codes to confirm arrival and completion. After payment, both can review the job. The worker can follow earnings in **Payments** and explore relevant training in **Skill Development**.

## Booking and payment workflow

| Stage | Customer | Worker |
|---|---|---|
| Discover | Compare service price, rating, distance and availability. Optionally select **Verified only**. | List services, prices and weekly availability. |
| Agree | Choose a date and time, describe the job and propose a budget. | Review the request, discuss it in translated chat, accept, counter or decline. |
| Start | Share the start OTP when the worker arrives. | Verify the code to start the job. |
| Complete | Review the proof photos, approve any changed price and generate the completion OTP. | Submit a work report with 1–5 photos and verify the completion OTP. |
| Settle | Pay the confirmed amount and leave a 1–5 star review. | Check payment history and earnings, request a withdrawal and review the customer. |

**What if the price changes?** Suppose both parties agreed to ₹500 and the worker reports ₹650 after replacing a part. WorkMithra preserves the ₹500 agreement and blocks completion verification and payment until the customer approves the change. The worker can report non-payment, and the customer can report unfinished work.

### Booking lifecycle

```text
pending → upcoming → in_progress → work_completed
        → work_reported → client_confirmed → completed
```

### Payments, earnings and withdrawals

- **Price agreement.** Either party can propose a price. Acceptance records `final_price` against the booking.
- **Payment verification.** The API creates a Razorpay order in paise for the approved amount and verifies the returned signature. Webhook events are recorded to handle repeat deliveries.
- **Earnings.** The worker dashboard shows received payments, pending withdrawals, completed withdrawals and the available balance.
- **Payouts.** Workers can save bank and IFSC details or a UPI ID. The server checks the available balance and any pending withdrawal before accepting another request.

## Worker matching and price comparison

The default [smart search](backend/routers/workers.py) applies the customer’s filters before ranking up to 500 candidates. **Verified only** requires identity verification and a passed practical assessment. Customers can also sort explicitly by distance, rating, price, experience or completed jobs.

| Ranking factor | Weight | How it works |
|---|---:|---|
| Skill | 40% | Compares listed services and the worker’s trade with exact terms, synonyms and related trades. |
| Distance | 25% | Calculates distance from coordinates. The card shows **Distance N/A** when location is missing. |
| Rating | 20% | Adjusts the average for review count so a single five-star review carries less weight than a consistent history. |
| Availability | 15% | Checks current status and weekly slots against the requested date and time. |

**Visibility for new workers.** If the first three results contain no qualifying newcomer, the [ranker](backend/services/matching.py) can place one available, skill-matched newcomer third. The first two positions stay unchanged. Workers qualify with at most five completed jobs or an account created within 30 days.

**Local price comparison.** The [price service](backend/services/price_fairness.py) compares at least three prices for the same service or trade, area and billing unit. A price within 10% of the local average is marked near average. With fewer observations the app reports insufficient data. Customers can set a budget separately.

### How well does matching work?

A **Top-3 hit** means at least one of the first three workers meets the scenario’s criteria. The [30 labelled cases](backend/evaluation/matching_eval_dataset.json) produced **96.67%** against the 80% target. A separate benchmark compared three ranking strategies on larger pools of 12–40 workers per search.

| Method on 40 held-out synthetic searches | Top-1 hit | Top-3 hit |
|---|---:|---:|
| Nearest first | 35% | 75% |
| Highest rating first | 32.5% | 80% |
| **WorkMithra with newcomer visibility** | **85%** | **95%** |

The newcomer rule promoted a worker in **32 of 40 searches** while maintaining **38/40 Top-3 hits**. The [ranking audit](docs/EVIDENCE.md#ranking-audit) compares precision, recall and newcomer visibility with the rule enabled and disabled.

## Skill development from local demand

A worker can open **Worker Profile → Skill Development → Explore Recommended Skills** to see what customers nearby have requested and why a lesson is relevant.

- **Find a gap.** The [demand service](backend/services/skill_demand.py) looks for at least five non-cancelled requests from three distinct customers in the same area and trade over 90 days. It excludes skills already listed in the worker’s profile, services or certificates.
- **Explore the map.** Filter demand by city, area, trade, skill and time period. The heatmap uses approximate service areas to protect customer addresses.
- **Learn and demonstrate progress.** Choose a short Telugu video lesson and answer five questions. The server grades the attempt. A score of **3/5** earns a downloadable certificate. Workers can retry and track progress in **My Learning**.

In the [learning test](backend/tests/test_learning.py), five local requests in Visakhapatnam led to a switchboard installation recommendation for an electrician. [Lesson catalog and sources](backend/LEARNING.md#source-register)

## Multilingual Experience & AI Capabilities

**English · తెలుగు · हिंदी** — The web language switch persists across reloads. Customers and workers can replay the four-step onboarding with **Guide** and listen to each step.

- **Search by voice or text.** Local [search rules](lib/search-intent.ts) recognize common service names and suggest explicit budget, radius, date and time constraints for confirmation. The AI service can interpret conversational requests, translate chat and answer questions in the assistant.
- **Listen to a request.** On [Worker Requests](app/worker_bookings.tsx), **Listen** reads the customer, service, appointment, agreed amount, status and next action. **Stop**, selecting another request or changing language cancels playback. Opt-in alerts announce important changes once. OTP instructions omit the code itself.
- **Use a small phone.** Wrapping labels, keyboard focus, accessible names and 44 × 44 px language and guide controls support narrow screens. [Chrome checks](docs/EVIDENCE.md#web-checks) found no horizontal page overflow in 66 initial views across the three languages. Lighthouse accessibility scored 100/100 on the landing page.

**Voice playback.** The [Chrome test](backend/tests/browser_worker_voice.py) confirmed English speech start and finish and detected audio from the Telugu and Hindi fallback packs. These packs play translated phrases and numbers when a matching device voice is unavailable.

### AI processing and provider selection

```text
Voice or text → service identification → confirmed filters
              → nearby worker search → ranked profiles
```

The [AI provider layer](backend/services/providers/orchestrator.py) tries configured providers in sequence. Common service terms can also be recognized locally.

| Capability | API route | Provider order |
|---|---|---|
| Speech recognition | `POST /ai/stt` | Sarvam → Groq Whisper → Gemini |
| Service extraction | `POST /ai/extract` | Groq → Gemini |
| Assistant | `POST /ai/chat` | Groq → Gemini |
| Chat translation | `POST /ai/translate` | Sarvam → language model fallback |
| Hosted speech | `POST /ai/tts` | Sarvam → Gemini |

### Using the web voice controls

1. Choose **తెలుగు** and search for **ప్లంబర్**. Select **వినండి** to hear the result and **ఆపండి** to stop.
2. On **My Requests**, switch between **Present Requests** and **Past Requests**. Each Listen button uses that booking’s data.
3. Enable voice alerts to hear important changes in the selected language. The app remembers which updates it has announced.
4. Select **Guide** for a spoken introduction to the current role.

The [floating assistant](components/ai-assistant.tsx) offers help relevant to the current screen. Chat translation follows the recipient’s language preference.

## Security and privacy

- **Access control.** The server checks signed sessions, roles and booking ownership. Only customers and workers can register publicly. Invalid credentials return `401`, forbidden actions `403`, invalid inputs `422` and rate-limited requests `429`.
- **Personal data.** Public results show distance while hiding phone numbers and exact coordinates. Passwords use bcrypt. Worker bank account numbers use Fernet encryption and appear masked in responses.
- **Accountability.** Admins can review complaints and [audit records](app/admin_audit_logs.tsx) with the actor, role, action, resource, timestamp and outcome. [Security tests](backend/tests/test_r4_security.py) cover role isolation, validation, rate limiting and audit events.

## Database & Data Architecture

| Area | Main records | Relationship |
|---|---|---|
| People | `users`, `workers`, `user_profiles` | Customer and worker accounts have distinct profile fields. |
| Discovery | `services`, `worker_services`, `worker_availability` | Each worker can list several services and weekly slots. |
| Jobs | `bookings`, `booking_otps`, `work_reports` | The booking ties both parties to the agreed price, verification steps and proof. |
| Payments | `payments`, `webhook_events`, `withdrawal_requests` | Payment records support reconciliation and worker balances. |
| Feedback | `rating_reviews`, `notifications`, `audit_logs` | Reviews, updates and administrative actions retain their context. |

[Database schema and constraints](docs/REFERENCE.md#core-marketplace-schema)

## API Overview

Open `/docs` on the running FastAPI server for the interactive API reference. The default address is [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

| Operation | Endpoint |
|---|---|
| Sign in | `POST /login` |
| Find workers | `GET /workers/smart-match` |
| Create a booking | `POST /bookings/` |
| Negotiate | `POST /bookings/{id}/propose-price` and `POST /bookings/{id}/accept-price` |
| Request or verify an OTP | `POST /bookings/{id}/otp/request` and `POST /bookings/{id}/otp/verify` |
| Submit proof | `POST /bookings/{id}/work-report` |
| Approve a changed amount | `POST /bookings/{id}/approve-final-price` |
| Pay and confirm | `POST /payments/order` and `POST /payments/verify` |
| Review a job | `POST /reviews/` |
| View earnings | `GET /payments/worker/summary` |
| Explore skill demand | `GET /learning/demand` |

[API request and response examples](docs/REFERENCE.md#api-examples)

## Project Folder Structure

```text
WorkMithra_Project/
├── app/                    Expo Router screens for customers, workers and admins
├── components/             Shared controls, chat, voice alerts and onboarding
├── lib/                    API client, localization, speech and search helpers
├── shared/                 Booking status definitions
├── public/                 Web assets and language audio packs
├── backend/
│   ├── main.py             FastAPI and Socket.IO application
│   ├── routers/            Booking, payments, workers and learning endpoints
│   ├── services/           Matching, pricing, AI and skill recommendations
│   ├── evaluation/         Labelled cases and ranking benchmarks
│   └── tests/              Backend and browser integration checks
├── __tests__/              Frontend tests
├── docs/                   Walkthrough, technical reference and benchmarks
├── start.py                Local demo and configured startup
├── test.py                 Automated checks
└── EVIDENCE.md             Phase 2 evidence and test logs
```

[Detailed folder guide](docs/REFERENCE.md#project-folder-structure)

## Environment variables

Skip this section for `--demo`. For connected development, create `backend/.env` from [backend/.env.example](backend/.env.example) if it does not already exist. The template includes key generation commands. Use a dedicated development database, test accounts and sandbox credentials.

| Configuration | Variables |
|---|---|
| Required database and secrets | `DATABASE_URL`, `JWT_SECRET`, `BANK_ENCRYPTION_KEY` |
| Web and Socket.IO access | `ALLOWED_ORIGINS`, `SOCKET_CORS_ORIGINS`, `RATE_LIMITING` |
| Supabase authentication and uploads | `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_BUCKET_NAME` |
| Hosted AI providers | `SARVAM_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY` |
| Razorpay test mode | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` |

The launcher sets `EXPO_PUBLIC_API_URL`. The [frontend template](.env.example) also lists the optional `EXPO_PUBLIC_CARTO_API_KEY`. Keep secrets on the server and out of Git. For payment events, point the sandbox webhook at `/payments/webhook`.

Validate the configuration, then start the API and Expo from the project root.

```sh
python start.py --check-only
python start.py
```

## Testing & Verification

Run these commands from the project root. The [verification report](docs/EVIDENCE.md#reproducible-results) records the local environment, datasets and measurements.

| Command | What it verifies |
|---|---|
| `python start.py --smoke-test` | Starts the isolated demo, checks login, search and the web response, then stops. |
| `python test.py` | Runs the search benchmark, backend tests, 60% backend coverage gate, Jest and TypeScript. |
| `python backend/evaluation/evaluate_matching.py` | Runs the production ranker on the 30 labelled cases. |
| `python backend/evaluation/challenge.py` | Compares ranking strategies on 80 development and 40 held-out cases. |
| `python backend/evaluation/intent.py` | Checks offline trade recognition on 160 synthetic text inputs. |
| `python test.py --benchmark` | Measures 48 local API searches against 100 workers. |
| `python test.py --scale` | Runs the optional SQLite load experiment with up to 50,000 workers. |

**Recorded results**

- **Automated checks.** All 221 backend and 135 frontend tests passed. Backend coverage reached 70.57% against a 60% target. TypeScript passed.
- **Search speed.** All 48 local API searches against 100 workers finished within 28.15 ms. All 11 Chrome searches rendered within 433.6 ms, meeting the two-second target. [Benchmark setup and scale tests](docs/EVIDENCE.md#scale-experiment)
- **Language recognition.** The [offline text evaluation](docs/EVIDENCE.md#language-evidence) identified the correct trade or recognized ambiguity in 136/160 synthetic cases (85%), including 30/30 Telugu and 30/30 Hindi cases.

The [Phase 2 evidence](EVIDENCE.md) includes the latest test results, [browser setup](EVIDENCE.md#browser-integration) and links to the individual test cases.
