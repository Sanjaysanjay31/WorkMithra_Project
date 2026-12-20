import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
load_dotenv()

# Fail fast on missing critical secrets — before the DB engine or routers load.
if not os.getenv("JWT_SECRET"):
    raise RuntimeError(
        "JWT_SECRET is not set in backend/.env. "
        "Generate one: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
    )
from services.crypto import validate_bank_encryption_key
validate_bank_encryption_key()

from fastapi import FastAPI, Depends, HTTPException, Query, Request, status, UploadFile, File, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import or_, text as _sql_text, inspect as _sa_inspect
from sqlalchemy.exc import IntegrityError
from typing import Dict, Any, Optional
import models, schemas, database
from routers.learning import router as learning_router, install_catalog
from database import engine, get_db
from auth import get_current_user, create_access_token, hash_password, verify_password
from logging_config import logger
from services.audit import record_audit_log
import requests as _requests_storage

from slowapi.errors import RateLimitExceeded
from rate_limit import limiter, rate_limit_exceeded_handler

# Create tables
models.Base.metadata.create_all(bind=engine)

# Non-destructive, dialect-aware schema upgrades for existing databases.
# Never drops live user/worker/booking/payment/review tables.
_is_sqlite = engine.dialect.name == "sqlite"

_INDEX_DDL = (
    "CREATE INDEX IF NOT EXISTS ix_bookings_user_created ON bookings (user_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_bookings_worker_created ON bookings (worker_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_bookings_status ON bookings (status)",
    "CREATE INDEX IF NOT EXISTS ix_chat_messages_sender_sent ON chat_messages (sender_id, sent_at)",
    "CREATE INDEX IF NOT EXISTS ix_chat_messages_receiver_sent ON chat_messages (receiver_id, sent_at)",
    "CREATE INDEX IF NOT EXISTS ix_workers_city ON workers (city)",
    "CREATE INDEX IF NOT EXISTS ix_workers_skill ON workers (skill)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_worker_services_pair ON worker_services (worker_id, service_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_worker_availability_day ON worker_availability (worker_id, available_day)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_razorpay_order_id ON payments (razorpay_order_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_razorpay_payment_id ON payments (razorpay_payment_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_webhook_events_event_id ON webhook_events (event_id)",
    "CREATE INDEX IF NOT EXISTS ix_booking_otps_booking_phase ON booking_otps (booking_id, phase)",
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_booking_otps_active_phase ON booking_otps (booking_id, phase) WHERE is_active = 1"
        if _is_sqlite
        else "CREATE UNIQUE INDEX IF NOT EXISTS uq_booking_otps_active_phase ON booking_otps (booking_id, phase) WHERE is_active = TRUE"
    ),
)
for _ddl in _INDEX_DDL:
    try:
        with engine.begin() as _conn:
            _conn.execute(_sql_text(_ddl))
    except Exception as _e:
        print("index creation skipped:", _ddl[:64], "->", _e)

