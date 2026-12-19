"""Shared slowapi limiter and JSON 429 response handler.

Lives in its own module so routers can apply limits without importing main.py.
Keys authenticated requests by (role, sub) so users behind a shared NAT don't
lock each other out and IP rotation cannot bypass per-user limits; falls back
to proxy-aware client IP for unauthenticated endpoints.
"""
import os

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address


def rate_limit_key(request: Request) -> str:
    """Rate-limit bucket key: authenticated identity if valid JWT, else IP."""
    auth_header = (request.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            from auth import decode_token_safe
            payload = decode_token_safe(token)
            if payload and payload.get("purpose") is None and payload.get("sub") is not None:
                role = payload.get("role", "user")
                return f"acct:{role}:{payload['sub']}"
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        return f"ip:{xff.split(',')[0].strip()}"
    return f"ip:{get_remote_address(request)}"


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Return a clean JSON 429 payload matching FastAPI's {"detail": ...} shape,
    always including a Retry-After header (seconds)."""
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is None:
        try:
            retry_after = int(exc.limit.limit.get_expiry())
        except Exception:
            retry_after = 60
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please slow down and try again shortly."},
        headers={"Retry-After": str(retry_after)},
    )


limiter = Limiter(
    key_func=rate_limit_key,
    enabled=os.getenv("RATE_LIMITING", "1") not in ("0", "false", "False"),
)
