from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from typing import Optional, List, Literal
from datetime import date, time, datetime
import re

# Minimum password length enforced at registration and reset. Bare `str`
# previously accepted a 1-character password.
PASSWORD_MIN_LENGTH = 8
# bcrypt silently truncates beyond 72 bytes; reject instead (see auth.py).
PASSWORD_MAX_BYTES = 72

# The only presence values a worker may set — the SAME whitelist the socket
# layer enforces, so REST and realtime writes can't diverge.
ALLOWED_WORKER_STATUSES = {"online", "available", "busy", "offline"}


def _check_password_bytes(v: str) -> str:
    if len(v.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise ValueError(f"Password must be at most {PASSWORD_MAX_BYTES} bytes")
    return v


class UserBase(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    profile_image: Optional[str] = None
    role: Optional[str] = None
    gender: Optional[str] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    address: Optional[str] = None
    # Free-form locality label ("Madhapur, Hyderabad") shown on profiles.
    location: Optional[str] = Field(default=None, max_length=500)
    alternate_phone: Optional[str] = Field(default=None, max_length=50)
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    preferred_language: Optional[str] = Field(default=None, max_length=20)


class UserCreate(UserBase):
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)

    @field_validator("password")
    @classmethod
    def _password_max_bytes(cls, v: str) -> str:
        return _check_password_bytes(v)


class UserResponse(UserBase):
    id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


# Backwards-compatible request/response models expected by existing code
class OTPRequest(BaseModel):
    email: EmailStr


class OTPVerify(BaseModel):
    email: EmailStr
    otp: str


class PasswordReset(BaseModel):
    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)
    otp_token: Optional[str] = None

    @field_validator("password")
    @classmethod
    def _password_max_bytes(cls, v: str) -> str:
        return _check_password_bytes(v)


class PasswordChange(BaseModel):
    email: EmailStr
    current_password: str
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH)

    @field_validator("new_password")
    @classmethod
    def _password_max_bytes(cls, v: str) -> str:
        return _check_password_bytes(v)


class UserLogin(BaseModel):
    identifier: str
    password: str
    role: Literal["user", "worker"] = "user"


class WorkerBase(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    alternate_phone: Optional[str] = Field(default=None, max_length=50)
    skill: Optional[str] = None
    experience_years: Optional[int] = Field(default=None, ge=0)
    bio: Optional[str] = None
    # Free-text working hours as entered by the worker, e.g. "Mon-Sat 9am-6pm".
    timings: Optional[str] = Field(default=None, max_length=255)
    hourly_rate: Optional[float] = Field(default=None, ge=0)
    availability: Optional[bool] = None
    current_status: Optional[str] = None
    profile_image: Optional[str] = None
    city: Optional[str] = None
    pincode: Optional[str] = Field(default=None, max_length=20)
    location: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    preferred_language: Optional[str] = Field(default=None, max_length=20)


class WorkerCreate(WorkerBase):
    user_id: Optional[int] = None
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)

    @field_validator("password")
    @classmethod
    def _password_max_bytes(cls, v: str) -> str:
        return _check_password_bytes(v)


class PriceFairnessResponse(BaseModel):
    """Non-sensitive R2.4 area-average price comparison."""
    worker_price: Optional[float] = None
    area_average_price: Optional[float] = None
    price_difference_percent: Optional[float] = None
    price_fairness: Literal[
        "below_average", "near_average", "above_average", "insufficient_data"
    ] = "insufficient_data"
    comparable_count: int = 0
    price_unit: Optional[Literal["service", "hourly"]] = None


