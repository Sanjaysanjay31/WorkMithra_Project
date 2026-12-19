# WorkMithra — Phase 2 Requirements & Progress

## Document Purpose

Tracks phase-by-phase implementation status, database migrations, API contracts, security guarantees, verified test outputs, and deployment notes for WorkMithra Phase 2 requirements (**R1–R5** and **NFR**). Consolidated from earlier progress and R1 implementation notes; only verified code, schemas, and test outputs are recorded here.

---

## Requirement Overview

| ID | Area | Status | Notes |
|---|---|---|---|
| **R1.1** | Voice/Text Service Search | Complete & verified in tests | Telugu & English voice/text search; UI-aware STT lang (`te-IN`, `hi-IN`, `ta-IN`, `kn-IN`, `en-IN`), Indic punctuation cleanup, deterministic Telugu trade synonyms in `smart-match`, and `POST /ai/stt` & `/ai/extract` |
| **R1.2** | Nearby Verified Workers | Complete & verified in tests | Homepage cards show rating (`No ratings` when zero), normal price (no `/hr` labels), and Haversine distance (`filter_by_radius=false` on default browse; `Distance N/A` when worker coords are unset, never fabricated) |
| **R1.3** | Two-Stage OTP Booking & Saved Payments | Complete & verified in tests | `pending → upcoming → in_progress (Start OTP) → work_completed → work_reported (mandatory proof + price check) → client_confirmed (two-party Completion OTP: customer gives, worker verifies) → completed (Razorpay verified & saved in `/worker_payments`)` |
| **R1.4** | Mutual Rating System | Complete & verified in tests | Bidirectional 1–5 ratings post-payment (or dispute closure), unique `(booking_id, reviewer_role)`, atomic worker rating recompute, live `COUNT`/`AVG` in search |
| **R2** | Pending Requirement 2 | Pending | To be documented and updated later |
| **R3** | Pending Requirement 3 | Pending | To be documented and updated later |
| **R4** | Pending Requirement 4 | Pending | To be documented and updated later |
| **R5** | Pending Requirement 5 | Pending | To be documented and updated later |
| **NFR** | Non-Functional Requirements | Pending | To be documented and updated later |

---

## R1 — Service Booking Flow

### R1.1 — Multilingual Voice & Text Service Search (Complete)

**Workflow (`app/homePage.tsx` → `lib/ai.ts` → `backend/routers/ai.py` → `backend/routers/workers.py`)**

1. **Text search:** User types a query (English or Telugu, e.g. `నాకు ఎలక్ట్రీషియన్ కావాలి`) into the Home Page search box. Requests are debounced (`350 ms`) and previous in-flight requests are aborted with `AbortController`. `cleanQuery()` trims text, strips English/Indic trailing punctuation (`।`, `॥`, etc.), and removes filler phrases.
2. **Voice search:** User taps the microphone button, which maps the selected UI language (`te → te-IN`, `hi → hi-IN`, `ta → ta-IN`, `kn → kn-IN`, `en → en-IN`) and calls `webSTTControlled(sttLang, { silenceMs: 4000 })`:
   - **Web:** Uses browser `SpeechRecognition` / `webkitSpeechRecognition` with `interimResults = true`, `continuous = true`, and a 4 s silence auto-stop.
   - **Native (Android/iOS):** Uses `nativeSTTControlled(lang)` to record audio (hard-capped at 15 s in `homePage.tsx`) and uploads it to `POST /ai/stt` on stop. `expo-av` is guarded via `try/catch require('expo-av')` so Expo Go stays resilient.
3. **Deterministic Telugu/English matching + AI domain extraction:** `backend/routers/workers.py` expands Telugu and English trade synonyms deterministically (`_SERVICE_SYNONYM_GROUPS`), while `scheduleAiRefine()` runs a debounced (`600 ms`, capped at `6` calls per session, skipping digits/punctuation-only text) call to `aiExtract()` (`POST /ai/extract`).

**Technologies & Backend Safeguards**
- **Frontend:** Expo Router / React Native (`app/homePage.tsx`), Web Speech API (`web`), `expo-av` guarded multipart upload (`native`).
- **Backend (`backend/routers/ai.py`, `backend/services/providers/orchestrator.py`):**
  - Authenticated (`get_current_user`) and rate-limited (`15/minute` on `/ai/stt`, `20/minute` on `/ai/extract`).
  - Input bounds: audio header check + `10 MB` cap on `/ai/stt`; `2000` char text cap and `500` char schema cap on `/ai/extract`.
  - Sequential provider fallback (never parallel):
    - **STT:** Sarvam → Groq Whisper → Gemini
    - **LLM:** Groq → Gemini

**Evaluation Checkpoints (R1.1)**
- [x] Text search input with debounce and in-flight request cancellation.
- [x] Voice capture entrypoint on web and native with graceful fallback when extraction fails.
- [x] Authenticated, rate-limited, bounded `/ai/stt` and `/ai/extract` endpoints.
- [ ] Physical-device / live-provider STT & LLM verification (not run in this session).

