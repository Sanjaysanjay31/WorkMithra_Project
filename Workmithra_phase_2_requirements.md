# WorkMithra — Phase 2 Requirements

Implemented Phase 2 work (**R1–R5 & NFR**), formulas, technologies used, and direct code links.

## Overview

| ID | Area | Status |
|---|---|---|
| **R1.1** | Multilingual Voice & Text Search | Implemented |
| **R1.2** | Nearby Workers (Rating, Price, Distance) | Implemented |
| **R1.3** | Two-Stage OTP Booking, Proof & Payments | Implemented |
| **R1.4** | Mutual Rating System | Implemented |
| **R2.1** | Composite Worker Matching & Ranking | Implemented |
| **R2.2** | Evaluation (30 Labelled Cases, Top-3 ≥ 80%) | Implemented (**29/30 = 96.67%**) |
| **R2.3** | New-Worker Fair Exploration Slot | Implemented |
| **R2.4** | Price Fairness vs Area Average | Implemented |
| **R3.1** | Skill-Gap Suggestions from Local Job Demand | Implemented |
| **R3.2** | Short Telugu Video Lessons & Five-Question Quizzes | Implemented |
| **R3.3** | Course Certificates (Pass ≥ 60%) | Implemented |
| **R3.4** | Demand Heatmap by Skill & Location | Implemented |
| **R4.1** | Role-Based Login & Access Control | Implemented |
| **R4.2** | Input Validation, Rate Limits & Error Handling | Implemented |
| **R4.3** | Worker Identity & Data Protection | Implemented |
| **R4.4** | Audit Trail & Admin Review | Implemented |
| **R5.1** | English, Telugu & Hindi Language Switch | Implemented with some English fallback text |
| **R5.2** | Read Aloud in the Selected Language | Implemented |
| **R5.3** | Small-Screen Layout & Web Accessibility | Implemented (**360 px, Lighthouse Accessibility 100/100 on landing page**) |
| **R5.4** | First-Run Onboarding & Replay | Implemented (**4 steps per role**) |
| **NFR.1** | Search Under 2 Seconds | Implemented (**433.6 ms maximum in local Chrome**) |
| **NFR.2** | Automated Tests & Backend Coverage | Implemented (**70.57%**, target ≥ 60%) |
| **NFR.3** | Main User Flow Integration | Implemented |
| **NFR.4** | One-Command Setup & README | Implemented |

---

## R1 — Service Booking Flow