class WorkerResponse(WorkerBase):
    id: int
    rating: Optional[float] = None
    total_jobs: Optional[int] = None
    completed_jobs: Optional[int] = None
    aadhaar_verified: Optional[bool] = None
    distance_km: Optional[float] = None
    service_price: Optional[float] = None
    review_count: Optional[int] = None
    match_score: Optional[float] = None
    is_new_worker: Optional[bool] = None
    is_exploration_slot: Optional[bool] = None
    price_fairness: Optional[PriceFairnessResponse] = None
    created_at: Optional[datetime] = None
    preferred_language: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class WorkerUpdate(BaseModel):
    """Editable worker fields only — rating/job counters are server-managed."""
    full_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    alternate_phone: Optional[str] = Field(default=None, max_length=50)
    skill: Optional[str] = None
    experience_years: Optional[int] = Field(default=None, ge=0)
    bio: Optional[str] = None
    timings: Optional[str] = Field(default=None, max_length=255)
    hourly_rate: Optional[float] = Field(default=None, ge=0)
    availability: Optional[bool] = None
    current_status: Optional[str] = None
    profile_image: Optional[str] = None
    city: Optional[str] = None
    pincode: Optional[str] = Field(default=None, max_length=20)
    location: Optional[str] = None
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    preferred_language: Optional[str] = Field(default=None, max_length=20)

    @field_validator("current_status")
    @classmethod
    def _status_whitelist(cls, v):
        """Presence is broadcast to every client — keep it on the same closed
        vocabulary the socket layer enforces (schemas.ALLOWED_WORKER_STATUSES),
        so a REST write can't smuggle arbitrary text into status events."""
        if v is None:
            return v
        normalized = str(v).strip().lower()
        if normalized not in ALLOWED_WORKER_STATUSES:
            raise ValueError(f"current_status must be one of: {', '.join(sorted(ALLOWED_WORKER_STATUSES))}")
        return normalized


class ServiceBase(BaseModel):
    service_name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    base_price: Optional[float] = Field(default=None, ge=0)


class ServiceCreate(ServiceBase):
    pass


class ServiceUpdate(BaseModel):
    """Partial update — only the fields present in the request are written.
    Using ServiceBase here previously wiped description/icon/base_price on
    every edit that omitted them."""
    service_name: Optional[str] = None
    description: Optional[str] = None
    icon: Optional[str] = None
    base_price: Optional[float] = Field(default=None, ge=0)


class ServiceResponse(ServiceBase):
    id: int
    created_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class WorkerServiceBase(BaseModel):
    worker_id: int
    service_id: int
    experience_level: Optional[str] = None
    service_price: Optional[float] = Field(default=None, ge=0)


class BookingBase(BaseModel):
    worker_id: Optional[int] = None
    service_id: Optional[int] = None
    booking_date: Optional[date] = None
    booking_time: Optional[time] = None
    status: Optional[str] = None
    problem_description: Optional[str] = None
    estimated_price: Optional[float] = None
    final_price: Optional[float] = None
    customer_address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class BookingCreate(BookingBase):
    pass


class BookingUpdate(BaseModel):
    """Fields a booking participant may change via generic PUT.
    user_id/worker_id/service_id and final_price are excluded — ownership
    cannot be reassigned and final_price can only be locked via /accept-price
    or /work-report."""
    status: Optional[str] = None
    estimated_price: Optional[float] = None
    booking_date: Optional[date] = None
    booking_time: Optional[time] = None
    problem_description: Optional[str] = None
    customer_address: Optional[str] = None


class UserBrief(BaseModel):
    """Minimal client info embedded in booking responses so screens don't need
    a second round-trip per booking."""
    id: int
    full_name: Optional[str] = None
    profile_image: Optional[str] = None


class WorkerBrief(BaseModel):
    """Minimal worker info embedded in booking responses."""
    id: int
    full_name: Optional[str] = None
    skill: Optional[str] = None
    hourly_rate: Optional[float] = None
    rating: Optional[float] = None
    profile_image: Optional[str] = None