---

### R1.2 — Nearby Verified Workers (Implemented in Code; Live-Data Verification Partially Blocked)

**Requirement:** *"Nearby verified workers are shown with rating, price and distance when a user searches for a worker."*

#### Changes Implemented

1. **Default Home Page & Distance Display (`app/homePage.tsx`, `backend/routers/workers.py`)**
   - Always resolves device/profile location (`navigator.geolocation` / `expo-location` with saved profile fallback) and sends `lat`/`lng` to `GET /workers/smart-match`.
   - On default browse (`searchQuery.trim() === ''` and no max-distance filter), passes `filter_by_radius=false` so **all** active workers remain visible while workers with saved coordinates display real Haversine distance (`📍 32.2 km`) and workers without coordinates show muted **`Distance N/A`** (never fabricated).
   - When searching (`searchQuery.trim().length > 0`) or setting max distance, strict radius filtering (`filter_by_radius=true`), `verified_only=true` on search, and proximity sorting (`sort_by=location`) activate automatically.

2. **Service & worker matching (`backend/routers/workers.py`)**
   - Trims `q` and applies wildcard-escaped `ILIKE` filtering across active workers (`workers.is_active IS NOT FALSE`).
   - Matches any of: `workers.skill`, `workers.full_name`, `workers.city`, or linked `services.service_name` via an `EXISTS` subquery (`worker_services` → `services`, preventing duplicate rows and preserving pagination).
   - Added deterministic `_search_patterns()` synonym/stem pairing for common trade terms:
     - `plumber` ↔ `plumbing`, `electrician` ↔ `electrical`, `carpenter` ↔ `carpentry`, `painter` ↔ `painting`, `cleaner` ↔ `cleaning`, `gardener` ↔ `gardening`, `mechanic` ↔ `mechanical`, `tailor` ↔ `tailoring`, `cook` ↔ `cooking`.
     - Fixes the live-DB mismatch where searching `"Plumber"` previously missed `worker #1` (`skill = 'Plumbing'`).

3. **Verification filtering & UI claims**
   - `GET /workers/smart-match` filters `workers.aadhaar_verified == True` when `verified_only=true` (API parameter default remains `False` for backward compatibility; the app automatically passes `verified_only=true` during search).
   - `workers.aadhaar_verified` (Boolean, default `False`, excluded from `WorkerUpdate`) is currently the **only** worker verification column in the database. There is **no** live Aadhaar/KYC integration and **no** separate admin verification API/UI.
   - Removed all user-facing `"Aadhaar"` claims:
     - `app/worker_info.tsx`: removed the `Verified` / `✓ Aadhaar Verified` / `✓ Verified` row completely from Worker Details.
     - `app/worker_dashboard.tsx`: renamed `label="Aadhaar"` → `label="Status"` inside the `Verification` section.
     - `app/worker_profile.tsx`: renamed `'Aadhaar Verification'` → `'Verification Status'`.
   - Search result cards in `app/homePage.tsx` show a generic `Verified` badge (no Aadhaar claim) only when `isSearching && item.aadhaar_verified`.

4. **Rating accuracy & empty state (`backend/routers/workers.py`, `backend/routers/reviews.py`, `app/homePage.tsx`, `app/user_profile.tsx`)**
   - Added `_worker_rating_stats()` batch SQL query (`COUNT` and `AVG` on `ratings_reviews` grouped by `worker_id`, filtered to client-written reviews: `reviewer_role = 'user' OR reviewer_role IS NULL`).
   - Returns `review_count` on `WorkerResponse`; when `review_count > 0`, returns live `AVG(ratings_reviews.rating)` as `rating` (falling back to stored `workers.rating` when `review_count == 0` so existing tests that seed `workers.rating` directly continue to pass).
   - On search cards (`app/homePage.tsx`), when `item.review_count === 0`, displays `No ratings` instead of a stale seeded rating (e.g., `4.8`) or `0.0`.
   - Supporting two-way rating fixes:
     - Added `GET /reviews/user/{user_id}/summary` (`count`, `average`, `1–5` `distribution`) in `backend/routers/reviews.py` and wired it into `app/user_profile.tsx`.
     - Made written review text optional (matching `review_text: Optional[str] = None`) in `app/worker_info.tsx` and `app/user_profile.tsx`, added a `submittingReview` double-tap guard and `"No reviews yet"` empty state in `app/worker_info.tsx`, and refreshed `worker` (preserving `distance_km`) after submitting a review.

5. **Service price selection (`backend/routers/workers.py`, `app/homePage.tsx`)**
   - Single batch lookup on `worker_services` joined with `services` for the returned page when `q` is non-empty, ordered so explicit `worker_services.service_price IS NOT NULL` precedes `services.base_price`.
   - Priority order:
     1. `worker_services.service_price` (matched worker-specific service price)
     2. `services.base_price` (matched service catalog base price)
     3. `workers.hourly_rate` (fallback, displayed as a normal price `₹<rate>` with no `/hr` or `/hour` label; filter modal label is `Price range (₹)`; `hourly_rate` is never overwritten by `service_price`)

