"""Cryptographic helpers for booking-scoped job start/end OTPs.

Design:
  - Uses Python's `secrets` module for unpredictable 6-digit codes.
  - Verifies strictly against a per-OTP salted HMAC-SHA256 digest (`otp_hash`)
    using constant-time comparison (`hmac.compare_digest`).
  - Also encrypts the active OTP at rest with Fernet (`otp_ciphertext`,
    prefixed `enc:v1:`) using a domain-separated key so ONLY the associated
    customer can retrieve the currently active OTP via GET /bookings/{id}/otp.
    Plaintext OTPs are never stored in the database, notification text,
    Socket.IO events, or logs.
  - `otp_ciphertext` is cleared immediately whenever an OTP is consumed,
    superseded, expired, invalidated, or locked out.
"""

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

_ENC_PREFIX = "enc:v1:"
_DEFAULT_EXPIRY_MINUTES = 15
_MIN_EXPIRY_MINUTES = 1
_MAX_EXPIRY_MINUTES = 120
_DEFAULT_MAX_ATTEMPTS = 5
_MIN_MAX_ATTEMPTS = 1
_MAX_MAX_ATTEMPTS = 10
_DEFAULT_RESEND_COOLDOWN_SECONDS = 30
_MIN_RESEND_COOLDOWN_SECONDS = 0
_MAX_RESEND_COOLDOWN_SECONDS = 300


def get_otp_expiry_minutes() -> int:
    raw = os.getenv("BOOKING_OTP_EXPIRY_MINUTES", "").strip()
    if not raw:
        return _DEFAULT_EXPIRY_MINUTES
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_EXPIRY_MINUTES
    return max(_MIN_EXPIRY_MINUTES, min(_MAX_EXPIRY_MINUTES, value))


def get_otp_max_attempts() -> int:
    raw = os.getenv("BOOKING_OTP_MAX_ATTEMPTS", "").strip()
    if not raw:
        return _DEFAULT_MAX_ATTEMPTS
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_MAX_ATTEMPTS
    return max(_MIN_MAX_ATTEMPTS, min(_MAX_MAX_ATTEMPTS, value))


def get_otp_resend_cooldown_seconds() -> int:
    raw = os.getenv("BOOKING_OTP_RESEND_COOLDOWN_SECONDS", "").strip()
    if not raw:
        return _DEFAULT_RESEND_COOLDOWN_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_RESEND_COOLDOWN_SECONDS
    return max(_MIN_RESEND_COOLDOWN_SECONDS, min(_MAX_RESEND_COOLDOWN_SECONDS, value))


def generate_otp_code() -> str:
    """Return a cryptographically unpredictable zero-padded 6-digit OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def generate_otp_salt() -> str:
    """Return a random hex salt scoped to one OTP record."""
    return secrets.token_hex(16)


def _master_seed(env_override: str, domain_label: bytes) -> bytes:
    override = os.getenv(env_override, "").strip()
    if override:
        return override.encode("utf-8")
    bank_key = os.getenv("BANK_ENCRYPTION_KEY", "").strip()
    if not bank_key:
        raise RuntimeError(
            "BANK_ENCRYPTION_KEY (or OTP_ENCRYPTION_KEY / OTP_HASH_KEY) must be set "
            "for booking OTP cryptography."
        )
    return hmac.new(bank_key.encode("utf-8"), domain_label, hashlib.sha256).digest()


def _hmac_key() -> bytes:
    return _master_seed("OTP_HASH_KEY", b"workmithra:booking_otp_hmac:v1")


def _get_fernet():
    from cryptography.fernet import Fernet

    override = os.getenv("OTP_ENCRYPTION_KEY", "").strip()
    if override:
        return Fernet(override.encode("utf-8"))
    derived = _master_seed("OTP_ENCRYPTION_KEY", b"workmithra:booking_otp_fernet:v1")
    return Fernet(base64.urlsafe_b64encode(derived))


def hash_booking_otp(booking_id: int, phase: str, salt: str, otp_code: str) -> str:
    """Compute a domain-separated, salted HMAC-SHA256 digest for a booking OTP."""
    message = f"{int(booking_id)}:{phase}:{salt}:{otp_code}".encode("utf-8")
    return hmac.new(_hmac_key(), message, hashlib.sha256).hexdigest()


def verify_booking_otp_hash(
    booking_id: int,
    phase: str,
    salt: str,
    otp_code: str,
    expected_hash: str,
) -> bool:
    """Constant-time verification against the stored HMAC-SHA256 digest."""
    if not expected_hash or not salt or not otp_code:
        return False
    computed = hash_booking_otp(booking_id, phase, salt, otp_code)
    return hmac.compare_digest(computed, expected_hash)


def encrypt_booking_otp(otp_code: str) -> str:
    """Encrypt an active OTP for customer-only retrieval (never plaintext at rest)."""
    token = _get_fernet().encrypt(otp_code.encode("utf-8")).decode("utf-8")
    return f"{_ENC_PREFIX}{token}"


def decrypt_booking_otp(ciphertext: Optional[str]) -> Optional[str]:
    """Decrypt an active OTP ciphertext in memory for the associated customer."""
    if not ciphertext or not str(ciphertext).startswith(_ENC_PREFIX):
        return None
    token = str(ciphertext)[len(_ENC_PREFIX):].encode("utf-8")
    return _get_fernet().decrypt(token).decode("utf-8")