class BookingResponse(BookingBase):
    id: int
    user_id: int
    original_agreed_price: Optional[float] = None
    proposed_final_price: Optional[float] = None
    price_approval_required: bool = False
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    # Whose price is currently on the table ('user' | 'worker') while the
    # booking is in negotiation. Server-managed — never client-writable.
    price_proposed_by: Optional[str] = None
    user: Optional[UserBrief] = None
    worker: Optional[WorkerBrief] = None
    model_config = ConfigDict(from_attributes=True)


BookingOTPPhase = Literal["start", "completion"]


class BookingOTPRequest(BaseModel):
    phase: BookingOTPPhase


class BookingOTPRequestResponse(BaseModel):
    """Non-secret confirmation after requesting/generating an OTP.
    Never exposes the OTP code, hash, salt, or ciphertext."""
    booking_id: int
    phase: BookingOTPPhase
    expires_at: datetime
    max_attempts: int
    status: Literal["active"] = "active"
    message: str


class BookingOTPCustomerResponse(BaseModel):
    """Customer-facing active OTP response. Never exposes hash/salt/ciphertext."""
    booking_id: int
    phase: BookingOTPPhase
    otp: str
    expires_at: datetime
    attempts: int
    max_attempts: int
    attempts_remaining: int


class BookingOTPVerifyRequest(BaseModel):
    phase: BookingOTPPhase
    otp: str
    approve_price_change: Optional[bool] = None

    @field_validator("otp", mode="before")
    @classmethod
    def _validate_six_digit_otp(cls, v):
        if v is None:
            raise ValueError("OTP must be a 6-digit code")
        cleaned = str(v).strip()
        if not re.fullmatch(r"\d{6}", cleaned):
            raise ValueError("OTP must be a 6-digit code")
        return cleaned


class ConfirmWorkRequest(BaseModel):
    """Customer completion confirmation payload requiring the Completion OTP."""
    otp: str
    approve_price_change: Optional[bool] = None

    @field_validator("otp", mode="before")
    @classmethod
    def _validate_six_digit_otp(cls, v):
        if v is None:
            raise ValueError("OTP must be a 6-digit code")
        cleaned = str(v).strip()
        if not re.fullmatch(r"\d{6}", cleaned):
            raise ValueError("OTP must be a 6-digit code")
        return cleaned


class ApproveFinalPriceRequest(BaseModel):
    approved: bool


class PriceProposal(BaseModel):
    """A quote or counter-offer on a booking. Must be a positive amount —
    zero/negative proposals are rejected at the schema level."""
    amount: float = Field(gt=0)


class PaymentBase(BaseModel):
    booking_id: Optional[int] = None
    user_id: Optional[int] = None
    worker_id: Optional[int] = None
    amount: float
    payment_method: Optional[str] = None
    payment_status: Optional[str] = None
    transaction_id: Optional[str] = None
    paid_at: Optional[datetime] = None
    payment_proof_image: Optional[str] = None


class PaymentProofRequest(BaseModel):
    """Optional payment receipt image URL submitted by the client after payment."""
    payment_proof_image: Optional[str] = Field(default=None, max_length=1000)
    payment_proof_images: Optional[List[str]] = Field(default=None, max_length=3)

    @field_validator("payment_proof_image")
    @classmethod
    def _check_single_url(cls, v):
        if v is None:
            return v
        s = v.strip()
        if not s:
            return None
        if not s.lower().startswith(("http://", "https://")):
            raise ValueError("payment_proof_image must be an http(s) URL")
        return s

    @field_validator("payment_proof_images")
    @classmethod
    def _check_multi_urls(cls, v):
        if v is None:
            return v
        cleaned = []
        for url in v:
            s = (url or "").strip()
            if not s:
                continue
            if len(s) > 1000 or not s.lower().startswith(("http://", "https://")):
                raise ValueError("Each payment proof image must be an http(s) URL (max 1000 chars)")
            cleaned.append(s)
        return cleaned


class WithdrawRequestCreate(BaseModel):
    """Worker requests a withdrawal of their available balance."""
    amount: float = Field(gt=0)