6. **Haversine distance formula & privacy (`backend/routers/workers.py`)**
   - Used in SQL inside `GET /workers/smart-match` (filtering + sorting + returned `distance_km`) and in Python (`_haversine_km`) inside `GET /workers/{worker_id}?lat=&lng=`.
   - Formula (Earth radius `R = 6371 km`, `acos` argument clamped to `[-1, 1]` to prevent floating-point domain errors in PostgreSQL):

     $$
     a = \operatorname{clamp}_{[-1,\,1]}\!\Big(\sin\phi_1 \sin\phi_2 + \cos\phi_1 \cos\phi_2 \cos(\lambda_2 - \lambda_1)\Big)
     $$

     $$
     d = 6371 \cdot \arccos(a)
     $$

     where $\phi_1, \lambda_1$ are the user's latitude/longitude in radians and $\phi_2, \lambda_2$ are the worker's latitude/longitude in radians.
   - `distance_km` is rounded with `round(max(0.0, float(dist)), 2)` and displayed as `📍 x.x km` on search cards (and `x.x km` on Worker Details).
   - Workers with `NULL` `latitude`/`longitude` are excluded when geo-filtering is active; when `lat`/`lng` are omitted, `distance_km` is `None`.
   - **Privacy:** `latitude` and `longitude` remain `None` on search results and on `GET /workers/{worker_id}` for callers who are neither the worker nor a client sharing an active/completed booking with that worker.

