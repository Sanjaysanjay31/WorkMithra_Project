"""Symmetric encryption helpers for sensitive worker payout data.

Uses Fernet (AES-128-CBC + HMAC-SHA256 authenticated encryption) from the
`cryptography` package with the required `BANK_ENCRYPTION_KEY` env var
(a 32-byte URL-safe base64 Fernet key). Startup validation in
`validate_bank_encryption_key()` fails fast with a `RuntimeError` if the key
is missing or malformed — there is no fallback to `JWT_SECRET`.

Ciphertexts are prefixed with `enc:v1:` so legacy plaintext rows can be read
safely during rollout and upgraded in place without breaking existing data.
"""
import base64
import hashlib
import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

logger = logging.getLogger(__name__)

_ENC_PREFIX = "enc:v1:"


def validate_bank_encryption_key() -> None:
    """Fail fast when BANK_ENCRYPTION_KEY is missing or malformed."""
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise RuntimeError(
            "The 'cryptography' package is required for bank account encryption. "
            "Install dependencies from backend/requirements.txt."
        ) from exc

    configured = os.getenv("BANK_ENCRYPTION_KEY", "").strip()
    if not configured:
        raise RuntimeError(
            "BANK_ENCRYPTION_KEY is not set in backend/.env. "
            "Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    try:
        Fernet(configured.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            "BANK_ENCRYPTION_KEY is invalid (must be a 32-byte URL-safe base64 Fernet key). "
            "Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        ) from exc


def _get_fernet():
    validate_bank_encryption_key()
    from cryptography.fernet import Fernet
    return Fernet(os.getenv("BANK_ENCRYPTION_KEY", "").strip().encode("utf-8"))


def is_encrypted(value: Optional[str]) -> bool:
    return bool(value) and str(value).startswith(_ENC_PREFIX)


def encrypt_secret_field(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if is_encrypted(cleaned):
        return cleaned
    token = _get_fernet().encrypt(cleaned.encode("utf-8")).decode("utf-8")
    return f"{_ENC_PREFIX}{token}"


def decrypt_secret_field(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if not is_encrypted(raw):
        # Legacy plaintext value preserved during non-destructive rollout.
        return raw
    token = raw[len(_ENC_PREFIX):].encode("utf-8")
    return _get_fernet().decrypt(token).decode("utf-8")


def mask_account_number(value: Optional[str]) -> Optional[str]:
    """Return a masked display string (e.g. 'XXXX1234') without exposing the
    full bank account number in API responses or logs."""
    if not value:
        return None
    try:
        plain = decrypt_secret_field(value)
    except Exception:
        # Never crash or leak ciphertext if key rotated unexpectedly.
        return "XXXX"
    if not plain:
        return None
    if len(plain) <= 4:
        return "X" * len(plain)
    return f"{'X' * (len(plain) - 4)}{plain[-4:]}"