class WithdrawalRequestResponse(BaseModel):
    id: int
    worker_id: int
    amount: float
    status: str
    admin_note: Optional[str] = None
    requested_at: Optional[datetime] = None
    processed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


_IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_UPI_RE = re.compile(r"^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z]{2,64}$")
_ACCOUNT_NUM_RE = re.compile(r"^\d{9,18}$")


class WorkerBankAccountBase(BaseModel):
    bank_name: Optional[str] = Field(default=None, max_length=255)
    account_number: Optional[str] = Field(default=None, max_length=50)
    ifsc_code: Optional[str] = Field(default=None, max_length=20)
    upi_id: Optional[str] = Field(default=None, max_length=100)
    account_holder_name: Optional[str] = Field(default=None, max_length=255)
    # Required when changing payout details (re-authentication).
    current_password: Optional[str] = None

    @field_validator("account_number")
    @classmethod
    def _validate_account_number(cls, v):
        if v is None:
            return v
        s = v.strip().replace(" ", "")
        if not s:
            return None
        if not _ACCOUNT_NUM_RE.match(s):
            raise ValueError("Account number must be 9 to 18 digits")
        return s

    @field_validator("ifsc_code")
    @classmethod
    def _validate_ifsc(cls, v):
        if v is None:
            return v
        s = v.strip().upper()
        if not s:
            return None
        if not _IFSC_RE.match(s):
            raise ValueError("Invalid IFSC code format (e.g. HDFC0001234)")
        return s

    @field_validator("upi_id")
    @classmethod
    def _validate_upi(cls, v):
        if v is None:
            return v
        s = v.strip()
        if not s:
            return None
        if not _UPI_RE.match(s):
            raise ValueError("Invalid UPI ID format (e.g. name@upi)")
        return s


class WorkerBankAccountResponse(BaseModel):
    """Masked payout profile — plaintext account_number is NEVER returned."""
    id: int
    worker_id: int
    bank_name: Optional[str] = None
    account_number_masked: Optional[str] = None
    has_account_number: bool = False
    ifsc_code: Optional[str] = None
    upi_id: Optional[str] = None
    account_holder_name: Optional[str] = None
    updated_at: Optional[datetime] = None


class WorkerPaymentHistoryItem(BaseModel):
    id: int
    booking_id: Optional[int] = None
    booking_status: Optional[str] = None
    amount: float
    payment_status: str
    payment_method: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    paid_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    payment_proof_image: Optional[str] = None
    client_name: str = "Client"


class WorkerEarningsSummaryResponse(BaseModel):
    total_received: float
    completed_earnings: float
    pending_earnings: float
    withdrawn_amount: float
    pending_withdrawals: float
    available_balance: float
    total_payments_count: int
    payments: List[WorkerPaymentHistoryItem] = []


class PaymentResponse(PaymentBase):
    id: int
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    created_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class PaymentOrderRequest(BaseModel):
    """Open a Razorpay order for a booking. The amount is always the locked
    final_price — the client never chooses how much to pay."""
    booking_id: int


class PaymentOrderResponse(BaseModel):
    """Everything the frontend needs to open Razorpay Checkout. key_id is
    the PUBLIC key (safe for the client); the secret never leaves the backend."""
    payment_id: int
    order_id: str
    key_id: str
    amount_paise: int
    amount: float
    currency: str = "INR"


class PaymentVerifyRequest(BaseModel):
    """Razorpay Checkout success payload — the signature is verified
    server-side with the key secret before a payment is accepted."""
    booking_id: int
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class WorkReportCreate(BaseModel):
    """Worker's proof-of-work submitted when finishing a job. images are
    pre-uploaded URLs (via /upload-review-image), capped at five. final_price
    is required only when the price was never agreed during negotiation."""
    note: Optional[str] = None
    images: Optional[List[str]] = Field(default=None, max_length=5)
    final_price: Optional[float] = Field(default=None, gt=0)