7. **Location handling & coordinate saving (`app/homePage.tsx`, `app/worker_info.tsx`, `app/worker_profile.tsx`, `app/profile.tsx`, `backend/schemas.py`)**
   - Customer resolution order during search (`homePage.tsx`) and on Worker Details (`worker_info.tsx`):
     1. In-memory positive cache (`5 min` TTL on `homePage.tsx`; `30 s` failure cooldown so typing doesn't stall on denied/hanging geolocation).
     2. Device GPS (`navigator.geolocation` on web; `expo-location` `requestForegroundPermissionsAsync` + `getCurrentPositionAsync` on native).
     3. Saved `users.latitude`/`users.longitude` via `GET /profiles/user/{id}` (only when `role === 'user'`).
     4. Saved `user_profiles.latitude`/`user_profiles.longitude` via `GET /profiles/me`.
   - Added `"Use current location"` GPS capture buttons in `app/worker_profile.tsx` (`PUT /workers/{id}`) and `app/profile.tsx` (`PUT /profiles/user/{id}`). Raw coordinates are kept out of local storage cache and omitted from `PUT` when unset so existing saved coords are never overwritten with `null`.
   - Added `ge=-90, le=90` / `ge=-180, le=180` validation to `UserBase` and `WorkerUpdate` latitude/longitude in `backend/schemas.py`.
   - **Unavailable location:** Search still returns verified workers without `lat`/`lng`, displays `"Location unavailable — distance hidden"` with a `Retry` link on `homePage.tsx`, and leaves `Distance` **blank (`''`)** on `app/worker_info.tsx` (`profile` and `Map` tabs) with no fake `0 km` or placeholder text.

8. **Worker sorting & ranking (`backend/routers/workers.py`)**
   - **No composite/weighted recommendation score or ML ranker exists.** Ranking uses deterministic SQL `ORDER BY` via `_smart_sort_criteria(sort_by, haversine)` with `workers.id ASC` as the final tiebreaker.
   - Supported `sort_by` keys (single key or comma-separated priority list): `location` (distance ASC), `rating` (`DESC NULLS LAST`), `wage_asc` (`ASC NULLS LAST`), `wage_desc` (`DESC NULLS LAST`), `experience` (`DESC NULLS LAST`), `jobs` (`completed_jobs DESC NULLS LAST`).
   - Default when searching from the app with location available and no sort chip selected: `sort_by=location` (nearest first).

**API Endpoints Involved**
- `GET /workers/smart-match`
- `GET /workers/{worker_id}?lat=&lng=`
- `PUT /workers/{worker_id}`
- `GET /profiles/user/{user_id}`, `PUT /profiles/user/{user_id}`, `GET /profiles/me`
- `GET /reviews/user/{user_id}/summary`, `GET /reviews/worker/{worker_id}/summary`, `POST /reviews/`

**Database Schema Changes:** None (no new tables, columns, or migrations).

**Evaluation Checkpoints (R1.2)**
- [x] Service & trade-synonym matching (`Plumber` ↔ `Plumbing`, linked `services.service_name`).
- [x] Verification filtering (`verified_only=true` during search) and Aadhaar claim removal from UI.
- [x] Live review count/average rating handling and `No ratings` empty state.
- [x] Price priority (`worker_services.service_price` → `services.base_price` → `workers.hourly_rate`).
- [x] Haversine distance calculation with coordinate clamping, privacy masking, and blank fallback.
- [x] GPS capture & save flows in both Worker Profile and User Profile with coordinate bounds validation.
- [x] Deterministic proximity-first sorting (`sort_by=location`) and multi-key user sort support.
- [x] Automated backend, frontend, and TypeScript verification passed.
- [ ] Live DB verification blocked by missing coordinates on 10/11 workers, unverified electricians, empty `services`/`worker_services`, and no live KYC/admin verification flow (see below).

---

### R1.3 — Complete Booking, Two-Stage OTP & Saved Payment Ledger (Complete)

**Canonical lifecycle (`shared/booking-status.json`):**
`pending → upcoming → in_progress → work_completed → work_reported → client_confirmed → completed`
*(Legacy `job_started` maps to `in_progress`; `in_progress` is no longer mapped back to `upcoming`.)*

- **Stage 1 — Request, Price Negotiation & Accept:** Existing `POST /bookings/`, `/propose-price`, `/accept-price` (records `original_agreed_price`), and worker `PUT /bookings/{id}` (`pending → upcoming`).
- **Stage 2 — Reached Customer (Start OTP):** Worker presses **Reached Customer** (`POST /bookings/{id}/otp/request { phase: "start" }`). FastAPI generates a 6-digit OTP via `secrets.randbelow`, stores salted HMAC-SHA256 `otp_hash` and Fernet `otp_ciphertext` (never plaintext in DB, notifications, Socket.IO, or logs), notifies the customer, and only the owning customer can view it (`GET /bookings/{id}/otp`, `Cache-Control: no-store`). Worker enters the OTP (`Submit` → `POST /bookings/{id}/otp/verify { phase: "start", otp }`) to transition `upcoming → in_progress` (`started_at`).
- **Stage 3 — Work In Progress:** Worker screen shows a small **Work in Progress** indicator underneath the Submit button only when `status === 'in_progress'`. Customer screen displays **Work in Progress**.
- **Stage 4 — Mark as Complete & Proof Photos:** Worker uploads 1–5 proof photos via `POST /bookings/{id}/upload-proof` (5 MB streaming cap, magic-byte validation, SVG rejected, stored under `work_proof/{booking_id}/...` in Supabase Storage bucket `all_images`) and submits via `POST /bookings/{id}/complete` (or `/work-report`), transitioning `in_progress → work_completed → work_reported`. Missing proof photos (`400`) and cross-booking `/work_proof/` URLs (`403`) are rejected. If submitted `final_price` differs from the agreed price, `original_agreed_price` and `final_price` are preserved, `proposed_final_price` and `price_approval_required=true` are set, and customer approval (`POST /bookings/{id}/approve-final-price`) is required before OTP generation, confirmation, or payment.
- **Stage 5 — Completion OTP (Two-Party Handover):** Completion OTP is **not** auto-generated when proof is submitted. Customer inspects the proof photos on `app/bookings.tsx`, resolves any price change, and taps **`Work Done · Give OTP`** (`POST /bookings/{id}/otp/request { phase: "completion" }`). Only the customer sees the 6-digit Completion OTP (no OTP input box on the customer screen!) and shares it with the worker. The assigned worker enters/pastes it into the **`6-digit Completion OTP`** field on `app/worker_bookings.tsx` and taps **`Verify`** (`POST /bookings/{id}/otp/verify { phase: "completion", otp }` or `/confirm-work`) to transition `work_reported → client_confirmed` (`ended_at`). Customers receive `403` on self-verifying completion; workers receive `403` on viewing/requesting it; Start OTP cannot verify completion and Completion OTP cannot verify start. Booking cards use `<View>` containers (profile links scoped to avatar/name) so clicking OTP inputs never navigates away.
- **Stage 6 — Razorpay Payment & Saved Payment Ledger (`/worker_payments`):**
  - `POST /payments/order`, `/verify`, and `/webhook` validate `price_approval_required=false` and `payment.amount == booking.final_price`, HMAC-SHA256 signatures, `webhook_events` deduplication, and atomic `complete_booking()`.
  - `payments` persists **every** order/payment record (`created`, `paid`, `failed`, legacy `pending`, unique `razorpay_order_id`, unique `razorpay_payment_id`, `razorpay_signature`, `payment_proof_image`, `paid_at`, `created_at`).
  - `withdrawal_requests` persists payout records with **`pending`**, **`success`**, and **`failed`** statuses plus `admin_note`.
  - `app/worker_payments.tsx` (`/worker_payments`) provides summary KPIs (`Total Received`, `Completed`, `Withdrawn`, `Pending Payout`, `Available Balance`), Fernet-encrypted `Bank / UPI Details`, and a two-tab **`History`** view (**`Received`** for verified `Paid` booking payments with optional receipt viewer; **`Withdraw`** for `Pending`, `Success`, and `Failed` payout records).

- **OTP Security (`backend/services/otp.py`, `backend/models.py` `BookingOTP`):**
  - `secrets.randbelow(1_000_000)` 6-digit codes, per-OTP 16-byte random salt, domain-separated HMAC-SHA256 constant-time verification (`hmac.compare_digest`), Fernet ciphertext (`enc:v1:...`) wiped immediately on consume/supersede/expire/lockout/cancel/dispute.
  - Partial unique index `uq_booking_otps_active_phase` enforces one active OTP per `(booking_id, phase)`.
  - Configurable `BOOKING_OTP_EXPIRY_MINUTES` (default `15`), `BOOKING_OTP_MAX_ATTEMPTS` (default `5`), `BOOKING_OTP_RESEND_COOLDOWN_SECONDS` (default `30`), plus `slowapi` rate limits (`5/min` request, `10/min` verify, `20/min` customer read) and row-level locking (`with_for_update()`).
  - `Cache-Control: no-store, no-cache, must-revalidate, private` on customer OTP retrieval; zero plaintext OTPs in DB, notifications, Socket.IO events, logs, or client storage cache.
  - Strict role + ownership checks across overlapping `users`/`workers` ID spaces; `PUT /bookings/{id}` blocks skipping lifecycle stages or modifying terminal bookings; cancellation (`rejected`) is blocked once `in_progress`; `mark-incomplete` invalidates active OTPs; `report-nonpayment` applies only post-completion.
  - Supabase Auth OTP (`/send-otp`, `/verify-otp`) for registration and password reset remains unchanged.

**Database Migrations Added (Non-Destructive Startup DDL in `backend/main.py`)**
- **`bookings` columns added:** `original_agreed_price NUMERIC(10, 2)`, `proposed_final_price NUMERIC(10, 2)`, `price_approval_required BOOLEAN NOT NULL DEFAULT 0 / FALSE`, `started_at DATETIME / TIMESTAMP`, `ended_at DATETIME / TIMESTAMP`.
- **New table `booking_otps`:** `id`, `booking_id` (FK `bookings.id`), `phase` (`VARCHAR(16)`: `'start'` | `'completion'`), `otp_hash` (`VARCHAR(64)`), `otp_salt` (`VARCHAR(32)`), `otp_ciphertext` (`VARCHAR(255)` nullable), `expires_at`, `attempts`, `max_attempts`, `is_active`, `verified_at`, `consumed_at`, `invalidated_at`, `requested_by_worker_id` (FK `workers.id`), `created_at`.
- **Indexes & Postgres DDL:** `ix_booking_otps_booking_phase (booking_id, phase)`, partial unique index `uq_booking_otps_active_phase (booking_id, phase)` (`WHERE is_active = 1` SQLite / `WHERE is_active = TRUE` PostgreSQL), and non-destructive Postgres widen DDL for `booking_otps.phase` to `VARCHAR(16)`.

**R1.3 APIs Added or Updated**

| Endpoint | Role / Auth | Purpose |
|---|---|---|
| `POST /bookings/{booking_id}/otp/request` | Worker (`start`, `upcoming`) / Customer (`completion`, `work_reported`) | Generates 6-digit OTP, enforces cooldown & `5/min` limit, invalidates prior active OTP, emits secret-free notification + `booking_otp_requested`. Requires existing `WorkReport` and no pending price decision for `completion`. |
| `GET /bookings/{booking_id}/otp` | Associated customer only (`403` to workers/strangers) | Returns active OTP or `null` with `Cache-Control: no-store`. Clears expired/invalidated rows. |
| `POST /bookings/{booking_id}/otp/verify` | Assigned worker (`start` and `completion`) | Row-locked constant-time verify, 5-attempt lockout (`429`), expiry & replay protection, strict role & phase separation. Blocks completion while `price_approval_required=true`. |
| `POST /bookings/{booking_id}/upload-proof` | Assigned worker only (`in_progress` / `work_completed`) | Streams up to 5 MB image, validates magic bytes, rejects SVG, stores in `all_images` under `work_proof/{booking_id}/worker_{uid}/...`. |
| `POST /bookings/{booking_id}/complete` & `/work-report` | Assigned worker only | Requires 1–5 proof photo URLs (rejects cross-booking `/work_proof/` paths), preserves agreed price (flags mismatch), transitions `in_progress → work_completed → work_reported` atomically. Does not auto-generate Completion OTP. |
| `POST /bookings/{booking_id}/mark-work-complete` | Assigned worker only | Strictly requires `status == 'in_progress'` (Start OTP verified). |
| `POST /bookings/{booking_id}/approve-final-price` | Associated customer only | Approves (`final_price = proposed_final_price`) or declines (`final_price = original_agreed_price`) a differing completion price. |
| `POST /bookings/{booking_id}/confirm-work` | Assigned worker only | Delegates to `_verify_booking_otp_in_tx(..., phase="completion")`; customers/strangers get `403`. |
| `POST /payments/order`, `/verify`, `/webhook` | Customer / Razorpay HMAC | Blocks `price_approval_required=true`, validates `payment.amount == booking.final_price`, persists `payments` (`created`, `paid`, `failed`) & `webhook_events`. |
| `GET /payments/worker/summary`, `/withdraw/history`, `/bank-account` | Assigned worker only | Backs `/worker_payments`: SQL-aggregated balances, `Paid` payment history with receipt viewer, `Pending`/`Success`/`Failed` withdrawal history, and Fernet-encrypted bank/UPI management. |

**R1.1–R1.4 Acceptance Checklist**
- [x] R1.1 — Telugu and English voice/text service search (UI-aware STT language + deterministic Telugu SQL synonyms + AI intent extraction).
- [x] R1.2 — Homepage worker cards with rating, normal price (no `/hr` labels), and distance (`filter_by_radius=false` on default browse; `Distance N/A` when coords unset; strict radius filter on search).
- [x] R1.3 — Worker arrival OTP (`Reached Customer` → Start OTP → `in_progress`).
- [x] R1.3 — Work-in-progress status (small `Work in Progress` indicator under Submit on worker side + customer side banner).
- [x] R1.3 — Worker completion and proof photos (`Mark as Complete`, mandatory 1–5 proof photos, booking-scoped upload, agreed-price mismatch approval guard).
- [x] R1.3 — Two-party Completion OTP handover (customer reviews proof → taps `Work Done · Give OTP` → OTP shown only to customer → worker pastes & verifies OTP in `/worker_bookings` → `client_confirmed`; zero click-through bug).
- [x] R1.3 — Verified Razorpay payment and saved payment/withdrawal records (`payments` + `webhook_events` + `withdrawal_requests`, surfaced in `/worker_payments` with `Paid` / `Pending` / `Success` / `Failed` tracking and encrypted bank/UPI management).
- [x] R1.4 — Customer rates worker & worker rates customer (post-payment or dispute closure, unique per participant, atomic rating recompute).
- [x] Existing booking, dispute, and non-payment functionality preserved.
- [x] Backend authorization, security, and regression checks verified (**56/56** latest targeted `pytest`, **28/28** latest targeted `jest`, `tsc --noEmit` **0 errors**, ESLint **0 errors**).

### R1.4 — Mutual Rating System (Implemented & Verified in Tests)

- Existing bidirectional review flow (`backend/routers/reviews.py`) audited and verified:
  - Participants only (`users`/`workers` role + ID checks).
  - Enabled only after verified payment completion (`completed` or legacy paid row) or on `not_completed` dispute resolution.
  - One review per participant per booking (`uq_ratings_reviews_booking_role`), returning `400`/`409` on duplicates.
  - Rating validated `1..5`; no review edit endpoint exists (immutability); delete checks both role and owner ID.
  - Atomic worker average rating recomputation on insert/delete; live `COUNT`/`AVG` returned by `GET /workers/smart-match`.

---

## R2 — Pending

*To be documented and updated later.*

## R3 — Pending

*To be documented and updated later.*

## R4 — Pending

*To be documented and updated later.*

## R5 — Pending

*To be documented and updated later.*

## NFR — Non-Functional Requirements (Pending)

*To be documented and updated later.*

---

## Modified & Added Files (Phase 2 — R1)

**Added**
- `backend/services/otp.py` — booking-scoped OTP generation (`secrets`), salted HMAC-SHA256 hashing/verification, Fernet active-copy encryption/decryption, configurable expiry/attempts/cooldown.
- `backend/tests/test_booking_otp.py` — comprehensive R1.3 end-to-end & security test suite.
- `Workmithra_phase_2_requirements.md` — consolidated Phase 2 requirements & progress tracker (renamed from `WORKMITHRA_PROGRESS.md`; merged `R1_IMPLEMENTATION_REPORT.md` removed).

**Backend Modified**
- `shared/booking-status.json`, `backend/booking_status.py` — canonical `in_progress` status (legacy `job_started` mapped cleanly).
- `backend/models.py` — added `Booking` price/timestamp columns and `BookingOTP` model.
- `backend/schemas.py` — added `distance_km`, `service_price`, `review_count` to `WorkerResponse`; coordinate bounds validation; R1.3 OTP, price-approval, and `ConfirmWorkRequest` schemas.
- `backend/main.py` — non-destructive startup migrations for `bookings` & `booking_otps`; added `POST /bookings/{booking_id}/upload-proof`.
- `backend/routers/bookings.py` — OTP request/get/verify endpoints, `/complete`, `/approve-final-price`, shared `_submit_completion_report()`, two-party Completion OTP handover, and `in_progress` guards.
- `backend/routers/payments.py` — `price_approval_required` and `amount == final_price` checks across `create_order`, `verify_payment`, and `razorpay_webhook`.
- `backend/routers/workers.py` — Telugu/English trade synonyms, `EXISTS` linked-service matching, batch `service_price` and live review stats, NULL-safe clamped Haversine `distance_km` with optional `filter_by_radius`.
- `backend/routers/reviews.py` — added `GET /reviews/user/{user_id}/summary`.

**Frontend & Types Modified**
- `lib/booking-status.ts`, `lib/types.ts`, `lib/socket.ts` — `in_progress`, OTP & price-approval types, `booking_otp_requested` event helper, `distance_km`/`service_price`/`review_count`.
- `app/homePage.tsx` — UI-aware Telugu/English voice STT, Indic punctuation cleanup, normal price display (no `/hr`), default-browse distance (`filter_by_radius=false`, `Distance N/A` fallback), and `Verified` badge on search.
- `app/bookings.tsx` — Start OTP display, `Work in Progress` banner, proof-photo review, price-change approval, **`Work Done · Give OTP`** button (no customer OTP input), and `<View>` card wrapper fixing click-through.
- `app/worker_bookings.tsx` — `Reached Customer` + Start OTP entry, `Work in Progress` chip under Submit, `Mark as Complete` proof upload modal, Completion OTP entry/verify (`work_reported`), live `booking_otp_requested` listener, and `<View>` card wrapper fixing click-through.
- `app/worker_info.tsx`, `app/user_profile.tsx`, `app/worker_profile.tsx`, `app/profile.tsx`, `app/worker_dashboard.tsx` — distance display, optional review text, two-way rating summary, GPS capture/save buttons, and generic verification labels.

**Tests & Setup Modified**
- `jest.setup.js`, `backend/tests/conftest.py`, `backend/tests/test_audit_fixes.py`, `backend/tests/test_bookings.py`, `backend/tests/test_client_reviews.py`, `backend/tests/test_payments.py`, `backend/tests/test_security.py`, `backend/tests/test_work_report_flow.py`, `backend/tests/test_workers.py`.
- `__tests__/homePage.test.tsx`, `__tests__/bookings.test.tsx`, `__tests__/worker_bookings.test.tsx`, `__tests__/worker_info.test.tsx`, `__tests__/user_profile.test.tsx`, `__tests__/worker_profile.test.tsx`, `__tests__/profile.test.tsx`.

*(Pre-existing unrelated changes in `package-lock.json` and untracked `backend/workmithra/` were left untouched; `.env` and `.env.example` were not modified.)*

---

## Actual Test & Verification Results

### Automated Checks (latest completed runs)
| Check | Command | Result |
|---|---|---|
| Backend pytest (latest targeted suite, isolated temp SQLite DB) | `pytest tests/test_workers.py tests/test_booking_otp.py tests/test_bookings.py tests/test_payments.py tests/test_work_report_flow.py tests/test_audit_fixes.py -q` | **56 passed, 1 warning** (pre-existing Starlette deprecation warning) |
| Backend pytest (broader R1 suite prior to Completion OTP role swap, isolated SQLite DB) | `pytest tests/test_booking_otp.py tests/test_bookings.py tests/test_work_report_flow.py tests/test_payments.py tests/test_workers.py tests/test_audit_fixes.py tests/test_security.py tests/test_client_reviews.py tests/test_job_history.py tests/test_models.py tests/test_schemas.py tests/test_price_negotiation.py -v` | Initial run: **114 passed, 1 failed** (stale empty-images assertion updated to `[TEST_PROOF_URL]`, re-ran: **1 passed**) |
| Frontend Jest (latest targeted pass) | `npx.cmd jest __tests__/homePage.test.tsx __tests__/bookings.test.tsx __tests__/worker_bookings.test.tsx` | **28 passed** across **3 suites** |
| Frontend Jest (earlier broader R1 pass) | `npx.cmd jest __tests__/homePage.test.tsx __tests__/bookings.test.tsx __tests__/worker_bookings.test.tsx __tests__/worker_info.test.tsx __tests__/user_profile.test.tsx __tests__/worker_dashboard.test.tsx __tests__/worker_profile.test.tsx __tests__/profile.test.tsx` | **40 passed** across **8 suites** |
| ESLint (latest modified screens) | `npx.cmd eslint app/homePage.tsx app/bookings.tsx app/worker_bookings.tsx` | **0 errors**, 4 pre-existing unused-import warnings |
| TypeScript | `npx.cmd tsc --noEmit` | **0 errors** |
| Running backend OpenAPI check | `http://127.0.0.1:8000/openapi.json` | Confirmed `/workers/{worker_id}` (`lat`, `lng`), `WorkerResponse` (`distance_km`, `service_price`), and `/reviews/user/{user_id}/summary` exposed |

### Live Database Read-Only Audit Results
No live database rows were modified. Observed state:
- **Workers (`11` total):** Only **1** (`worker #7`) has `latitude`/`longitude` populated; **10** (including `worker #1`, `skill = 'Plumbing'`, `₹250/hr`) have `NULL` coordinates.
- **Users (`9` total):** Only **1** (`user #6`) has `latitude`/`longitude` populated; `user_profiles` has **0** rows with coordinates.
- **Verification:** Only `worker #1` has `aadhaar_verified = True`; both electricians (`#2`, `#6`) have `aadhaar_verified = False`.
- **Ratings:** `ratings_reviews` has **11** rows (9 customer→worker, 2 worker→customer). `worker #7` matches its 7 reviews (`4.14285714285714`); `user #6` matches its 2 reviews (`5.0`). Workers `#1–#6` have demo `workers.rating` values (`4.5–4.9`) with `0` backing rows in `ratings_reviews`; workers `#8–#11` have `0.0` and `0` reviews.
- **Services & pricing:** `services` and `worker_services` both have **0 rows**; no frontend screen or seed script calls `POST /services/` or `POST /worker-services/`.
- **Read-only query checks:**
  - `smart_match_workers(q='Plumber', verified_only=True, lat=None, lng=None)` → returned `[(id=1, skill='Plumbing', rating=4.8, review_count=0, hourly_rate=250.0, service_price=None, distance_km=None)]`.
  - `smart_match_workers(q='Plumber', verified_only=True, lat=u6.lat, lng=u6.lng, radius=100)` → `0` results (`worker #1` has `NULL` coords).
  - `smart_match_workers(q='Electrician', verified_only=True)` → `0` results (both electricians unverified).
  - `get_worker(7, lat=u6.lat, lng=u6.lng)` as stranger → `distance_km: 32.24`, `coords_hidden: True`.
  - `get_worker(7, lat=u6.lat, lng=u6.lng)` as `user #6` (shares completed booking) → `distance_km: 32.24`, `coords_hidden: False`.

---

## Implemented vs. Pending Live-Data Verification

| Area | Implemented in Code & Automated Tests | Pending Live-Data / Device Verification |
|---|---|---|
| R1.1 Voice/text search & AI extraction | Yes (`homePage.tsx`, `lib/ai.ts`, `backend/routers/ai.py`) | Live STT/LLM provider calls on physical Android/iOS devices and browsers |
| R1.2 Service & synonym matching | Yes (`Plumber` ↔ `Plumbing` verified on live DB read-only) | Live matches for linked `services` / `worker_services` (tables currently empty) |
| R1.2 Verification filtering | Yes (filters on `aadhaar_verified`, Aadhaar UI claims removed) | Real platform/KYC verification workflow does not exist; electricians `#2`, `#6` are unverified |
| R1.2 Distance & GPS saving | Yes (Haversine, privacy masking, blank fallback, GPS save buttons) | Workers must save real coordinates (10/11 workers currently `NULL`); physical-device GPS write test not yet run |
| R1.2 Ratings & empty state | Yes (batch live `COUNT`/`AVG`, `No ratings` for `review_count === 0`, `/reviews/user/{id}/summary`) | Workers `#1–#6` retain legacy seeded `workers.rating` with 0 review rows in live DB |
| R1.2 Fixed service pricing | Yes (`service_price` → `base_price` → `hourly_rate` verified in SQLite tests) | `services` / `worker_services` have 0 live rows and no catalog management UI |

---

## Deployment & Environment Notes

1. **Startup migrations:** Restart the FastAPI backend against Supabase PostgreSQL (keep a single instance running for Supabase's session-mode pooler 15-client cap) so `Base.metadata.create_all()` and startup DDL safely create `booking_otps`, `uq_booking_otps_active_phase`, and the new `bookings` columns.
2. **Optional OTP environment variables (`backend/.env`, safe defaults built in):**
   - `OTP_ENCRYPTION_KEY` (dedicated Fernet key; falls back to domain-separated derivation from `BANK_ENCRYPTION_KEY`)
   - `OTP_HASH_KEY` (dedicated HMAC key; falls back to domain-separated derivation from `BANK_ENCRYPTION_KEY`)
   - `BOOKING_OTP_EXPIRY_MINUTES` (`15`), `BOOKING_OTP_MAX_ATTEMPTS` (`5`), `BOOKING_OTP_RESEND_COOLDOWN_SECONDS` (`30`)
3. **Optional production enhancements:** External SMS/SMTP provider for off-app booking OTP delivery (in-app secret-free notification + Socket.IO + customer-only `GET /bookings/{id}/otp` works out of the box), signed URLs for Supabase Storage bucket `all_images`, and populating worker GPS coordinates (`10/11` workers currently `NULL`, displayed honestly as `Distance N/A`), `services`/`worker_services`, and test electrician verification flags.
4. **End-to-end smoke check:** search → book → negotiate/accept → **Reached Customer** (Start OTP) → **Work in Progress** → **Mark as Complete** (proof photo + price check) → customer **Work Done · Give OTP** → worker enters/verifies **Completion OTP** → Razorpay test payment (saved in `/worker_payments`) → mutual 1–5 star ratings.
