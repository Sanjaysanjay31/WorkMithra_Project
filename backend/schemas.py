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
MAX_MONETARY_AMOUNT = 10_000_000


def _check_password_bytes(v: str) -> str:
    if len(v.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise ValueError(f"Password must be at most {PASSWORD_MAX_BYTES} bytes")
    return v


def _check_phone_number(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    s = v.strip()
    if not s:
        return None
    digits = re.sub(r"[\s\-\(\)\+]", "", s)
    if not digits.isdigit() or len(digits) < 7 or len(digits) > 15:
        raise ValueError("Phone number must contain 7 to 15 digits")
    return s


class UserBase(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[EmailStr] = None
    profile_image: Optional[str] = Field(default=None, max_length=2000)
    role: Optional[str] = Field(default=None, max_length=20)
    gender: Optional[str] = Field(default=None, max_length=30)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    address: Optional[str] = Field(default=None, max_length=500)
    # Free-form locality label ("Madhapur, Hyderabad") shown on profiles.
    location: Optional[str] = Field(default=None, max_length=500)
    alternate_phone: Optional[str] = Field(default=None, max_length=30)
    city: Optional[str] = Field(default=None, max_length=120)
    state: Optional[str] = Field(default=None, max_length=120)
    pincode: Optional[str] = Field(default=None, max_length=20)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    preferred_language: Optional[str] = Field(default=None, max_length=20)


class UserCreate(UserBase):
    role: Literal["user", "worker"] = "user"
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)

    @field_validator("password")
    @classmethod
    def _password_max_bytes(cls, v: str) -> str:
        return _check_password_bytes(v)

    @field_validator("phone", "alternate_phone")
    @classmethod
    def _phone_format(cls, v: Optional[str]) -> Optional[str]:
        return _check_phone_number(v)


class UserUpdate(BaseModel):
    """Bounded editable customer fields (role is excluded)."""
    full_name: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[EmailStr] = None
    profile_image: Optional[str] = Field(default=None, max_length=2000)
    gender: Optional[str] = Field(default=None, max_length=30)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    address: Optional[str] = Field(default=None, max_length=500)
    location: Optional[str] = Field(default=None, max_length=500)
    alternate_phone: Optional[str] = Field(default=None, max_length=30)
    city: Optional[str] = Field(default=None, max_length=120)
    state: Optional[str] = Field(default=None, max_length=120)
    pincode: Optional[str] = Field(default=None, max_length=20)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    preferred_language: Optional[str] = Field(default=None, max_length=20)

    @field_validator("phone", "alternate_phone")
    @classmethod
    def _phone_format(cls, v: Optional[str]) -> Optional[str]:
        return _check_phone_number(v)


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
    otp: str = Field(min_length=4, max_length=12)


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
    identifier: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_BYTES)
    role: Literal["user", "worker", "admin"] = "user"


class WorkerBase(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[EmailStr] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    alternate_phone: Optional[str] = Field(default=None, max_length=30)
    skill: Optional[str] = Field(default=None, max_length=255)
    experience_years: Optional[int] = Field(default=None, ge=0, le=80)
    bio: Optional[str] = Field(default=None, max_length=2000)
    # Free-text working hours as entered by the worker, e.g. "Mon-Sat 9am-6pm".
    timings: Optional[str] = Field(default=None, max_length=255)
    hourly_rate: Optional[float] = Field(default=None, ge=0, le=MAX_MONETARY_AMOUNT, allow_inf_nan=False)
    availability: Optional[bool] = None
    current_status: Optional[str] = Field(default=None, max_length=50)
    profile_image: Optional[str] = Field(default=None, max_length=2000)
    city: Optional[str] = Field(default=None, max_length=120)
    pincode: Optional[str] = Field(default=None, max_length=20)
    location: Optional[str] = Field(default=None, max_length=500)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    preferred_language: Optional[str] = Field(default=None, max_length=20)


class WorkerCreate(WorkerBase):
    user_id: Optional[int] = None
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)

    @field_validator("password")
    @classmethod
    def _password_max_bytes(cls, v: str) -> str:
        return _check_password_bytes(v)

    @field_validator("phone", "alternate_phone")
    @classmethod
    def _phone_format(cls, v: Optional[str]) -> Optional[str]:
        return _check_phone_number(v)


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
    verified: bool = False
    practical_passed: Optional[bool] = None
    created_at: Optional[datetime] = None
    preferred_language: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class WorkerUpdate(BaseModel):
    """Editable worker fields only — rating/job counters are server-managed."""
    full_name: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[EmailStr] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    alternate_phone: Optional[str] = Field(default=None, max_length=30)
    skill: Optional[str] = Field(default=None, max_length=255)
    experience_years: Optional[int] = Field(default=None, ge=0, le=80)
    bio: Optional[str] = Field(default=None, max_length=2000)
    timings: Optional[str] = Field(default=None, max_length=255)
    hourly_rate: Optional[float] = Field(default=None, ge=0, le=MAX_MONETARY_AMOUNT, allow_inf_nan=False)
    availability: Optional[bool] = None
    current_status: Optional[str] = Field(default=None, max_length=50)
    profile_image: Optional[str] = Field(default=None, max_length=2000)
    city: Optional[str] = Field(default=None, max_length=120)
    pincode: Optional[str] = Field(default=None, max_length=20)
    location: Optional[str] = Field(default=None, max_length=500)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    preferred_language: Optional[str] = Field(default=None, max_length=20)

    @field_validator("phone", "alternate_phone")
    @classmethod
    def _phone_format(cls, v: Optional[str]) -> Optional[str]:
        return _check_phone_number(v)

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
    service_name: str = Field(min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)
    icon: Optional[str] = Field(default=None, max_length=500)
    base_price: Optional[float] = Field(default=None, ge=0, le=MAX_MONETARY_AMOUNT, allow_inf_nan=False)


class ServiceCreate(ServiceBase):
    pass


class ServiceUpdate(BaseModel):
    """Partial update — only the fields present in the request are written.
    Using ServiceBase here previously wiped description/icon/base_price on
    every edit that omitted them."""
    service_name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)
    icon: Optional[str] = Field(default=None, max_length=500)
    base_price: Optional[float] = Field(default=None, ge=0, le=MAX_MONETARY_AMOUNT, allow_inf_nan=False)