class WorkReportResponse(BaseModel):
    id: int
    booking_id: int
    worker_id: int
    user_id: int
    note: Optional[str] = None
    images: List[str] = []
    created_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class WorkerCreateResponse(BaseModel):
    """Response for worker registration — mirrors WorkerResponse but without
    the password field."""
    id: int
    full_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    role: str = "worker"
    created_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class RatingReviewBase(BaseModel):
    booking_id: Optional[int] = None
    user_id: Optional[int] = None
    worker_id: Optional[int] = None
    rating: float = Field(ge=1, le=5)
    review_text: Optional[str] = None
    # Optional photo URL attached by the reviewer (uploaded first via
    # /upload-review-image). Capped to stop absurdly long strings.
    review_image: Optional[str] = Field(default=None, max_length=2000)
    # Up to FIVE photos per review (each pre-uploaded via /upload-review-image).
    # Both the array length and each URL's length are capped so a client can't
    # bloat rows; the router additionally treats non-URLs as invalid input.
    review_images: Optional[List[str]] = Field(
        default=None,
        max_length=5,
        description="Up to 5 image URLs (http/https) attached to this review",
    )

    @field_validator("review_images")
    @classmethod
    def _check_review_images(cls, v):
        if v is None:
            return v
        for url in v:
            if len(url) > 2000:
                raise ValueError("Each review image URL must be at most 2000 characters")
            if not url.lower().startswith(("http://", "https://")):
                raise ValueError("Each review image must be an http(s) URL")
        return v


class RatingReviewResponse(RatingReviewBase):
    id: int
    created_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class NotificationBase(BaseModel):
    user_id: Optional[int] = None
    title: Optional[str] = None
    message: Optional[str] = None
    type: Optional[str] = None
    is_read: Optional[bool] = None


class OTPVerificationBase(BaseModel):
    phone: Optional[str] = None
    otp_code: str
    expires_at: Optional[datetime] = None
    verified: Optional[bool] = None


class ChatMessageBase(BaseModel):
    sender_id: Optional[int] = None
    receiver_id: Optional[int] = None
    booking_id: Optional[int] = None
    message: Optional[str] = Field(default=None, max_length=4000)
    sent_at: Optional[datetime] = None


class ChatMessageResponse(ChatMessageBase):
    id: int
    # Roles ride along because users and workers have OVERLAPPING id spaces —
    # without them a client rendering history cannot tell worker #5 from
    # user #5.
    sender_role: Optional[str] = None
    receiver_role: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class WorkerAvailabilityBase(BaseModel):
    worker_id: int
    available_day: Optional[str] = None
    start_time: Optional[time] = None
    end_time: Optional[time] = None
    is_available: Optional[bool] = None


class JobHistoryBase(BaseModel):
    booking_id: Optional[int] = None
    worker_id: Optional[int] = None
    user_id: Optional[int] = None
    completion_notes: Optional[str] = None
    completed_at: Optional[datetime] = None


class AssistantMessageCreate(BaseModel):
    role: Literal["ai", "me"]
    text: str = Field(max_length=4000)


class ProfileUpdate(BaseModel):
    """Typed editable extended-profile fields. Replaces the previous raw
    Dict[str, Any] body — unknown keys are ignored and wrong types get a 422
    instead of corrupting typed columns at commit time (unhandled 500)."""
    full_name: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=50)
    email: Optional[EmailStr] = None
    preferred_language: Optional[str] = Field(default=None, max_length=20)
    notification_enabled: Optional[bool] = None
    bio: Optional[str] = Field(default=None, max_length=2000)
    address: Optional[str] = Field(default=None, max_length=500)
    city: Optional[str] = Field(default=None, max_length=120)
    state: Optional[str] = Field(default=None, max_length=120)
    pincode: Optional[str] = Field(default=None, max_length=20)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    profile_image: Optional[str] = Field(default=None, max_length=2000)


class AssistantMessageResponse(BaseModel):
    id: int
    role: str
    text: str
    created_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)