# (table, column, sqlite_def, postgres_def)
_REQUIRED_COLUMNS = (
    ("learning_questions", "translations", "JSON", "JSON"),
    ("learning_course_info", "level", "VARCHAR(20) NOT NULL DEFAULT 'Beginner'", "VARCHAR(20) NOT NULL DEFAULT 'Beginner'"),
    ("users", "token_version", "INTEGER NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "reset_jti", "VARCHAR(64)", "VARCHAR(64)"),
    ("users", "age", "INTEGER", "INTEGER"),
    ("users", "alternate_phone", "VARCHAR(50)", "VARCHAR(50)"),
    ("users", "location", "TEXT", "TEXT"),
    ("users", "preferred_language", "VARCHAR(20)", "VARCHAR(20)"),
    ("users", "moderation_status", "VARCHAR(30) NOT NULL DEFAULT 'active'", "VARCHAR(30) NOT NULL DEFAULT 'active'"),
    ("users", "suspended_until", "TIMESTAMP", "TIMESTAMP"),
    ("users", "moderation_reason", "VARCHAR(500)", "VARCHAR(500)"),
    ("workers", "token_version", "INTEGER NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0"),
    ("workers", "is_active", "BOOLEAN NOT NULL DEFAULT 1", "BOOLEAN NOT NULL DEFAULT TRUE"),
    ("workers", "moderation_status", "VARCHAR(30) NOT NULL DEFAULT 'active'", "VARCHAR(30) NOT NULL DEFAULT 'active'"),
    ("workers", "suspended_until", "TIMESTAMP", "TIMESTAMP"),
    ("workers", "moderation_reason", "VARCHAR(500)", "VARCHAR(500)"),
    ("workers", "reset_jti", "VARCHAR(64)", "VARCHAR(64)"),
    ("workers", "age", "INTEGER", "INTEGER"),
    ("workers", "alternate_phone", "VARCHAR(50)", "VARCHAR(50)"),
    ("workers", "timings", "VARCHAR(255)", "VARCHAR(255)"),
    ("workers", "pincode", "VARCHAR(20)", "VARCHAR(20)"),
    ("workers", "preferred_language", "VARCHAR(20)", "VARCHAR(20)"),
    ("bookings", "price_proposed_by", "VARCHAR(10)", "VARCHAR(10)"),
    ("bookings", "original_agreed_price", "NUMERIC(10, 2)", "NUMERIC(10, 2)"),
    ("bookings", "proposed_final_price", "NUMERIC(10, 2)", "NUMERIC(10, 2)"),
    ("bookings", "price_approval_required", "BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("bookings", "started_at", "DATETIME", "TIMESTAMP"),
    ("bookings", "ended_at", "DATETIME", "TIMESTAMP"),
    ("ratings_reviews", "review_image", "VARCHAR(2000)", "VARCHAR(2000)"),
    ("ratings_reviews", "review_images", "VARCHAR(4000)", "VARCHAR(4000)"),
    ("ratings_reviews", "reviewer_role", "VARCHAR(10) NOT NULL DEFAULT 'user'", "VARCHAR(10) NOT NULL DEFAULT 'user'"),
    ("chat_messages", "sender_role", "VARCHAR(20)", "VARCHAR(20)"),
    ("chat_messages", "receiver_role", "VARCHAR(20)", "VARCHAR(20)"),
    ("payments", "razorpay_order_id", "VARCHAR(255)", "VARCHAR(255)"),
    ("payments", "razorpay_payment_id", "VARCHAR(255)", "VARCHAR(255)"),
    ("payments", "razorpay_signature", "VARCHAR(255)", "VARCHAR(255)"),
    ("payments", "payment_proof_image", "VARCHAR(1000)", "VARCHAR(1000)"),
    ("notifications", "user_role", "VARCHAR(20) DEFAULT 'user'", "VARCHAR(20) DEFAULT 'user'"),
)

try:
    _insp = _sa_inspect(engine)
    _existing_tables = set(_insp.get_table_names())
    _existing_cols = {
        tbl: {c["name"] for c in _insp.get_columns(tbl)}
        for tbl in _existing_tables
    }
except Exception as _e:
    print("schema inspection skipped:", _e)
    _existing_tables = set()
    _existing_cols = {}

for _tbl, _col, _sqlite_def, _pg_def in _REQUIRED_COLUMNS:
    if _tbl not in _existing_tables or _col in _existing_cols.get(_tbl, set()):
        continue
    try:
        with engine.begin() as _conn:
            if _is_sqlite:
                _conn.execute(_sql_text(f"ALTER TABLE {_tbl} ADD COLUMN {_col} {_sqlite_def}"))
            else:
                _conn.execute(_sql_text(f"ALTER TABLE {_tbl} ADD COLUMN IF NOT EXISTS {_col} {_pg_def}"))
    except Exception as _e:
        print(f"column migration skipped ({_tbl}.{_col}):", _e)

# Widen worker_bank_accounts.account_number on PostgreSQL so Fernet ciphertexts
# fit without truncation (SQLite ignores VARCHAR lengths).
if not _is_sqlite and "worker_bank_accounts" in _existing_tables:
    try:
        with engine.begin() as _conn:
            _conn.execute(_sql_text(
                "ALTER TABLE worker_bank_accounts ALTER COLUMN account_number TYPE VARCHAR(255)"
            ))
    except Exception as _e:
        print("bank account column widen skipped:", _e)

if not _is_sqlite and "booking_otps" in _existing_tables:
    try:
        with engine.begin() as _conn:
            _conn.execute(_sql_text(
                "ALTER TABLE booking_otps ALTER COLUMN phase TYPE VARCHAR(16)"
            ))
    except Exception as _e:
        print("booking_otps.phase column widen skipped:", _e)

# Reviews are bidirectional: replace legacy UNIQUE(booking_id) with
# UNIQUE(booking_id, reviewer_role).
_REVIEW_ROLE_DDL = (
    "ALTER TABLE ratings_reviews DROP CONSTRAINT IF EXISTS uq_ratings_reviews_booking_id" if not _is_sqlite else "SELECT 1",
    "DROP INDEX IF EXISTS uq_ratings_reviews_booking_id",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_ratings_reviews_booking_role ON ratings_reviews (booking_id, reviewer_role)",
)
for _ddl in _REVIEW_ROLE_DDL:
    try:
        with engine.begin() as _conn:
            _conn.execute(_sql_text(_ddl))
    except Exception as _e:
        print("review-role migration step skipped:", _ddl[:60], "->", _e)

# PostgreSQL legacy cleanup uses CASCADE and DROP CONSTRAINT, unsupported by SQLite.
if not _is_sqlite:
    # One-time cleanup: drop the old assistant_* tables (no longer used).
    try:
        with engine.begin() as _conn:
            from sqlalchemy import text as _sql_text
            _conn.execute(_sql_text("DROP TABLE IF EXISTS assistant_messages CASCADE"))
            _conn.execute(_sql_text("DROP TABLE IF EXISTS assistant_sessions CASCADE"))
    except Exception as _e:
        print("assistant table cleanup skipped:", _e)

    # One-time: chat_messages.sender_id/receiver_id reference users(id) but in this
    # app a participant can be either a user OR a worker (separate tables), so the
    # FK needs to be dropped to allow both id spaces.
    try:
        with engine.begin() as _conn:
            from sqlalchemy import text as _sql_text
            _conn.execute(_sql_text("ALTER TABLE chat_messages DROP CONSTRAINT IF EXISTS chat_messages_sender_id_fkey"))
            _conn.execute(_sql_text("ALTER TABLE chat_messages DROP CONSTRAINT IF EXISTS chat_messages_receiver_id_fkey"))
            print("chat_messages FK constraints dropped (or already absent)")
    except Exception as _e:
        print("chat_messages FK cleanup skipped:", _e)

    # One-time: notifications.user_id references users(id), but a notification's
    # recipient can be a user OR a worker (separate tables with overlapping
    # ids). Drop the FK so worker recipients don't raise an IntegrityError.
    try:
        with engine.begin() as _conn:
            from sqlalchemy import text as _sql_text
            _conn.execute(_sql_text("ALTER TABLE notifications DROP CONSTRAINT IF EXISTS notifications_user_id_fkey"))
            print("notifications.user_id FK constraint dropped (or already absent)")
    except Exception as _e:
        print("notifications FK cleanup skipped:", _e)

from contextlib import asynccontextmanager as _asynccontextmanager


@_asynccontextmanager
async def _lifespan(app: FastAPI):
    """Capture the running event loop so sync REST endpoints can schedule
    Socket.IO emits on it (replaces the deprecated @on_event("startup"))."""
    import asyncio
    from socket_events import set_main_loop
    set_main_loop(asyncio.get_running_loop())
    try:
        yield
    finally:
        database.dispose_engine()


app = FastAPI(lifespan=_lifespan)

# Add CORS Middleware
# Origins come from ALLOWED_ORIGINS in backend/.env (comma-separated) so
# production enumerates exactly which web origins may call the API. When the
# variable is missing we fall back to the local dev origins — NEVER a
# wildcard, so a misconfigured deploy fails closed instead of opening to all.
# NOTE: allow_origins=["*"] and allow_credentials=True cannot be combined —
# browsers reject the preflight response. We use bearer tokens in headers
# (not cookies), so credentials stay off.
_DEV_ORIGINS = [
    "http://localhost:8081",
    "http://localhost:8082",
    "http://localhost:19006",
    "http://localhost:3000",
]
_origins_csv = os.getenv("ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS = [o.strip() for o in _origins_csv.split(",") if o.strip()] or _DEV_ORIGINS

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,   # set True only if you use httpOnly cookies
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate limiting (in-memory, per client IP) for abuse-prone auth endpoints.
# Set RATE_LIMITING=0 in backend/.env or tests to disable. The limiter itself
# lives in rate_limit.py so routers can apply limits without importing main.
if not limiter.enabled:
    logger.warning("rate limiting is DISABLED (RATE_LIMITING=0)")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    """Graceful fallback for unexpected errors — never crash or leak traces/PII."""
    logger.error("Unhandled error on %s %s: %s", request.method, request.url.path, exc.__class__.__name__)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})

# Include routers (keeps main.py small)
from routers.workers import router as workers_router
from routers.bookings import router as bookings_router
from routers.profiles import router as profiles_router
from routers.chat import router as chat_router
from routers.ai import router as ai_router
from routers.reviews import router as reviews_router
from routers.notifications import router as notifications_router
from routers.services import router as services_router
from routers.worker_services import router as worker_services_router
from routers.availability import router as availability_router
from routers.job_history import router as job_history_router
from routers.assistant import router as assistant_router
from routers.payments import router as payments_router
from routers.complaints import router as complaints_router
from routers.admin import router as admin_router

install_catalog()
app.include_router(learning_router, prefix="/learning", tags=["learning"])
app.include_router(workers_router, prefix="/workers", tags=["workers"])
app.include_router(bookings_router, prefix="/bookings", tags=["bookings"])
app.include_router(profiles_router, prefix="/profiles", tags=["profiles"])
app.include_router(chat_router, prefix="/chat", tags=["chat"])
app.include_router(ai_router, prefix="/ai", tags=["ai"])
app.include_router(reviews_router, prefix="/reviews", tags=["reviews"])
app.include_router(notifications_router, prefix="/notifications", tags=["notifications"])
app.include_router(services_router, prefix="/services", tags=["services"])
app.include_router(worker_services_router, prefix="/worker-services", tags=["worker_services"])
app.include_router(availability_router, prefix="/availability", tags=["availability"])
app.include_router(job_history_router, prefix="/job-history", tags=["job_history"])
app.include_router(assistant_router, prefix="/assistant", tags=["assistant"])
app.include_router(payments_router, prefix="/payments", tags=["payments"])
app.include_router(complaints_router, prefix="/complaints", tags=["complaints"])
app.include_router(admin_router, prefix="/admin", tags=["admin"])

import requests as _requests

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
SUPABASE_BUCKET = os.getenv("SUPABASE_BUCKET_NAME", "all_images")


def _supabase_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Build headers compatible with both modern `sb_secret_`/`sb_publishable_`
    keys and legacy JWT (`eyJ...`) Supabase keys. Per Supabase docs, opaque
    `sb_secret_` keys must NOT be sent inside `Authorization: Bearer`."""
    headers: Dict[str, str] = {"apikey": SUPABASE_KEY}
    if SUPABASE_KEY.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {SUPABASE_KEY}"
    if extra:
        headers.update(extra)
    return headers


@app.get("/health")
def health(db: Session = Depends(get_db)):
    """Liveness/readiness probe for load balancers and monitoring.
    Returns 200 when the API and database are reachable, 503 otherwise.
    The raw DB error is logged server-side but NOT returned to the client,
    so connection strings / driver details never leak."""
    from sqlalchemy import text as _sql_text
    try:
        db.execute(_sql_text("SELECT 1"))
        return {"status": "ok", "database": "up"}
    except Exception as e:
        logger.error("[health] database check failed: %s", e.__class__.__name__)
        raise HTTPException(status_code=503, detail={"status": "degraded", "database": "down"})

_OTP_COOLDOWN_SECONDS = 60
_OTP_CACHE_MAX = 10_000
_email_otp_timestamps: Dict[str, float] = {}


def _prune_otp_timestamps(now_ts: float) -> None:
    if len(_email_otp_timestamps) < _OTP_CACHE_MAX:
        return
    expired = [k for k, ts in _email_otp_timestamps.items() if now_ts - ts >= _OTP_COOLDOWN_SECONDS]
    for k in expired:
        _email_otp_timestamps.pop(k, None)
    if len(_email_otp_timestamps) >= _OTP_CACHE_MAX:
        for k, _ in sorted(_email_otp_timestamps.items(), key=lambda item: item[1])[:1000]:
            _email_otp_timestamps.pop(k, None)


@app.post("/send-otp")
@limiter.limit("5/minute")
def send_otp(request: Request, data: schemas.OTPRequest):
    """Send an OTP email via Supabase Auth with per-email cooldown protection."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise HTTPException(status_code=500, detail="Supabase not configured")

    normalized_email = (data.email or "").strip().lower()
    if not normalized_email:
        raise HTTPException(status_code=422, detail="Email is required")

    now_ts = time.time()
    last_sent = _email_otp_timestamps.get(normalized_email, 0)
    if now_ts - last_sent < _OTP_COOLDOWN_SECONDS:
        remaining = int(_OTP_COOLDOWN_SECONDS - (now_ts - last_sent))
        raise HTTPException(
            status_code=429,
            detail=f"Please wait {remaining} seconds before requesting another OTP",
        )

    try:
        r = _requests.post(
            f"{SUPABASE_URL}/auth/v1/otp",
            headers=_supabase_headers({"Content-Type": "application/json"}),
            json={"email": normalized_email, "create_user": True},
            timeout=20,
        )
        if r.status_code >= 400:
            logger.warning("[send-otp] Supabase error status=%s", r.status_code)
            raise HTTPException(status_code=400, detail="Could not send the OTP — try again shortly")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("[send-otp] failed: %s", e.__class__.__name__)
        raise HTTPException(status_code=502, detail="Could not send the OTP — try again shortly")

    _prune_otp_timestamps(now_ts)
    _email_otp_timestamps[normalized_email] = now_ts
    return {"message": "OTP sent successfully"}


@app.post("/verify-otp")
@limiter.limit("10/minute")
def verify_otp(request: Request, data: schemas.OTPVerify, db: Session = Depends(get_db)):
    """Verify the OTP via Supabase Auth.

    On success issues TWO single-purpose tokens:
      - an `email_verify` token, required by /register so an account can't be
        created without proving control of the email inbox;
      - a `password_reset` token, for the existing forgot-password flow.
    The email_verify token is single-use: its jti is stored (hashed) on an
    EmailVerification row keyed by email, and /register consumes that row.
    """
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise HTTPException(status_code=500, detail="Supabase not configured")
    normalized_email = str(data.email).strip().lower()
    try:
        r = _requests.post(
            f"{SUPABASE_URL}/auth/v1/verify",
            headers=_supabase_headers({"Content-Type": "application/json"}),
            json={"email": normalized_email, "token": data.otp, "type": "email"},
            timeout=20,
        )
        if r.status_code >= 400:
            raise HTTPException(status_code=400, detail="OTP is invalid or expired — request a new one")
        import secrets as _secrets
        from auth import (
            create_reset_token,
            create_email_verify_token,
            hash_reset_jti,
        )

        ev_jti = _secrets.token_urlsafe(16)
        reset_jti = _secrets.token_urlsafe(16)

        existing = (
            db.query(models.EmailVerification)
            .filter(models.EmailVerification.email.ilike(normalized_email))
            .order_by(models.EmailVerification.id.desc())
            .first()
        )
        if existing is None:
            existing = models.EmailVerification(email=normalized_email)
            db.add(existing)
        else:
            existing.email = normalized_email
        existing.jti = hash_reset_jti(ev_jti)
        existing.consumed_at = None

        reset_jti_hash = hash_reset_jti(reset_jti)
        user = db.query(models.User).filter(models.User.email.ilike(normalized_email)).first()
        if user is not None:
            user.reset_jti = reset_jti_hash
        worker = db.query(models.Worker).filter(models.Worker.email.ilike(normalized_email)).first()
        if worker is not None:
            worker.reset_jti = reset_jti_hash
        db.commit()

        return {
            "message": "OTP verified",
            "verify_token": create_email_verify_token(normalized_email, ev_jti),
            "reset_token": create_reset_token(normalized_email, reset_jti),
            "email": normalized_email,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("[verify-otp] failed: %s", e.__class__.__name__)
        raise HTTPException(status_code=502, detail="Could not verify the OTP — try again shortly")


@app.post("/change-password")
@limiter.limit("5/minute")
def change_password(
    request: Request,
    data: schemas.PasswordChange,
    db: Session = Depends(get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Change password using the current password for verification.
    The account being changed must belong to the authenticated token.
    Bumps token_version so every existing session is revoked."""
    try:
        uid = int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")

    if current.get("role") == "worker":
        user = db.query(models.Worker).filter(models.Worker.id == uid).first()
    else:
        user = db.query(models.User).filter(models.User.id == uid).first()

    if not user:
        raise HTTPException(status_code=404, detail="No account found for this token")
    if user.email and data.email and user.email.lower() != data.email.lower():
        raise HTTPException(status_code=403, detail="Email does not match the logged-in account")
    if not verify_password(data.current_password, user.hashed_password):
        record_audit_log(
            db,
            action="auth.password_change",
            actor_id=uid,
            actor_role=current.get("role", "user"),
            description=f"{current.get('role', 'user').title()} failed password change verification",
            resource_type="worker" if current.get("role") == "worker" else "user",
            resource_id=uid,
            result="failure",
            request=request,
            standalone_commit=True,
        )
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.hashed_password = hash_password(data.new_password)
    user.token_version = (user.token_version or 0) + 1
    record_audit_log(
        db,
        action="auth.password_change",
        actor_id=uid,
        actor_role=current.get("role", "user"),
        description=f"{current.get('role', 'user').title()} changed account password",
        resource_type="worker" if current.get("role") == "worker" else "user",
        resource_id=uid,
        result="success",
        request=request,
    )
    db.commit()
    return {"message": "Password updated successfully"}


async def _read_validated_image(file: UploadFile) -> tuple:
    """Read an upload and verify it is a real JPEG/PNG/GIF/WebP image.

    Returns (content_bytes, content_type). Rejects non-images, SVG (can carry
    scripts — never allowed into a public bucket) and anything over 5 MB.
    Size is enforced while streaming so a multi-GB body can't exhaust RAM."""
    content_type = (file.content_type or "").lower()
    if not content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image uploads are allowed")
    if "svg" in content_type:
        raise HTTPException(status_code=400, detail="SVG images are not allowed")
    MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
    chunks = []
    total = 0
    while True:
        chunk = await file.read(1024 * 256)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Image too large (max 5 MB)")
        chunks.append(chunk)
    content = b"".join(chunks)
    # Trust magic bytes, not the client-supplied Content-Type header.
    _MAGIC = (
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"GIF87a", "image/gif"),
        (b"GIF89a", "image/gif"),
        (b"RIFF", "image/webp"),  # further checked for WEBP marker below
    )
    detected = None
    for magic, mime in _MAGIC:
        if content.startswith(magic):
            detected = mime
            break
    if detected == "image/webp" and content[8:12] != b"WEBP":
        detected = None
    if detected is None:
        raise HTTPException(status_code=400, detail="File does not look like a valid image (JPEG/PNG/GIF/WebP only)")
    return content, detected


async def _store_image(content: bytes, content_type: str, path: str) -> str:
    """Upload image bytes to Supabase Storage and return the public URL."""
    try:
        # requests is blocking — run it in a worker thread so the event loop
        # (and other clients) aren't stalled for the duration of the upload.
        import asyncio as _asyncio
        r = await _asyncio.to_thread(
            _requests_storage.post,
            f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{path}",
            headers=_supabase_headers({
                "Content-Type": content_type,
                "x-upsert": "false",
            }),
            data=content,
            timeout=30,
        )
        if r.status_code >= 400:
            # Log status only — never raw response bodies that could echo headers/PII.
            logger.warning("[Supabase upload] status=%s", r.status_code)
            raise HTTPException(
                status_code=400,
                detail="Could not store the image — check the storage bucket configuration",
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.error("[image upload] failed: %s", e.__class__.__name__)
        raise HTTPException(status_code=502, detail="Image upload failed — try again shortly")
    return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_BUCKET}/{path}"


@app.post("/upload-profile-image")
@limiter.limit("10/minute")
async def upload_profile_image(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Upload an avatar to Supabase Storage (bucket: all_images) and save URL on the row.
    The target user/worker always comes from the authenticated token."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise HTTPException(status_code=500, detail="Supabase not configured")
    try:
        uid = int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")
    role = current.get("role", "user")

    content, content_type = await _read_validated_image(file)

    import re as _re
    base_name = (file.filename or "image").rsplit("/", 1)[-1]
    safe_name = _re.sub(r"[^A-Za-z0-9._-]", "_", base_name) or "image"
    path = f"{role}_{uid}/{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}"
    public_url = await _store_image(content, content_type, path)

    # Persist URL on the main thread (SQLAlchemy Session is not thread-safe)
    # and scope strictly by caller role so user #N and worker #N never collide.
    try:
        if role == "worker":
            w = db.query(models.Worker).filter(models.Worker.id == uid).first()
            if w:
                w.profile_image = public_url
                db.commit()
        else:
            u = db.query(models.User).filter(models.User.id == uid).first()
            if u:
                u.profile_image = public_url
                db.commit()
    except Exception as persist_err:
        db.rollback()
        logger.error("[upload-profile-image] failed to persist URL: %s", persist_err.__class__.__name__)
        raise HTTPException(status_code=500, detail="Image uploaded but could not save profile URL")

    return {"url": public_url, "path": path}


@app.post("/upload-review-image")
@limiter.limit("10/minute")
async def upload_review_image(
    request: Request,
    file: UploadFile = File(...),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Upload a photo to attach to a review. Same validation/storage as
    avatars, but the URL is only RETURNED — it is persisted later as part of
    POST /reviews/ (review_image). Stored under review_{uid}/ so review photos
    never collide with profile avatars."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise HTTPException(status_code=500, detail="Supabase not configured")
    try:
        uid = int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")
    role = current.get("role", "user")

    content, content_type = await _read_validated_image(file)

    import re as _re
    base_name = (file.filename or "image").rsplit("/", 1)[-1]
    safe_name = _re.sub(r"[^A-Za-z0-9._-]", "_", base_name) or "image"
    path = f"review_{role}_{uid}/{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}"
    public_url = await _store_image(content, content_type, path)
    return {"url": public_url, "path": path}


@app.post("/bookings/{booking_id}/upload-proof")
@limiter.limit("10/minute")
async def upload_booking_proof_image(
    request: Request,
    booking_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Upload a work-proof photo scoped to an in-progress booking (assigned worker only).

    Reuses the streaming 5 MB limit, magic-byte validation, SVG rejection, and
    Supabase Storage bucket `all_images`, stored under work_proof/{booking_id}/...
    so proof references stay bound to the booking."""
    from booking_status import normalize_status

    if not SUPABASE_URL or not SUPABASE_KEY:
        raise HTTPException(status_code=500, detail="Supabase not configured")
    try:
        uid = int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")

    if current.get("role") != "worker":
        raise HTTPException(status_code=403, detail="Only the assigned worker can upload work-proof photos")

    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.worker_id != uid:
        raise HTTPException(status_code=403, detail="Only the assigned worker can upload work-proof photos")

    b_status = normalize_status(booking.status) or "pending"
    if b_status not in ("in_progress", "work_completed"):
        raise HTTPException(
            status_code=400,
            detail="Work-proof photos can only be uploaded after the Start OTP is verified (job in progress)",
        )

    content, content_type = await _read_validated_image(file)

    import re as _re
    base_name = (file.filename or "proof.jpg").rsplit("/", 1)[-1]
    safe_name = _re.sub(r"[^A-Za-z0-9._-]", "_", base_name) or "proof.jpg"
    path = f"work_proof/{booking.id}/worker_{uid}/{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}"
    public_url = await _store_image(content, content_type, path)
    return {"url": public_url, "path": path}


@app.post("/reset-password")
@limiter.limit("5/minute")
def reset_password(request: Request, data: schemas.PasswordReset, db: Session = Depends(get_db)):
    """Reset a user's password. Requires the reset_token issued by /verify-otp —
    without a verified OTP the reset is rejected. Reset tokens are single-use:
    the jti must match the one recorded on the user row, and it is cleared on
    success. Responses are uniform so the endpoint can't be used to probe
    which emails have accounts."""
    from auth import decode_reset_token, hash_reset_jti

    success_response = {"message": "If the account exists, the password has been reset", "updated_roles": []}

    if not data.otp_token:
        raise HTTPException(status_code=400, detail="OTP verification required — verify the OTP first")

    payload = decode_reset_token(data.otp_token)
    if payload is None:
        raise HTTPException(status_code=400, detail="Reset link expired or invalid — request a new OTP")

    normalized_email = str(data.email).strip().lower()
    token_email = str(payload.get("sub", "")).strip().lower()
    if token_email != normalized_email:
        raise HTTPException(status_code=400, detail="This reset token was issued for a different email")

    user = (
        db.query(models.User)
        .filter(models.User.email.ilike(normalized_email))
        .with_for_update()
        .first()
    )
    worker = (
        db.query(models.Worker)
        .filter(models.Worker.email.ilike(normalized_email))
        .with_for_update()
        .first()
    )
    if not user and not worker:
        return success_response

    jti = payload.get("jti")
    jti_hash = hash_reset_jti(jti) if jti else None

    eligible = []
    for role_name, account in (("user", user), ("worker", worker)):
        if account is not None and jti_hash and account.reset_jti == jti_hash:
            eligible.append((role_name, account))

    if not eligible:
        raise HTTPException(status_code=400, detail="Reset link expired or invalid — request a new OTP")

    new_hash = hash_password(data.password)
    updated_roles = []
    try:
        for role_name, account in eligible:
            account.hashed_password = new_hash
            account.reset_jti = None
            account.token_version = (account.token_version or 0) + 1
            updated_roles.append(role_name)
            record_audit_log(
                db,
                action="auth.password_reset",
                actor_id=account.id,
                actor_role=getattr(account, "role", role_name) if role_name == "user" else "worker",
                description=f"Password reset completed for {role_name} #{account.id}",
                resource_type=role_name,
                resource_id=account.id,
                result="success",
                request=request,
            )
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not reset password — no accounts were updated")

    if updated_roles == ["user", "worker"]:
        msg = "Password updated for both your Client and Worker accounts."
    elif updated_roles == ["user"]:
        msg = "Password updated for your Client account."
    else:
        msg = "Password updated for your Worker account."

    return {"message": msg, "updated_roles": updated_roles}


def _existing_account_filter(model, email, phone):
    """Duplicate-check filter built ONLY from provided identifiers.

    Including a None value would render `column IS NULL`, which matches every
    row missing that column and breaks signup as soon as one such row exists."""
    clauses = []
    if email is not None:
        clauses.append(model.email == email)
    if phone is not None:
        clauses.append(model.phone == phone)
    if not clauses:
        return None
    return or_(*clauses) if len(clauses) > 1 else clauses[0]


@app.post("/register", response_model=schemas.WorkerCreateResponse)
@limiter.limit("5/minute")
def register(
    request: Request,
    user: schemas.UserCreate,
    db: Session = Depends(get_db),
    verify_token: Optional[str] = Query(None, description="email_verify token from /verify-otp (legacy location)"),
    x_verify_token: Optional[str] = Header(None, alias="X-Verify-Token", description="Preferred: keeps the proof token out of URLs and access logs"),
):
    """Register a new user. The role field determines whether a User or Worker
    row is created. Both return the same response shape so the client can
    handle either role with one code path.

    Email verification is REQUIRED: the token issued by /verify-otp must be
    presented (X-Verify-Token header preferred; query param accepted for older
    clients) and the matching EmailVerification row is consumed on success.
    Without it registration is rejected — the OTP flow is the only proof that
    the registrant controls the email inbox.
    """
    from auth import decode_email_verify_token, hash_reset_jti

    role = getattr(user, "role", "user") or "user"

    # An account needs a login identifier and a name — the columns are NOT
    # NULL and login matches only on email/phone, so reject early with a 422
    # instead of failing the insert (500) or creating an unreachable account.
    if not user.full_name or not user.full_name.strip():
        raise HTTPException(status_code=422, detail="full_name is required")
    if user.email is None and not user.phone:
        raise HTTPException(status_code=422, detail="Provide an email or a phone number")

    # ---- Email verification gate (header takes precedence over query) ----
    presented_token = x_verify_token or verify_token
    if not presented_token:
        raise HTTPException(
            status_code=400,
            detail="Email verification required — verify the OTP before registering",
        )
    payload = decode_email_verify_token(presented_token)
    if payload is None:
        raise HTTPException(
            status_code=400,
            detail="Verification link expired or invalid — request a new OTP",
        )
    normalized_email = str(user.email).strip().lower() if user.email is not None else None
    token_email = str(payload.get("sub", "")).strip().lower()
    if normalized_email is None or token_email != normalized_email:
        raise HTTPException(
            status_code=400,
            detail="This verification token was issued for a different email",
        )
    token_jti = payload.get("jti")
    if not token_jti:
        raise HTTPException(
            status_code=400,
            detail="Verification link expired or invalid — request a new OTP",
        )

    jti_digest = hash_reset_jti(token_jti)
    ev = (
        db.query(models.EmailVerification)
        .filter(models.EmailVerification.email.ilike(normalized_email))
        .order_by(models.EmailVerification.id.desc())
        .with_for_update()
        .first()
    )
    if ev is None or not ev.jti or ev.jti != jti_digest or ev.consumed_at is not None:
        raise HTTPException(
            status_code=400,
            detail="Verification link expired or invalid — request a new OTP",
        )

    if role == "worker":
        dup_filter = _existing_account_filter(models.Worker, normalized_email, user.phone)
        db_worker = db.query(models.Worker).filter(dup_filter).first() if dup_filter is not None else None
        if db_worker:
            raise HTTPException(status_code=400, detail="Email or Phone already registered as worker")

        hashed_password = hash_password(user.password)
        new_worker = models.Worker(
            full_name=user.full_name.strip(),
            phone=user.phone,
            email=normalized_email,
            hashed_password=hashed_password,
        )
        db.add(new_worker)
        ev.role = "worker"
        ev.consumed_at = datetime.utcnow()
        try:
            db.flush()
            record_audit_log(
                db,
                action="auth.register",
                actor_id=new_worker.id,
                actor_role="worker",
                actor_label=new_worker.full_name.split()[0] if new_worker.full_name else f"worker#{new_worker.id}",
                description=f"New worker account registered (ID: WKR{new_worker.id:03d})",
                resource_type="worker",
                resource_id=new_worker.id,
                result="success",
                request=request,
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="Email or Phone already registered as worker")
        db.refresh(new_worker)
        return {
            "id": new_worker.id,
            "full_name": new_worker.full_name,
            "phone": new_worker.phone,
            "email": new_worker.email,
            "role": "worker",
            "created_at": new_worker.created_at,
        }
    else:
        dup_filter = _existing_account_filter(models.User, normalized_email, user.phone)
        db_user = db.query(models.User).filter(dup_filter).first() if dup_filter is not None else None
        if db_user:
            raise HTTPException(status_code=400, detail="Email or Phone already registered")

        hashed_password = hash_password(user.password)
        new_user = models.User(
            full_name=user.full_name.strip(),
            phone=user.phone,
            email=normalized_email,
            hashed_password=hashed_password,
            role="user",
        )
        db.add(new_user)
        ev.role = "user"
        ev.consumed_at = datetime.utcnow()
        try:
            db.flush()
            record_audit_log(
                db,
                action="auth.register",
                actor_id=new_user.id,
                actor_role="user",
                actor_label=new_user.full_name.split()[0] if new_user.full_name else f"user#{new_user.id}",
                description=f"New customer account registered (ID: CUS{new_user.id:03d})",
                resource_type="user",
                resource_id=new_user.id,
                result="success",
                request=request,
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="Email or Phone already registered")
        db.refresh(new_user)
        return {
            "id": new_user.id,
            "full_name": new_user.full_name,
            "phone": new_user.phone,
            "email": new_user.email,
            "role": "user",
            "created_at": new_user.created_at,
        }

@app.post("/login")
@limiter.limit("10/minute")
def login(request: Request, user: schemas.UserLogin, db: Session = Depends(get_db)):
    role = getattr(user, "role", "user")
    ident = (user.identifier or "").strip()
    ident_lower = ident.lower()

    if role == "worker":
        db_user = db.query(models.Worker).filter(
            or_(models.Worker.email.ilike(ident_lower), models.Worker.phone == ident)
        ).first()
    else:
        db_user = db.query(models.User).filter(
            or_(models.User.email.ilike(ident_lower), models.User.phone == ident)
        ).first()

    # Guard against OTP-only accounts (nullable hashed_password): passlib raises
    # on a None hash, which would surface as an unhandled 500.
    if not db_user or not db_user.hashed_password or not verify_password(user.password, db_user.hashed_password):
        record_audit_log(
            db,
            action="auth.login",
            actor_id=db_user.id if db_user else None,
            actor_role=role,
            description=f"Failed login attempt for {role} portal",
            resource_type="worker" if role == "worker" else "user",
            resource_id=db_user.id if db_user else None,
            result="failure",
            request=request,
            standalone_commit=True,
        )
        raise HTTPException(status_code=400, detail="Invalid credentials")

    # Enforce explicit admin login gating: a customer cannot obtain admin access,
    # and requesting role='admin' fails with 403 unless the DB row is actually admin.
    db_row_role = "worker" if role == "worker" else (getattr(db_user, "role", None) or "user")
    if role == "admin" and db_row_role != "admin":
        record_audit_log(
            db,
            action="auth.login",
            actor_id=db_user.id,
            actor_role=db_row_role,
            description=f"Unauthorized admin login attempt by {db_row_role} #{db_user.id}",
            resource_type="user",
            resource_id=db_user.id,
            result="denied",
            request=request,
            standalone_commit=True,
        )
        raise HTTPException(status_code=403, detail="Admin privileges required for Admin Login")

    # Moderation & active-account enforcement
    mod_status = (getattr(db_user, "moderation_status", "active") or "active").lower()
    if mod_status == "blocked":
        record_audit_log(
            db,
            action="auth.login",
            actor_id=db_user.id,
            actor_role=db_row_role,
            description=f"Blocked {db_row_role} #{db_user.id} attempted login",
            resource_type="worker" if role == "worker" else "user",
            resource_id=db_user.id,
            result="denied",
            request=request,
            standalone_commit=True,
        )
        raise HTTPException(status_code=403, detail="Your account has been permanently blocked")
    if mod_status == "deactivated":
        raise HTTPException(status_code=403, detail="Account is deactivated")
    if mod_status == "suspended":
        sup_until = getattr(db_user, "suspended_until", None)
        if sup_until is not None and datetime.utcnow() >= sup_until:
            db_user.moderation_status = "active"
            db_user.is_active = True
            db_user.suspended_until = None
            db.commit()
        else:
            until_str = sup_until.strftime("%d %b %Y %H:%M UTC") if sup_until else "further notice"
            raise HTTPException(status_code=403, detail=f"Account is temporarily suspended until {until_str}")

    if getattr(db_user, "is_active", True) is False:
        raise HTTPException(status_code=403, detail="Account is disabled")

    # The role embedded in the JWT always comes from the database row — never from
    # the client request body, so a caller can't mint a token with an elevated role.
    token_role = db_row_role

    # JWT signed with the shared JWT_SECRET from auth.py. The token_version
    # claim ties the session to the account's current revocation counter.
    access_token = create_access_token(
        db_user.id, token_role, token_version=getattr(db_user, "token_version", 0) or 0
    )

    record_audit_log(
        db,
        action="auth.login",
        actor_id=db_user.id,
        actor_role=token_role,
        description=f"{token_role.title()} #{db_user.id} signed in",
        resource_type="worker" if token_role == "worker" else "user",
        resource_id=db_user.id,
        result="success",
        request=request,
    )
    db.commit()

    return {
        "message": "Login successful",
        "access_token": access_token,
        "user": {
            "id": db_user.id,
            "full_name": db_user.full_name,
            "email": db_user.email,
            "role": token_role,
        }
    }


@app.post("/refresh")
@limiter.limit("20/minute")
def refresh_token(request: Request, current: Dict[str, Any] = Depends(get_current_user)):
    """Issue a new access token for the currently authenticated user.
    Tokens expire after 7 days; call this endpoint to extend the session
    without requiring the user to re-enter their password.

    get_current_user re-validates the account against the database (exists,
    active, token not revoked), so a refresh can no longer extend a session
    for a deleted, deactivated, or password-changed account."""
    try:
        uid = int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")
    role = current.get("role", "user")
    try:
        token_version = int(current.get("tv", 0))
    except (TypeError, ValueError):
        token_version = 0
    new_token = create_access_token(uid, role, token_version=token_version)
    return {
        "access_token": new_token,
        "user": {
            "id": uid,
            "role": role,
        }
    }



import socketio
from socket_events import sio

# Wrap FastAPI app with Socket.IO ASGI application.
# Re-assign `app` so that `uvicorn main:app --reload` serves Socket.IO too.
_fastapi_app = app
app = socketio.ASGIApp(sio, other_asgi_app=_fastapi_app)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