class ServiceResponse(ServiceBase):
    id: int
    created_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class WorkerServiceBase(BaseModel):
    worker_id: int
    service_id: int
    experience_level: Optional[str] = Field(default=None, max_length=50)
    service_price: Optional[float] = Field(default=None, ge=0, le=MAX_MONETARY_AMOUNT, allow_inf_nan=False)


class BookingBase(BaseModel):
    worker_id: Optional[int] = None
    service_id: Optional[int] = None
    booking_date: Optional[date] = None
    booking_time: Optional[time] = None
    status: Optional[str] = Field(default=None, max_length=50)
    problem_description: Optional[str] = Field(default=None, max_length=2000)
    estimated_price: Optional[float] = Field(default=None, allow_inf_nan=False)
    final_price: Optional[float] = Field(default=None, allow_inf_nan=False)
    customer_address: Optional[str] = Field(default=None, max_length=500)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, allow_inf_nan=False)


class BookingCreate(BookingBase):
    pass


class BookingUpdate(BaseModel):
    """Fields a booking participant may change via generic PUT.
    user_id/worker_id/service_id and final_price are excluded — ownership
    cannot be reassigned and final_price can only be locked via /accept-price
    or /work-report."""
    status: Optional[str] = Field(default=None, max_length=50)
    estimated_price: Optional[float] = Field(default=None, allow_inf_nan=False)
    booking_date: Optional[date] = None
    booking_time: Optional[time] = None
    problem_description: Optional[str] = Field(default=None, max_length=2000)
    customer_address: Optional[str] = Field(default=None, max_length=500)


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
    zero/negative proposals are rejected at the schema level; upper bound
    is enforced by the booking route so it returns the documented 400 error."""
    amount: float = Field(gt=0, allow_inf_nan=False)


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
    amount: float = Field(gt=0, le=MAX_MONETARY_AMOUNT, allow_inf_nan=False)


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
    note: Optional[str] = Field(default=None, max_length=2000)
    images: Optional[List[str]] = Field(default=None, max_length=5)
    final_price: Optional[float] = Field(default=None, gt=0, le=MAX_MONETARY_AMOUNT, allow_inf_nan=False)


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
    rating: float = Field(ge=1, le=5, allow_inf_nan=False)
    review_text: Optional[str] = Field(default=None, max_length=2000)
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
    completion_notes: Optional[str] = Field(default=None, max_length=2000)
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


# ---------------------------------------------------------------------------
# Typed AI & Notification Request Schemas (replaces untyped Dict bodies)
# ---------------------------------------------------------------------------

class AITTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    target_lang: str = Field(default="en-IN", max_length=20)


class AIDetectLangRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class AITranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    source_lang: str = Field(default="auto", max_length=20)
    target_lang: str = Field(default="en-IN", max_length=20)


class AIExtractRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    schema_hint: Optional[str] = Field(default='{ "value": string }', alias="schema", max_length=500)
    model_config = ConfigDict(populate_by_name=True)


class AIChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    system: Optional[str] = Field(default=None, max_length=500)
    target_lang: Optional[str] = Field(default=None, max_length=20)


class PushTokenRequest(BaseModel):
    token: str = Field(min_length=1, max_length=255)


class NotificationCreateRequest(BaseModel):
    audience: Literal["user", "worker"] = "user"
    recipient_id: int
    title: str = Field(default="", max_length=255)
    body: str = Field(default="", max_length=1000)
    kind: str = Field(default="info", max_length=50)


class MarkAllReadRequest(BaseModel):
    audience: Optional[Literal["user", "worker"]] = None


# ---------------------------------------------------------------------------
# R4 Complaints, Moderation, & Audit Log Schemas
# ---------------------------------------------------------------------------

COMPLAINT_STATUSES = Literal["submitted", "under_review", "action_taken", "resolved", "dismissed"]
COMPLAINT_PRIORITIES = Literal["low", "medium", "high"]
MODERATION_ACTIONS = Literal["warning", "suspend", "deactivate", "block", "reinstate"]


class ComplaintEvidenceInput(BaseModel):
    file_url: str = Field(min_length=1, max_length=1000)
    storage_path: Optional[str] = Field(default=None, max_length=500)
    content_type: Optional[str] = Field(default=None, max_length=100)
    file_size: Optional[int] = Field(default=None, ge=0)

    @field_validator("file_url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        s = v.strip()
        if not s.lower().startswith(("http://", "https://")):
            raise ValueError("Evidence URL must start with http:// or https://")
        return s


class ComplaintCreate(BaseModel):
    reported_id: int = Field(gt=0)
    reported_role: Literal["user", "worker"]
    booking_id: Optional[int] = Field(default=None, gt=0)
    category: str = Field(min_length=2, max_length=100)
    priority: COMPLAINT_PRIORITIES = "medium"
    description: str = Field(min_length=10, max_length=2000)
    evidence_urls: Optional[List[str]] = Field(default=None, max_length=5)
    evidence_items: Optional[List[ComplaintEvidenceInput]] = Field(default=None, max_length=5)

    @field_validator("evidence_urls")
    @classmethod
    def _check_evidence_urls(cls, v):
        if v is None:
            return v
        cleaned = []
        for url in v:
            s = (url or "").strip()
            if not s:
                continue
            if len(s) > 1000 or not s.lower().startswith(("http://", "https://")):
                raise ValueError("Each evidence URL must be an http(s) URL (max 1000 chars)")
            cleaned.append(s)
        return cleaned


class ComplaintUpdateRequest(BaseModel):
    status: Optional[COMPLAINT_STATUSES] = None
    priority: Optional[COMPLAINT_PRIORITIES] = None
    admin_notes: Optional[str] = Field(default=None, max_length=2000)
    resolution_message: Optional[str] = Field(default=None, max_length=2000)


class ModerationActionRequest(BaseModel):
    target_id: int = Field(gt=0)
    target_role: Literal["user", "worker"]
    action_type: MODERATION_ACTIONS
    reason: str = Field(min_length=5, max_length=500)
    duration_days: Optional[int] = Field(default=None, ge=1, le=365)
    complaint_id: Optional[int] = Field(default=None, gt=0)


class WorkerVerifyRequest(BaseModel):
    aadhaar_verified: bool
    note: Optional[str] = Field(default=None, max_length=255)


class AuditLogResponse(BaseModel):
    id: int
    actor_id: Optional[int] = None
    actor_role: str
    actor_label: Optional[str] = None
    action: str
    description: Optional[str] = None
    resource_type: Optional[str] = None
    resource_id: Optional[str] = None
    result: str
    ip_address: Optional[str] = None
    details: Optional[str] = None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)