### R1.1 — Multilingual Voice & Text Search
- **Implemented:** English & Telugu text search (350 ms debounce, `AbortController`), browser/native voice capture (`te → te-IN`, `en → en-IN`, `hi`, `ta`, `kn`), Indic punctuation cleanup, deterministic English/Telugu/Hindi synonym matching, and AI intent extraction (`POST /ai/extract`, debounced 600 ms, up to 6 uncached calls per rolling minute on the current screen). Late results are ignored. [Search hints](lib/search-intent.ts) offer explicit price, distance, date and time constraints for confirmation. A local cache stores up to 30 successful intent mappings.
- **Used:** Expo Router / React Native, Web Speech API (web), `expo-av` guarded multipart upload (native), sequential fallback (**STT:** Sarvam → Groq Whisper → Gemini; **LLM:** Groq → Gemini), rate limits (`15/min` `/ai/stt`, `20/min` `/ai/extract`).
- **Code:**
  - Frontend search & voice: [app/homePage.tsx](./app/homePage.tsx#L270), [startVoiceSearch](./app/homePage.tsx#L327)
  - STT / LLM client helpers: [lib/ai.ts](./lib/ai.ts#L528)
  - AI endpoints: [backend/routers/ai.py](./backend/routers/ai.py#L53)
  - Synonym groups: [backend/services/matching.py](./backend/services/matching.py#L59)

### R1.2 — Worker Cards (Rating, Normal Price, Distance)
- **Implemented:** Cards show live rating (`No ratings` when `review_count === 0`), normal price (no `/hr` label; priority `worker_services.service_price` → `services.base_price` → `workers.hourly_rate`), and real Haversine distance (`Distance N/A` when worker coords are unset, never fabricated). Exact worker coordinates remain masked (`None`) for non-participants. Explicit `Verified only` and `Distance (km)` filters are respected only when selected by the user (so English/Telugu text & voice searches don't hide unverified or coord-less workers).
- **Formula (Haversine, $R = 6371\text{ km}$):**

  $$
  a = \operatorname{clamp}_{[-1,\,1]}\!\Big(\sin\phi_1\sin\phi_2 + \cos\phi_1\cos\phi_2\cos(\lambda_2-\lambda_1)\Big), \qquad d = 6371\cdot\arccos(a)
  $$

- **Used:** FastAPI, SQLAlchemy (`EXISTS` subquery + batch `COUNT`/`AVG` rating query + batch price query), `expo-location` / `navigator.geolocation`, `GET /workers/smart-match`, `GET /workers/{worker_id}?lat=&lng=`.
- **Code:**
  - Search endpoint & privacy masking: [backend/routers/workers.py](./backend/routers/workers.py#L455), [get_worker](./backend/routers/workers.py#L709), [rating stats](./backend/routers/workers.py#L325)
  - Search UI & worker card: [app/homePage.tsx](./app/homePage.tsx#L200)
  - Worker details & distance: [app/worker_info.tsx](./app/worker_info.tsx#L506)

### R1.3 — Two-Stage OTP Booking, Proof Photos & Saved Payments
- **Lifecycle:** `pending → upcoming → in_progress (Start OTP) → work_completed → work_reported (1–5 proof photos + price check) → client_confirmed (two-party Completion OTP) → completed (Razorpay verified)`.
- **Implemented:**
  - **Start OTP:** Worker requests (`POST /bookings/{id}/otp/request {phase:"start"}`), customer views (`GET /bookings/{id}/otp`, `Cache-Control: no-store`), worker verifies (`upcoming → in_progress`).
  - **Proof & price check:** Mandatory 1–5 proof photos (`POST /bookings/{id}/upload-proof`, 5 MB cap, magic-byte check, SVG rejected, cross-booking URLs rejected with `403`). Price mismatch preserves `original_agreed_price`, sets `price_approval_required=true`, and blocks Completion OTP/payment until customer calls `POST /bookings/{id}/approve-final-price`.
  - **Completion OTP:** Customer generates after proof review (`phase:"completion"`), assigned worker verifies (`work_reported → client_confirmed`).
  - **Saved payments & payouts:** `POST /payments/order`, `/verify`, `/webhook` validate HMAC-SHA256 signature, `price_approval_required=false`, `amount == final_price`, and deduplicate via `webhook_events`. Records persist in `payments` and `withdrawal_requests` (`pending`, `success`, `failed`) with Fernet-encrypted bank/UPI details shown in `/worker_payments`.
- **Security used:** `secrets.randbelow`, per-OTP 16-byte random salt, HMAC-SHA256 constant-time compare, Fernet active copy (wiped on consume/expire/lockout), partial unique index `uq_booking_otps_active_phase`, `with_for_update()` row locking, `slowapi` rate limits.
- **Code:**
  - OTP crypto service: [backend/services/otp.py](./backend/services/otp.py)
  - Models (`Booking`, `BookingOTP`, `WorkReport`, `Payment`): [backend/models.py](./backend/models.py#L166), [BookingOTP](./backend/models.py#L397), [WorkReport](./backend/models.py#L269), [Payment](./backend/models.py#L214)
  - Proof upload endpoint: [backend/main.py](./backend/main.py#L612)
  - OTP, proof & price-approval routes: [request_otp](./backend/routers/bookings.py#L1113), [get_otp](./backend/routers/bookings.py#L1213), [verify_otp](./backend/routers/bookings.py#L1301), [completion_report](./backend/routers/bookings.py#L1368), [approve_final_price](./backend/routers/bookings.py#L1577)
  - Razorpay & ledger routes: [create_order](./backend/routers/payments.py#L194), [verify_payment](./backend/routers/payments.py#L273), [webhook](./backend/routers/payments.py#L376), [worker_summary](./backend/routers/payments.py#L673)
  - Frontend screens: [app/bookings.tsx](./app/bookings.tsx), [app/worker_bookings.tsx](./app/worker_bookings.tsx), [app/worker_payments.tsx](./app/worker_payments.tsx)
  - Canonical status map: [shared/booking-status.json](./shared/booking-status.json)

### R1.4 — Mutual Rating System
- **Implemented:** Bidirectional 1–5 star ratings post-payment (or `not_completed` dispute), unique per `(booking_id, reviewer_role)`, optional review text, atomic worker average recompute inside the same transaction, live `COUNT`/`AVG` summaries for both workers and customers.
- **Code:**
  - Review create/recompute/summaries: [create_review](./backend/routers/reviews.py#L161), [recompute](./backend/routers/reviews.py#L135), [worker_summary](./backend/routers/reviews.py#L505), [user_summary](./backend/routers/reviews.py#L540)
  - Model (`RatingReview`): [backend/models.py](./backend/models.py#L289)
  - Review UI: [app/worker_info.tsx](./app/worker_info.tsx#L759), [app/user_profile.tsx](./app/user_profile.tsx)

---

## R2 — Intelligent Matching, Evaluation, Fairness & Pricing

### R2.1 — Composite Worker Matching & Ranking
- **Implemented:** Default ranking in `GET /workers/smart-match` (when `sort_by` is not set) scores up to `500` active SQL-filtered candidates using batched O(1) queries (rating stats, weekly slots, linked services, price fairness) and sorts descending with deterministic tie-breakers (`-skill_score`, `-review_count`, `distance_km ASC NULLS LAST`, `worker_id ASC`). Explicit `sort_by` (`location`, `rating`, `wage_asc`, `wage_desc`, `experience`, `jobs`) still overrides default ranking. Short ASCII terms (`ac`, `tap`) use word boundaries and post-filtering on both default and explicit-sort paths.
- **Formulas (all components in $[0, 1]$):**
  - **Composite score:**

    $$
    \text{MatchScore} = 0.40\,S + 0.25\,D + 0.20\,\text{RatingScore} + 0.15\,A
    $$

  - **Skill score ($S$):** structured `worker_services` → `services.service_name` checked before `workers.skill`:
    - Exact match: `1.00` | Synonym (English/Telugu + STT variants): `0.85` | Related trade: `0.60` | No match: `0.00`
  - **Distance score ($D$, Haversine $R = 6371\text{ km}$, missing coords → `0.00`):**

    $$
    a = \sin^2\!\left(\frac{\Delta\phi}{2}\right) + \cos\phi_1\cos\phi_2\sin^2\!\left(\frac{\Delta\lambda}{2}\right), \quad d = 2R\arcsin(\sqrt{a}), \quad D = \max\!\left(0,\,1 - \frac{d}{R_{\max}}\right)
    $$

  - **Bayesian rating score ($m = 5.0$, fallback $C = 3.0$ if 0 reviews; unrated gets $C/5$, never `1.0`; ignores stale `workers.rating` when `review_count = 0`):**

    $$
    R = \frac{v}{v+m}\,r + \frac{m}{v+m}\,C, \qquad \text{RatingScore} = \frac{R}{5}
    $$

  - **Availability score ($A$):** uses `workers.availability`, `workers.current_status`, and `worker_availability` weekly day/time slots:
    - Confirmed available: `1.00` | Unconfirmed: `0.50` | Unavailable / offline / busy / outside slot: `0.00`
- **Used:** Pure domain module (no DB/FastAPI deps), PostgreSQL/SQLite portable SQLAlchemy batch queries, `GET /workers/smart-match` (added optional `requested_date`, `requested_time`).
- **Code:**
  - Weights & constants: [backend/services/matching.py](./backend/services/matching.py#L22)
  - Synonyms & related map: [SERVICE_SYNONYM_GROUPS](./backend/services/matching.py#L59), [RELATED_SERVICE_MAP](./backend/services/matching.py#L73)
  - Component scorers & ranker: [skill](./backend/services/matching.py#L218), [haversine](./backend/services/matching.py#L277), [distance](./backend/services/matching.py#L291), [bayesian](./backend/services/matching.py#L323), [availability](./backend/services/matching.py#L368), [composite](./backend/services/matching.py#L440), [rank_workers](./backend/services/matching.py#L560)
  - API integration: [smart_match_workers](./backend/routers/workers.py#L455), [availability_map](./backend/routers/workers.py#L91), [services_info](./backend/routers/workers.py#L122)
  - Response schema & types: [backend/schemas.py](./backend/schemas.py#L142), [lib/types.ts](./lib/types.ts#L38)
  - Default ranking enabled (no forced `sort_by=location`): [app/homePage.tsx](./app/homePage.tsx#L241)

### R2.2 — Matching Evaluation (30 Labelled Cases)

**Additional validation.** 29 of the 30 small pools guarantee a Top-3 hit after filtering. The [harder benchmark](docs/EVIDENCE.md#ranking-audit) tests 120 additional synthetic queries. On 40 held-out cases, 38 had a Top-3 hit and 32 activated the newcomer slot. [Text recognition](docs/EVIDENCE.md#language-evidence) is measured separately.
- **Implemented:** 30 synthetic, independently labelled cases (fixed `reference_now = 2026-12-21T10:00:00`, zero PII) covering exact/synonym/Telugu/`AC` matches, nearby vs distant, Bayesian review counts/unrated, weekly schedule conflicts, missing coords, new-worker exploration, multi-factor conflicts, linked services, and `< 3` candidate cases. Runner calls production `rank_workers()` directly — no hardcoded accuracy, no weight tuning.
- **Formulas:**

  $$
  \text{Top-3 Accuracy} = \frac{\sum_{q} \mathbf{1}[\text{Top3}(q)\cap \text{Relevant}(q)\neq\emptyset]}{30}\times 100
  $$

  $$
  \text{Precision@3} = \frac{\sum_{q} |\text{Top3}(q)\cap \text{Relevant}(q)|}{\sum_{q} |\text{Top3}(q)|}
  $$

- **Result:** **Top-3 Accuracy:** **29/30 = 96.67%** | **Precision@3:** **59/82 = 0.7195 (71.95%)** (`CASE-28` missed: budget-only outlier outside the 4-factor model).
- **Code:**
  - Dataset: [backend/evaluation/matching_eval_dataset.json](./backend/evaluation/matching_eval_dataset.json)
  - Evaluator script: [backend/evaluation/evaluate_matching.py](./backend/evaluation/evaluate_matching.py#L113)

### R2.3 — Fair Exploration for New Workers
- **Rule:** Eligible if active (`is_active ≠ False`), matches query (`S ≥ 0.85` when searching; `1.00` on default browse), confirmed available (`A ≥ 1.00`), AND (`completed_jobs ≤ 5` OR account age `≤ 30` days).
- **Slot behavior:** If no qualifying new worker is already in Top 3 (and `> 3` candidates exist), reserves **at most 1 slot** (index `2` / position #3) for the best qualifying new worker by `match_score`, tie-breaking by fewest `completed_jobs` then deterministic SHA-256 rotation keyed by `role:user_id:normalized_query`. Preserves positions #1–#2 and all filters.
- **UI & fields:** Returns `is_new_worker` and `is_exploration_slot`; renders `New Worker` badge without exposing registration dates.
- **Code:**
  - Constants & logic: [exploration config](./backend/services/matching.py#L50), [is_new_worker](./backend/services/matching.py#L459), [_apply_exploration_slot](./backend/services/matching.py#L484)
  - UI badges: [app/homePage.tsx](./app/homePage.tsx#L408), [app/worker_info.tsx](./app/worker_info.tsx#L723)

### R2.4 — Price Fairness vs Area Average
- **Rules:**
  - **Unit isolation:** explicit `worker_services.service_price > 0` (`service`) compared only with same `service_id`; `workers.hourly_rate > 0` (`hourly`) compared only with same canonical skill (`primary_canonical_service`). Catalog `services.base_price` fallback alone returns `insufficient_data` (never mixes units or compares catalog price to itself).
  - **Area grouping:** exact normalized `pincode`, else exact normalized `city` when `pincode` is unset. Never merges unrelated areas.
  - **Minimum sample:** $n \ge 3$ valid positive finite prices (including evaluated worker); else `insufficient_data`.
- **Formulas (`Decimal` arithmetic — exact ±10% boundaries):**

  $$
  \text{AveragePrice} = \frac{1}{n}\sum_{i=1}^{n} P_i, \qquad \text{PriceDifferencePercent} = \frac{\text{WorkerPrice} - \text{AveragePrice}}{\text{AveragePrice}} \times 100
  $$

  - `< -10%` → `below_average` | `[-10%, +10%]` inclusive → `near_average` | `> +10%` → `above_average` | `n < 3` → `insufficient_data`.
- **Output & UI:** Returns `{worker_price, area_average_price, price_difference_percent, price_fairness, comparable_count, price_unit}` (informational only; no `/hr` labels).
- **Code:**
  - Pure `Decimal` logic: [backend/services/price_fairness.py](./backend/services/price_fairness.py#L15), [area_key](./backend/services/price_fairness.py#L53), [service_key](./backend/services/price_fairness.py#L67), [classify](./backend/services/price_fairness.py#L85), [compute](./backend/services/price_fairness.py#L98)
  - Batch SQL lookup: [_compute_price_fairness_batch](./backend/routers/workers.py#L193)
  - Schema: [PriceFairnessResponse](./backend/schemas.py#L130)
  - Shared UI formatter & views: [formatPriceFairness](./lib/format.ts#L98), [app/homePage.tsx](./app/homePage.tsx#L392), [app/worker_info.tsx](./app/worker_info.tsx#L764)

---

## R3 — Skill Development for Workers

Help workers grow their income by learning skills that customers request in their area. **MC3 live verification is pending.** Check all four requirements with real booking data and a signed-in worker on a device.

### R3.1 — Skill-Gap Suggestions from Local Job Demand
- **Implemented** — **Worker Profile → Skill Development → Explore Recommended Skills** shows the skill, area, profession, request count, demand level and reason for each suggestion. **Explore lesson** opens a matching published course when available.
- **Eligibility** — Group non-cancelled booking requests by area and skill over the last 90 days. A skill needs at least five requests from at least three distinct customers in the worker’s area and trade. The service name identifies the skill, with the booked worker’s primary skill as a fallback.
- **Skill gap** — Exclude skills covered by the signed-in worker’s profile, linked services or certificates. A general trade request alone cannot establish demand for a specific lesson. The dashboard explains when profile details or local data are insufficient.
- **Demand levels** — Medium for 5–9 requests and High for 10 or more.
- **Used** — FastAPI, SQLAlchemy, shared trade synonyms and `GET /learning/demand?days=90`.
- **Code** — [Booking aggregation](./backend/services/skill_demand.py#L66), [skill comparison](./backend/services/skill_demand.py#L153), [demand endpoint](./backend/routers/learning.py#L199), [worker dashboard](./app/worker_learning.tsx#L66).

### R3.2 — Short Telugu Video Lessons & Five-Question Quizzes
- **Implemented** — Workers can browse Electrician, Plumber, Painter, Carpenter and Mechanic courses, watch a Telugu video and answer five questions with four options each. Switching between Telugu, Hindi and English keeps selected answers. **My Learning** shows progress, attempts and scores.
- **Used** — React Native, YouTube playback, `expo-av`, `GET /learning/me` and `PUT /learning/lessons/{id}/progress`. The API withholds correct answers until submission.
- **Code** — [Lesson catalog](./backend/services/learning_demo.py#L130), [video sources and durations](./backend/LEARNING.md#source-register), [course player and quiz](./components/course-player.tsx#L72), [progress tracking](./backend/routers/learning.py#L291).

### R3.3 — Course Certificates (Pass ≥ 60%)
- **Implemented** — The server grades all five answers and records each attempt. A first pass issues a certificate for that worker and lesson. Later passes reuse the same certificate. Workers can retry after a failed attempt and download earned certificates from **Certificates**.
- **Formula** — $\text{Score} = \frac{\text{Correct answers}}{5} \times 100$. Three correct answers earn **60%** and pass. Two earn **40%** and allow a retry.
- **Used** — `POST /learning/lessons/{id}/attempts`, SQLAlchemy attempt and certificate records, and an HTML certificate download.
- **Code** — [Submission and grading](./backend/routers/learning.py#L308), [certificate model](./backend/learning_models.py#L91), [certificate display and download](./components/learning-certificate.tsx#L13).

### R3.4 — Demand Heatmap by Skill & Location
- **Implemented** — **Demand** shows which skills customers request in each area. Workers can filter by city, area, profession, skill and a 7-, 30- or 90-day period. Live results require at least three distinct customers per area and skill. Map points approximate service areas and keep customer addresses private.
- **Map legend** — Low below 5 requests, Moderate at 5–9, High at 10–14 and Very High at 15 or more. Area totals sum the visible skill groups after filtering.
- **Used** — [Location matching](./backend/services/demand_places.py), [area totals](./backend/services/skill_demand.py#L188), [map filters](./components/skill-map.tsx#L13) and [CARTO map tiles](./components/DemandHeatmap.tsx#L9). Set `EXPO_PUBLIC_CARTO_API_KEY` in the local root `.env` and restart Expo.

### R3 Demo & Verification (MC3)
1. **Show a suggestion.** Sign in as a worker with a registered area and profession. Open **Explore Recommended Skills** and show a missing skill, the local request count and the linked lesson.
2. **Play the lesson.** Select **Explore lesson**, confirm Telugu audio on the device and answer all five quiz questions.
3. **Earn a certificate.** Submit at least three correct answers. Show the score and certificate, then reopen **Certificates** and download the saved award.
4. **Verify demand.** Open **Demand**, choose the same city, profession and skill for 90 days, and show where customers requested it. Check the **Live** label. If the map switches to **DEMO DATA**, select **Return to live demand**. Record insufficient coverage if no live groups qualify. Simulated data cannot satisfy MC3.

- **Tests** — [Booking to certificate](./backend/tests/test_learning.py#L213), [all five professions and location restrictions](./backend/tests/test_learning.py#L250), [quiz languages and map filters](./backend/tests/test_learning.py#L161), [worker navigation and quiz UI](./__tests__/worker_learning.test.tsx).

---

## R4 — Role-Based Access & Protection of Worker Identity

### R4.1 — Role-Based Login & Access Control
- **Implemented:** Customers (`user`), workers (`worker`) and admins (`admin`) sign in through `POST /login`. Public registration accepts only customers and workers. The backend verifies the account, role and session before granting access. Missing or invalid credentials return `401`. A signed-in user with the wrong role receives `403`.
- **Access rules:**
  - **Customer:** Creates bookings, views their own booking OTPs and approves or declines final price changes.
  - **Worker:** Edits their own profile and verifies OTPs for assigned bookings. Workers cannot change their own verification status.
  - **Admin:** Searches accounts, reviews reported users, verifies workers and moderates accounts. An admin cannot act as a customer even when their numeric IDs match.
- **Used:** FastAPI dependencies, JWTs with `token_version` session revocation, database role checks and Expo Router screen guards.
- **Code:**
  - Login & permissions: [login](./backend/main.py#L968), [get_current_user](./backend/auth.py#L219), [require_role](./backend/auth.py#L233), [booking permissions](./backend/routers/bookings.py)
  - Screens: [login](./app/login.tsx), [route guards](./app/_layout.tsx), [user search](./app/admin_search_users.tsx), [moderation](./app/admin_moderation.tsx)

### R4.2 — Input Validation, Rate Limits & Error Handling
- **Implemented:** Pydantic checks roles, phone numbers (7–15 digits), text lengths, coordinate ranges and finite numeric values. Invalid request bodies return `422` with validation details. Unexpected server errors return a generic `500` response without exposing a traceback.
- **Limits:** `POST /login` allows 10 requests/minute, `GET /workers/smart-match` allows 60/minute and `PUT /workers/{worker_id}` allows 15/minute. Excess requests return JSON with HTTP `429` and a numeric `Retry-After` header in seconds.
- **Used:** Pydantic, FastAPI exception handlers and SlowAPI limits keyed by authenticated role and account ID, falling back to IP for anonymous requests.
- **Code:**
  - Validation & limits: [schemas](./backend/schemas.py#L24), [rate-limit key and handler](./backend/rate_limit.py#L17), [login limit](./backend/main.py#L966), [worker routes](./backend/routers/workers.py#L460)

### R4.3 — Worker Identity & Data Protection
- **Implemented:** Worker search results hide email, phone numbers, age, pincode, street location and exact GPS coordinates. Worker details show email only to the worker. Phone numbers and exact coordinates are available only to the worker or a customer sharing an active booking. Other customers can see the calculated distance without receiving raw coordinates.
- **Used:** bcrypt password hashing, Fernet encryption for bank and UPI details, environment variables for server secrets and Git exclusions for local `.env` files. Log filters redact bearer tokens, JWTs, supported API key formats, encrypted values, email usernames and phone numbers.
- **Code:**
  - Identity & storage: [password hashing](./backend/auth.py#L36), [worker response](./backend/routers/workers.py#L355), [bank encryption](./backend/services/crypto.py)
  - Secrets & logs: [environment template](./backend/.env.example), [Git exclusions](./.gitignore), [log redaction](./backend/logging_config.py)

### R4.4 — Audit Trail & Admin Review
- **Implemented:** Critical actions record the actor ID and role, UTC timestamp, action, affected resource and result in `audit_logs`. Examples include `worker.profile_update`, `booking.start_verified` and `booking.final_price_approved`.
- **Admin review:** Only admins can access `GET /admin/audit-logs`. The **Logs** screen supports date ranges, action, target ID, actor role, result and pagination. Customers and workers can submit complaints with evidence and track their own reports. Admins can review reported accounts and record moderation decisions.
- **Used:** SQLAlchemy, sanitized audit metadata and PostgreSQL row-level security (RLS) for the R4 tables.
- **Code:**
  - Audit storage & access: [record_audit_log](./backend/services/audit.py#L88), [admin audit endpoint](./backend/routers/admin.py#L814), [R4 migration](./backend/migrations/001_r4_security_tables_and_rls.sql)
  - Screens: [audit logs](./app/admin_audit_logs.tsx), [complaints](./app/complaints.tsx), [reported users](./app/admin_reported_users.tsx)

### R4 Demo & Verification
1. **Customer:** Sign in and open a worker profile without an active booking. Confirm that phone and GPS fields are hidden. Use the customer session to request `GET /admin/audit-logs` and show `403`.
2. **Worker:** Sign in and update your own profile. Show that editing another worker's profile returns `403`.
3. **Admin:** Open **Logs**, filter by `worker.profile_update` and show the worker ID, timestamp, action and result from step 2.
4. **Rate limit:** With rate limiting enabled on a local test server, send 11 validly formatted `POST /login` requests from the same IP within one minute. Show the `429` response and `Retry-After` header.

- **Tests:** [R4 security & audit lifecycle](./backend/tests/test_r4_security.py), [booking permissions & OTP audit](./backend/tests/test_booking_otp.py), [admin portal & complaints UI](./__tests__/r4_admin_complaints.test.tsx)

---

## R5 — Multilingual & Accessible Web App for Local Workers

### R5.1 — English, Telugu & Hindi Language Switch
- **Implemented:** The web toolbar switches between English, Telugu and Hindi without restarting the app. The selected language persists across reloads and updates the page language for screen readers. The catalog contains **1,532 English keys** with Telugu and Hindi translations.
- **Dynamic messages:** Booking updates, price offers, OTP attempts, payments, complaints and admin actions use translated templates. Names, job descriptions and typed reasons retain their original text. Unrecognized errors show a localized retry prompt.
- **Used:** React Native Web, Expo Router, a TypeScript language store with React `useSyncExternalStore`, JSON translations and browser `localStorage` (`app_ui_language`).
- **Code:**
  - Language switch & persistence: [toolbar](./components/access.tsx#L40), [language store](./lib/i18n.ts#L180), [web storage](./lib/storage.ts#L53)
  - Translations & dynamic text: [catalog](./lib/messages.json), [message templates](./lib/ui.ts#L44), [error handling](./lib/ui.ts#L69), [notifications](./app/notifications.tsx#L218)

### R5.2 — Read Aloud in the Selected Language

On Worker Requests, [Listen](./lib/worker-request-speech.ts) uses the current card’s customer, service, date, time, agreed amount, status and pending action. The [voice alert switch](./components/worker-voice-alerts.tsx) announces new transitions after opt-in. The [Chrome test](./backend/tests/browser_worker_voice.py) checked both tabs, Stop, interruption, rejection and reload. Chrome used an English device voice and played local audio for Telugu and Hindi. Short audio omits names and custom text.

- **Implemented:** **Listen** reads search results, worker availability, booking status, OTP instructions, payment updates and guide steps. **Stop** ends playback. Switching screens or languages cancels the current announcement. OTP instructions exclude the actual code.
- **Used:** Web Speech API (`speechSynthesis`, `SpeechSynthesisUtterance`) with `en-IN`, `te-IN` and `hi-IN`. If a matching voice is missing, fails or does not start within 3.5 seconds, the Web Audio API plays clips from the selected language’s MP3 file and JSON index. The app loads these files on demand from its own host. eSpeak NG and FFmpeg generate the clips.
- **Code:**
  - Playback & fallback: [Listen and Stop](./components/access.tsx#L18), [voice selection](./lib/speech.ts#L17), [local playback](./lib/local-voice.ts#L56), [voice pack generator](./scripts/build_voice_pack.py)
  - Announcements: [search results](./app/homePage.tsx#L524), [OTP guidance](./app/bookings.tsx#L1041), [payment confirmation](./app/bookings.tsx#L1393), [notifications](./app/notifications.tsx#L225)

### R5.3 — Small-Screen Layout & Web Accessibility
- **Implemented:** Controls and long labels wrap on narrow screens. Language and guide buttons have a minimum touch target of **44 × 44 px**. Visible keyboard focus, button roles, accessible labels and live regions help users navigate and hear updated results.
- **Used:** React Native Web `StyleSheet`, Flexbox, accessibility properties, CSS `:focus-visible`, Playwright, headless Chrome and Lighthouse.
- **Earlier result:** **22 screens × 3 languages × 4 widths = 264 checks** at 360, 375, 390 and 1366 px. The tested layouts had no horizontal page overflow or offscreen buttons or inputs. The latest web export scored **100/100** for landing-page Lighthouse accessibility (target **≥ 90**). At 360 px all 22 routes loaded at the intended path in each of the three languages with no document-level horizontal overflow. This measures initial views only. The fallback chat role and some audit text still appear in English.
- **Code:**
  - Responsive controls: [toolbar and touch targets](./components/access.tsx#L112), [booking rows](./app/bookings.tsx#L1481), [audit log filters](./app/admin_audit_logs.tsx#L273)
  - Accessibility: [keyboard focus](./app/_layout.tsx#L23), [search result announcements](./app/homePage.tsx#L521), [guide announcements](./components/access.tsx#L98)

### R5.4 — First-Run Onboarding & Replay
- **Implemented:** A **four-step guide** opens on the first visit to the customer home screen or worker dashboard. Users can switch languages, listen to each step, go back, skip or finish. **Guide** reopens the walkthrough from the toolbar.
- **Customer flow:** Search for a service → compare workers → book and share the Start OTP on arrival → check the work and price, share the Completion OTP, pay and review.
- **Worker flow:** Set skills, prices and hours → agree on a price and accept → verify the Start OTP → submit proof and final price, verify completion, check payment and review.
- **Used:** Expo Router, React Native `Modal` and `ScrollView`, React state and separate browser storage keys (`guide_customer_v1`, `guide_worker_v1`) to remember Skip or Finish for each role.
- **Code:**
  - Guide content & replay: [customer and worker steps](./components/access.tsx#L47), [first-run check and controls](./components/access.tsx#L77), [shared toolbar](./app/_layout.tsx#L252)

### R5 Demo & Verification
1. **Language:** Sign in as a customer, select Telugu and reload the page. Confirm that the selection persists.
2. **Voice:** Search for a plumber, select **Listen** beside the result count and confirm Telugu playback. Open a worker profile and book a slot. Switch to Hindi and replay a booking status.
3. **Mobile:** Set the browser viewport to **360 × 800 px**. Check the search results, booking form and guide for horizontal scrolling.
4. **Onboarding:** Open **Guide**, complete the four steps and reopen it. Sign in as a worker to show the separate worker walkthrough.

- **Tests:** [Language persistence and catalog checks](./__tests__/access.test.tsx#L23), [onboarding and replay](./__tests__/access.test.tsx#L48), [speech selection and cancellation](./__tests__/access.test.tsx#L76), [dynamic messages and audio clips](./__tests__/access.test.tsx#L91), [360 px Telugu booking and audio playback](./backend/tests/browser_journey.py#L96)
- **Verification scope:** Local Chrome tests confirmed audio output in all three languages without installed India voices. The width checks used simulated sessions and sample data. Physical phone speakers and third-party checkout screens remain unverified.

---

## NFR — Performance, Automated Tests & One-Command Setup

### NFR.1 — Search Under 2 Seconds
- **Implemented:** `python test.py --benchmark` seeds 100 workers in a temporary SQLite database and sends eight search cases through `GET /workers/smart-match` for six cycles. Cases cover English and Telugu queries, a maximum wage and ascending price order. The benchmark checks the returned skill, wage filter and sort order. It fails if any result is invalid or any request takes **2,000 ms or longer**.
- **Measurement:** The first eight calls count toward the maximum. The remaining 40 calls determine the warm median and nearest-rank p95. The browser test measures from entering a query through two animation frames after the response, including the 350 ms search delay.

  | Local test | Samples | Warm median | Warm p95 | Maximum |
  |---|---:|---:|---:|---:|
  | API benchmark in test.py | 48 | 14.31 ms | 18.07 ms | **28.15 ms** |
  | Chrome at 360 px, one matching worker | 11 | 416.6 ms | 433.6 ms | **433.6 ms** |

- **Result:** All samples finished under two seconds. The separate [scale experiment](docs/EVIDENCE.md#scale-experiment) exceeded two seconds at higher loads. These measurements exclude server startup, seeding and production network latency.
- **Used:** FastAPI TestClient, SQLAlchemy cursor events, SQLite, Python `time.perf_counter`, pytest and Playwright.
- **Code:**
  - Search and ranking: [smart-match endpoint](./backend/routers/workers.py#L464), [rank_workers](./backend/services/matching.py#L560)
  - Measurements: [API benchmark](./backend/tests/benchmark_search.py#L18), [browser timing and threshold](./backend/tests/browser_journey.py#L85)

### NFR.2 — Automated Tests & Backend Coverage
- **Implemented:** `python test.py` runs the search benchmark in its own process, then runs backend tests, the coverage check, frontend tests and TypeScript. The command returns a nonzero exit code if any stage fails. Tests use temporary databases and test credentials.
- **Coverage rule:** Coverage.py measures statements and branches across the backend, excluding the virtual environment, migrations and tests. The combined total must reach **60%**. Frontend coverage is reported separately.
- **Result:** **221 backend tests passed**, **70.57% combined backend coverage**, **135 frontend tests passed across 24 suites**, and **0 TypeScript errors**. Frontend line coverage was **40.89%**. The standalone benchmark and optional browser journey each passed separately.
- **Used:** pytest, Coverage.py (`--branch`, `--fail-under=60`), Jest, React Native Testing Library and TypeScript (`--noEmit`).
- **Code:**
  - Runner and isolation: [test.py](./test.py#L10), [coverage gate](./test.py#L33), [backend fixtures](./backend/tests/conftest.py)
  - Phase 2 tests: [booking](./backend/tests/test_work_report_flow.py), [matching](./backend/tests/test_matching_r2.py), [learning](./backend/tests/test_learning.py), [role protection](./backend/tests/test_r4_security.py), [accessibility and languages](./__tests__/access.test.tsx), [demo isolation](./backend/tests/test_local_demo.py)

### NFR.3 — Main User Flow Integration
- **Implemented:** The default suite registers and signs in a customer and worker, searches in Telugu, opens the selected profile, creates and accepts a booking, verifies the Start OTP, submits proof, verifies the Completion OTP, confirms payment and posts a five-star review. Assertions follow the same booking ID through completion.
- **Browser verification:** A separate Chrome test selects Telugu, restores an isolated customer session, searches, checks audio playback, opens the profile and submits a booking at 360 px. API helpers continue that booking through payment and review. The tests simulate email verification and payment processing without sending live OTPs or moving money.
- **Used:** FastAPI TestClient, pytest fixtures, mocked Razorpay responses, Playwright and an Expo web export.
- **Code:** [Search-to-review integration](./backend/tests/test_work_report_flow.py#L125), [browser journey](./backend/tests/browser_journey.py#L16), [browser test instructions](./EVIDENCE.md#browser-integration).

### NFR.4 — One-Command Setup & README
- **Implemented:** From the extracted project root, run `python start.py --demo`. The launcher creates a Python virtual environment, installs Python requirements and JavaScript dependencies, generates temporary credentials, seeds a customer and plumber, and starts FastAPI and Expo. It selects alternate ports if 8000 or 8081 is occupied. The terminal displays the web address and temporary sign-in details.
- **Prerequisites:** Python 3.12 with pip and venv, Node.js 22 or newer, npm and internet access for initial installation. Demo mode ignores project environment files. Use `python start.py` with a configured development database and provider credentials for connected services.
- **Result:** `python start.py --demo --smoke-test` passed from a fresh Windows extraction without installed project dependencies, environment files or an existing database. It checked the API, customer login, plumber search and Expo HTML, then shut down both services. A separate live Chrome check verified sign-in and search. The host already had Python, Node.js, npm and package caches.
- **Used:** Python `venv`, pip, `npm ci`, SQLite, Uvicorn, Expo CLI and temporary directories.
- **Code:**
  - Setup and startup: [dependency installer](./start.py#L48), [launcher](./start.py#L103), [demo accounts](./backend/local_demo.py#L29), [startup checks](./start.py#L87)
  - Documentation: [quick start](./README.md#quick-start), [environment variables](./README.md#environment-variables), [test commands](./README.md#testing--verification)

### NFR Demo & Verification
1. **Start from a fresh copy.** Extract the source archive, open a terminal beside `package.json` and run `python start.py --demo`. Open the printed URL, choose **User**, sign in as `customer@example.com` with the temporary password and search for **Plumber**.
2. **Measure search.** In a second terminal at the project root, run `python test.py --benchmark`. Show the sample count, median, p95, maximum and zero error rate.
3. **Run the suite.** Run `python test.py`. Show the backend coverage total and the final exit codes for all five checks. The main booking integration runs automatically.
4. **Stop the demo.** Press **Ctrl+C** in the first terminal. Use `python start.py --smoke-test` for an automated startup and shutdown check.
