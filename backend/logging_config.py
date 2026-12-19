"""Centralized logging configuration with PII and secret redaction.

Prevents accidental exposure of JWTs, Bearer tokens, API keys, emails,
phone numbers, and bank account numbers in server logs.
"""
import logging
import re

_PATTERNS = [
    # Bearer tokens & JWTs
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    # Fernet ciphertexts & known provider key prefixes
    (re.compile(r"\benc:v1:[A-Za-z0-9\-_=]+"), "enc:v1:[REDACTED]"),
    (re.compile(r"\b(sb_secret_|rzp_test_|rzp_live_|gsk_|AIza|sk-)[A-Za-z0-9_\-]{6,}"), r"\1[REDACTED]"),
    # Email addresses -> ***@domain
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b"), r"***@\1"),
    # Phone numbers (+91xxxxxxxxxx or 10+ digit sequences)
    (re.compile(r"(?<!\w)(\+?\d[\d\-\s]{8,14}\d)(?!\w)"), "[REDACTED_PHONE]"),
]


def redact_text(value: str) -> str:
    """Mask secrets, tokens, emails, and phone numbers from log messages."""
    text = str(value)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    """Logging filter that scrubs sensitive data before records are emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: redact_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    redact_text(a) if isinstance(a, str) else a
                    for a in record.args
                )
        return True


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure root/app logger once with RedactingFilter attached."""
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )
    redactor = RedactingFilter()
    for handler in root.handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(redactor)
    # HTTPX passes a URL object as a logging argument. Suppress request info logs
    # before any handler (including a later test capture handler) sees it.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    for name in ("uvicorn.access", "uvicorn.error"):
        server_logger = logging.getLogger(name)
        if not any(isinstance(f, RedactingFilter) for f in server_logger.filters):
            server_logger.addFilter(redactor)
    app_logger = logging.getLogger("workmithra")
    if not any(isinstance(f, RedactingFilter) for f in app_logger.filters):
        app_logger.addFilter(redactor)
    app_logger.setLevel(level)
    return app_logger


logger = configure_logging()
