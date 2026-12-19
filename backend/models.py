from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    Boolean,
    Float,
    DateTime,
    Date,
    Time,
    ForeignKey,
    Index,
    Numeric,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import relationship
from database import Base
from datetime import datetime


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(255), nullable=False, index=True)
    phone = Column(String(50), unique=True, index=True, nullable=True)
    email = Column(String(255), unique=True, index=True, nullable=True)
    profile_image = Column(Text, nullable=True)
    role = Column(String(50), default="user")
    gender = Column(String(50), nullable=True)
    age = Column(Integer, nullable=True)
    address = Column(Text, nullable=True)
    # Free-form locality label shown on profiles ("Madhapur, Hyderabad") —
    # distinct from the structured address/city/state fields.
    location = Column(Text, nullable=True)
    alternate_phone = Column(String(50), nullable=True)
    city = Column(String(120), nullable=True)
    state = Column(String(120), nullable=True)
    pincode = Column(String(20), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    # The language the user speaks — read by chat to pick the translation
    # target for messages addressed to them (mirrors workers.preferred_language).
    preferred_language = Column(String(20), default="en-IN")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_verified = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    moderation_status = Column(String(30), default="active", nullable=False)
    suspended_until = Column(DateTime, nullable=True)
    moderation_reason = Column(String(500), nullable=True)
    hashed_password = Column(String(255), nullable=True)
    # Bumped on password change/reset; tokens carrying an older version are
    # rejected (session revocation). Added by startup DDL on existing DBs.
    token_version = Column(Integer, default=0, nullable=False)
    # SHA-256 digest of the jti of the latest issued password-reset token.
    # Makes reset tokens single-use (only the newest one works, once).
    reset_jti = Column(String(64), nullable=True)

    workers = relationship("Worker", back_populates="user")
    bookings = relationship("Booking", back_populates="user")
    payments = relationship("Payment", back_populates="user")
    reviews = relationship("RatingReview", back_populates="user")


from learning_models import Assessment
from sqlalchemy import exists
from sqlalchemy.orm import column_property


class Worker(Base):
    __tablename__ = "workers"
    __table_args__ = (
        Index("ix_workers_city", "city"),
        Index("ix_workers_skill", "skill"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    full_name = Column(String(255), nullable=False)
    phone = Column(String(50), nullable=True)
    age = Column(Integer, nullable=True)
    alternate_phone = Column(String(50), nullable=True)
    skill = Column(String(255), nullable=True)
    experience_years = Column(Integer, nullable=True)
    bio = Column(Text, nullable=True)
    # Free-text working hours as entered by the worker, e.g. "Mon-Sat 9am-6pm".
    timings = Column(String(255), nullable=True)
    hourly_rate = Column(Numeric(10, 2), nullable=True)
    availability = Column(Boolean, default=True)
    current_status = Column(String(50), default="offline")
    profile_image = Column(Text, nullable=True)
    rating = Column(Float, default=0.0)
    total_jobs = Column(Integer, default=0)
    completed_jobs = Column(Integer, default=0)
    cancelled_jobs = Column(Integer, default=0)
    city = Column(String(120), nullable=True)
    pincode = Column(String(20), nullable=True)
    location = Column(Text, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    aadhaar_verified = Column(Boolean, default=False)
    practical_passed = column_property(exists().where(
        Assessment.worker_id == id, Assessment.published.isnot(None),
        Assessment.passed.is_(True), Assessment.cancelled.is_(None)
    ).correlate_except(Assessment))

    @property
    def verified(self):
        return bool(self.aadhaar_verified and self.practical_passed)
    email = Column(String(255), unique=True, index=True, nullable=True)
    hashed_password = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    # The language the worker speaks — used by chat to pick the right
    # translation target for messages addressed to them.
    preferred_language = Column(String(20), default="te-IN")
    # Deactivated workers can't log in or keep socket sessions (mirrors users).
    is_active = Column(Boolean, default=True)
    moderation_status = Column(String(30), default="active", nullable=False)
    suspended_until = Column(DateTime, nullable=True)
    moderation_reason = Column(String(500), nullable=True)
    # Session revocation anchor — see users.token_version.
    token_version = Column(Integer, default=0, nullable=False)
    # Single-use password-reset anchor — see users.reset_jti. Workers reset
    # their password from this table (they never have a users row).
    reset_jti = Column(String(64), nullable=True)

    user = relationship("User", back_populates="workers")
    services = relationship("WorkerService", back_populates="worker")
    bookings = relationship("Booking", back_populates="worker")
    availability_entries = relationship("WorkerAvailability", back_populates="worker")
    job_histories = relationship("JobHistory", back_populates="worker")
    bank_account = relationship("WorkerBankAccount", back_populates="worker", uselist=False)


class WorkerBankAccount(Base):
    """Bank account / UPI details for a worker, used for withdrawal disbursements.
    One row per worker — upserted on save."""
    __tablename__ = "worker_bank_accounts"

    id = Column(Integer, primary_key=True, index=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), unique=True, nullable=False, index=True)
    bank_name = Column(String(255), nullable=True)
    # Stored encrypted at rest via services.crypto (Fernet token prefixed enc:v1:).
    account_number = Column(String(255), nullable=True)
    ifsc_code = Column(String(20), nullable=True)
    upi_id = Column(String(100), nullable=True)
    account_holder_name = Column(String(255), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    worker = relationship("Worker", back_populates="bank_account")


class Service(Base):
    __tablename__ = "services"

    id = Column(Integer, primary_key=True, index=True)
    service_name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    icon = Column(Text, nullable=True)
    base_price = Column(Numeric(10, 2), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    worker_links = relationship("WorkerService", back_populates="service")
    bookings = relationship("Booking", back_populates="service")


class WorkerService(Base):
    __tablename__ = "worker_services"
    __table_args__ = (
        UniqueConstraint("worker_id", "service_id", name="uq_worker_services_pair"),
    )

    id = Column(Integer, primary_key=True, index=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=False, index=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=False, index=True)
    experience_level = Column(String(50), nullable=True)
    service_price = Column(Numeric(10, 2), nullable=True)

    worker = relationship("Worker", back_populates="services")
    service = relationship("Service", back_populates="worker_links")


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        Index("ix_bookings_user_created", "user_id", "created_at"),
        Index("ix_bookings_worker_created", "worker_id", "created_at"),
        Index("ix_bookings_status", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    booking_date = Column(Date, nullable=True)
    booking_time = Column(Time, nullable=True)
    status = Column(String(50), default="pending")
    problem_description = Column(Text, nullable=True)
    estimated_price = Column(Numeric(10, 2), nullable=True)
    final_price = Column(Numeric(10, 2), nullable=True)
    # Original mutually agreed price preserved if the worker submits a
    # different final price at completion; requires explicit customer approval
    # before payment unlocks.
    original_agreed_price = Column(Numeric(10, 2), nullable=True)
    proposed_final_price = Column(Numeric(10, 2), nullable=True)
    price_approval_required = Column(Boolean, nullable=False, default=False)
    # Whose number is currently on the table: 'user' | 'worker'. While
    # final_price is NULL the booking is in price negotiation — estimated_price
    # holds the latest proposal and this column says who made it, so the other
    # side can accept it. NULL on legacy rows (only workers could set prices
    # then, so NULL is treated as a worker quote).
    price_proposed_by = Column(String(10), nullable=True)
    customer_address = Column(Text, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    started_at = Column(DateTime, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=True)

    user = relationship("User", back_populates="bookings")
    worker = relationship("Worker", back_populates="bookings")
    service = relationship("Service", back_populates="bookings")
    payments = relationship("Payment", back_populates="booking")
    reviews = relationship("RatingReview", back_populates="booking")
    job_history = relationship("JobHistory", back_populates="booking")
    work_report = relationship("WorkReport", back_populates="booking", uselist=False)
    otps = relationship("BookingOTP", back_populates="booking")


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, index=True)
    amount = Column(Numeric(10, 2), nullable=False)
    payment_method = Column(String(50), nullable=True)
    # 'created' (Razorpay order opened), 'paid' (signature verified),
    # 'failed' (verification rejected), legacy 'pending'.
    payment_status = Column(String(50), default="pending")
    transaction_id = Column(String(255), nullable=True)
    # Razorpay gateway ids — unique (nullable) so duplicate captures and
    # order collisions are rejected at the database layer.
    razorpay_order_id = Column(String(255), nullable=True, unique=True, index=True)
    razorpay_payment_id = Column(String(255), nullable=True, unique=True, index=True)
    razorpay_signature = Column(String(255), nullable=True)
    # Optional screenshot / UPI reference image the client uploads after payment.
    payment_proof_image = Column(String(1000), nullable=True)
    paid_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=True)

    booking = relationship("Booking", back_populates="payments")
    user = relationship("User", back_populates="payments")


class WebhookEvent(Base):
    """Processed Razorpay webhook event ledger for idempotent deduplication."""
    __tablename__ = "webhook_events"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String(255), nullable=False, unique=True, index=True)
    event_type = Column(String(100), nullable=True)
    payload_hash = Column(String(64), nullable=False)
    received_at = Column(DateTime, default=datetime.utcnow)


class WithdrawalRequest(Base):
    """A worker's request to withdraw earned funds. Status is managed by the
    admin directly in the database (Supabase): 'pending' -> 'success' or 'failed'."""
    __tablename__ = "withdrawal_requests"

    id = Column(Integer, primary_key=True, index=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=False, index=True)
    amount = Column(Numeric(10, 2), nullable=False)
    # 'pending' = awaiting processing, 'success' = disbursed, 'failed' = rejected
    status = Column(String(20), default="pending", nullable=False)
    # Admin notes (e.g. bank reference, failure reason)
    admin_note = Column(String(500), nullable=True)
    requested_at = Column(DateTime, default=datetime.utcnow)
    processed_at = Column(DateTime, nullable=True)


class WorkReport(Base):
    """Proof-of-work the worker submits when finishing a job: photos of the
    completed work plus an optional note. Submitting the report moves the
    booking to 'awaiting_payment' and unlocks the client's Razorpay payment.
    One report per booking (unique on booking_id)."""

    __tablename__ = "work_reports"

    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=False, unique=True, index=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    note = Column(Text, nullable=True)
    # Up to FIVE photo URLs (JSON array), uploaded via /upload-review-image.
    images = Column(String(4000), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    booking = relationship("Booking", back_populates="work_report")


class RatingReview(Base):
    __tablename__ = "ratings_reviews"
    __table_args__ = (
        # One review per booking PER DIRECTION — clients review workers and
        # workers review clients for the same completed job, so the uniqueness
        # must include the reviewer's side. Enforced at the DB level so
        # concurrent duplicate submissions can't both pass check-then-insert.
        # (Startup DDL migrates existing databases from the old
        # booking_id-only constraint to this one.)
        UniqueConstraint("booking_id", "reviewer_role", name="uq_ratings_reviews_booking_role"),
        Index("ix_ratings_reviews_worker", "worker_id"),
        Index("ix_ratings_reviews_user", "user_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    rating = Column(Float, nullable=False)
    review_text = Column(Text, nullable=True)
    # Optional photo the client attaches as proof/illustration of the job.
    # Stored as a public Supabase Storage URL (uploaded via /upload-review-image).
    review_image = Column(String(2000), nullable=True)
    # Up to FIVE photos per review, persisted as a JSON array of URLs. The
    # single review_image column is kept in sync with the first entry so
    # older clients (and old deploy snapshots mid-migration) still render.
    review_images = Column(String(4000), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=True)
    # Which side WROTE the review: 'user' (client reviewed the worker — the
    # original direction, and the default for all legacy rows) or 'worker'
    # (worker reviewed the client). user_id/worker_id always point at the
    # client and the worker respectively; reviewer_role says who is the
    # reviewer and who is being reviewed:
    #   reviewer_role='user'   -> user_id is the reviewer, worker_id reviewed
    #   reviewer_role='worker' -> worker_id is the reviewer, user_id reviewed
    reviewer_role = Column(String(10), nullable=False, default="user", server_default="user")

    booking = relationship("Booking", back_populates="reviews")
    user = relationship("User", back_populates="reviews")


class UserProfile(Base):
    """Extended user preferences and settings — persisted to the database
    instead of an in-memory dict so data survives restarts and multi-worker
    deployments."""

    __tablename__ = "user_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    role = Column(String(20), nullable=False, default="user")
    full_name = Column(String(255), nullable=True)
    phone = Column(String(50), nullable=True)
    email = Column(String(255), nullable=True)
    preferred_language = Column(String(20), default="en-IN")
    notification_enabled = Column(Boolean, default=True)
    bio = Column(Text, nullable=True)
    address = Column(Text, nullable=True)
    city = Column(String(120), nullable=True)
    state = Column(String(120), nullable=True)
    pincode = Column(String(20), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    profile_image = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        # One extended profile per (user, role). Existing databases that may
        # already contain duplicates are handled at the app level
        # (profiles._get_or_create_profile recovers from the IntegrityError).
        UniqueConstraint("user_id", "role", name="uq_user_profiles_user_role"),
        Index("ix_user_profiles_user_role", "user_id", "role"),
    )


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_audience", "user_id", "user_role"),
    )

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=True)
    message = Column(Text, nullable=True)
    type = Column(String(50), nullable=True)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    # No FK: the recipient can be a user OR a worker (separate tables with
    # overlapping id space). user_role disambiguates whether user_id points to User or Worker.
    user_id = Column(Integer, nullable=True, index=True)
    user_role = Column(String(20), default="user", nullable=True)


class PushToken(Base):
    __tablename__ = "push_tokens"

    id = Column(Integer, primary_key=True, index=True)
    # Same overlapping-id convention as Notification: role disambiguates
    # whether user_id points at a user or a worker.
    user_id = Column(Integer, nullable=False, index=True)
    role = Column(String(10), nullable=False, default="user")
    token = Column(String(255), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class BookingOTP(Base):
    """Booking-scoped OTP record for confirming job start and job end.

    Plaintext OTPs are never stored. Verification checks `otp_hash`
    (salted HMAC-SHA256) in constant time. `otp_ciphertext` holds the
    Fernet-encrypted active code strictly so the associated customer can view
    it in-app, and is cleared as soon as the OTP is consumed, superseded,
    expired, invalidated, or locked out.
    """

    __tablename__ = "booking_otps"
    __table_args__ = (
        Index("ix_booking_otps_booking_phase", "booking_id", "phase"),
        Index(
            "uq_booking_otps_active_phase",
            "booking_id",
            "phase",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = 1"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=False, index=True)
    # 'start' (worker arrival) | 'completion' (customer completion confirmation)
    phase = Column(String(16), nullable=False)
    otp_hash = Column(String(64), nullable=False)
    otp_salt = Column(String(32), nullable=False)
    otp_ciphertext = Column(String(255), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=5)
    is_active = Column(Boolean, nullable=False, default=True)
    verified_at = Column(DateTime, nullable=True)
    consumed_at = Column(DateTime, nullable=True)
    invalidated_at = Column(DateTime, nullable=True)
    requested_by_worker_id = Column(Integer, ForeignKey("workers.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    booking = relationship("Booking", back_populates="otps")


class OTPVerification(Base):
    __tablename__ = "otp_verification"

    id = Column(Integer, primary_key=True, index=True)
    phone = Column(String(50), nullable=True)
    otp_code = Column(String(20), nullable=False)
    expires_at = Column(DateTime, nullable=True)
    verified = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class EmailVerification(Base):
    """Pending registration — created when /verify-otp succeeds, consumed by
    /register. Carries the SHA-256 digest of the email_verify token's jti so
    the token is single-use (only the newest one works, once)."""

    __tablename__ = "email_verification"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), nullable=False, index=True)
    # SHA-256 digest of the email_verify token's jti.
    jti = Column(String(64), nullable=True)
    role = Column(String(20), nullable=True, default="user")
    full_name = Column(String(255), nullable=True)
    phone = Column(String(50), nullable=True)
    password_hash = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    consumed_at = Column(DateTime, nullable=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_sender_sent", "sender_id", "sent_at"),
        Index("ix_chat_messages_receiver_sent", "receiver_id", "sent_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    # No FK: sender/receiver can be either a user or a worker (different tables).
    sender_id = Column(Integer, nullable=True)
    receiver_id = Column(Integer, nullable=True)
    # users and workers have overlapping id spaces, so the numeric ids alone
    # are ambiguous — the role of each participant is stored alongside.
    # Legacy rows (added before these columns existed) have NULL roles.
    sender_role = Column(String(20), nullable=True)
    receiver_role = Column(String(20), nullable=True)
    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=True, index=True)
    message = Column(Text, nullable=True)
    sent_at = Column(DateTime, default=datetime.utcnow)


class WorkerAvailability(Base):
    __tablename__ = "worker_availability"
    __table_args__ = (
        UniqueConstraint("worker_id", "available_day", name="uq_worker_availability_day"),
    )

    id = Column(Integer, primary_key=True, index=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=False, index=True)
    available_day = Column(String(50), nullable=True)
    start_time = Column(Time, nullable=True)
    end_time = Column(Time, nullable=True)
    is_available = Column(Boolean, default=True)

    worker = relationship("Worker", back_populates="availability_entries")


class JobHistory(Base):
    __tablename__ = "job_history"
    __table_args__ = (
        # One history entry per booking (stats are derived from these rows).
        UniqueConstraint("booking_id", name="uq_job_history_booking_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=True, index=True)
    worker_id = Column(Integer, ForeignKey("workers.id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    completion_notes = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=True)

    booking = relationship("Booking", back_populates="job_history")
    worker = relationship("Worker", back_populates="job_histories")


class AssistantMessage(Base):
    """Persisted AI-assistant conversation. The owner can be a user OR a worker
    (separate tables with overlapping id space), so — like chat_messages — the
    owner is stored as (user_id, user_role) without a foreign key."""
    __tablename__ = "assistant_history"
    __table_args__ = (
        Index("ix_assistant_history_user_created", "user_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    user_role = Column(String(20), nullable=False, default="user")
    role = Column(String(10), nullable=False)  # 'ai' | 'me'
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class AuditLog(Base):
    """Append-only audit trail for critical actions and security events."""
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_created_at", "created_at"),
        Index("ix_audit_logs_actor", "actor_role", "actor_id", "created_at"),
        Index("ix_audit_logs_action", "action", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    actor_id = Column(Integer, nullable=True)
    actor_role = Column(String(20), nullable=False, default="anonymous")
    actor_label = Column(String(120), nullable=True)
    action = Column(String(100), nullable=False)
    description = Column(String(500), nullable=True)
    resource_type = Column(String(50), nullable=True)
    resource_id = Column(String(64), nullable=True)
    result = Column(String(20), nullable=False, default="success")  # success | failure | denied
    ip_address = Column(String(45), nullable=True)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Complaint(Base):
    """Customer/worker complaints with protected internal admin notes."""
    __tablename__ = "complaints"
    __table_args__ = (
        Index("ix_complaints_reporter", "reporter_role", "reporter_id", "created_at"),
        Index("ix_complaints_reported", "reported_role", "reported_id", "created_at"),
        Index("ix_complaints_status", "status", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    complaint_code = Column(String(20), unique=True, nullable=True, index=True)
    reporter_id = Column(Integer, nullable=False)
    reporter_role = Column(String(20), nullable=False)  # 'user' | 'worker'
    reported_id = Column(Integer, nullable=False)
    reported_role = Column(String(20), nullable=False)  # 'user' | 'worker'
    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=True, index=True)
    category = Column(String(100), nullable=False)
    priority = Column(String(20), nullable=False, default="medium")  # low | medium | high
    description = Column(Text, nullable=False)
    evidence_urls = Column(Text, nullable=True)
    status = Column(String(30), nullable=False, default="submitted")  # submitted | under_review | action_taken | resolved | dismissed
    resolution_message = Column(Text, nullable=True)
    admin_notes = Column(Text, nullable=True)  # internal admin-only notes
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    resolved_at = Column(DateTime, nullable=True)

    evidence_items = relationship("ComplaintEvidence", back_populates="complaint", cascade="all, delete-orphan")


class ComplaintEvidence(Base):
    """Protected metadata for evidence uploaded against a complaint."""
    __tablename__ = "complaint_evidence"

    id = Column(Integer, primary_key=True, index=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    uploader_id = Column(Integer, nullable=False)
    uploader_role = Column(String(20), nullable=False)
    storage_path = Column(String(500), nullable=True)
    file_url = Column(String(1000), nullable=False)
    content_type = Column(String(100), nullable=True)
    file_size = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="evidence_items")


class ModerationAction(Base):
    """History of admin moderation decisions against users and workers."""
    __tablename__ = "moderation_actions"
    __table_args__ = (
        Index("ix_moderation_actions_target", "target_role", "target_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    target_id = Column(Integer, nullable=False)
    target_role = Column(String(20), nullable=False)  # 'user' | 'worker'
    admin_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action_type = Column(String(30), nullable=False)  # warning | suspend | deactivate | block | reinstate
    reason = Column(String(500), nullable=False)
    duration_days = Column(Integer, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    complaint_id = Column(Integer, ForeignKey("complaints.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
