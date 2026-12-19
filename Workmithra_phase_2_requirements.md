# WorkMithra — Phase 2 Requirements

Implemented Phase 2 work (**R1–R2**), formulas, technologies used, and direct code links.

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
| **R3–R5, NFR** | Remaining Phase 2 requirements | Pending |

---

## R1 — Service Booking Flow

### R1.1 — Multilingual Voice & Text Search
- **Implemented:** English & Telugu text search (350 ms debounce, `AbortController`), browser/native voice capture (`te → te-IN`, `en → en-IN`, `hi`, `ta`, `kn`), Indic punctuation cleanup, deterministic English/Telugu synonym matching, and AI intent extraction (`POST /ai/extract`, debounced 600 ms, capped at 6 calls/session).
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

## R3–R5 & NFR
- **R3:** Pending
- **R4:** Pending
- **R5:** Pending
- **NFR:** Pending
