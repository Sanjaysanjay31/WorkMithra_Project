"""Audit trail helper for recording critical security and business actions.

Audit logs are append-only: there are no update/delete endpoints. Sensitive
fields (passwords, tokens, secrets, raw bank details, phone, email) are
stripped or masked before persistence.
"""
import json
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import Request
from sqlalchemy.orm import Session

import database
import models
from logging_config import logger, redact_text

_REDACTED_KEYS = {
    "password",
    "new_password",
    "current_password",
    "hashed_password",
    "token",
    "access_token",
    "reset_token",
    "verify_token",
    "secret",
    "account_number",
    "upi_id",
    "ifsc_code",
    "razorpay_signature",
    "email",
    "phone",
    "alternate_phone",
}


def get_client_ip(request: Optional[Request]) -> Optional[str]:
    """Extract client IP safely (proxy-aware via X-Forwarded-For first hop)."""
    if request is None:
        return None
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        return xff.split(",")[0].strip()[:45]
    if request.client and request.client.host:
        return str(request.client.host)[:45]
    return None


def sanitize_details(details: Optional[Dict[str, Any]]) -> Optional[str]:
    """Serialize audit details with sensitive keys and PII redacted."""
    if not details:
        return None
    cleaned: Dict[str, Any] = {}
    for k, v in details.items():
        if str(k).lower() in _REDACTED_KEYS:
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, str):
            cleaned[k] = redact_text(v)[:500]
        elif isinstance(v, (int, float, bool)) or v is None:
            cleaned[k] = v
        else:
            cleaned[k] = redact_text(str(v))[:500]
    try:
        return json.dumps(cleaned)[:2000]
    except Exception:
        return None


def _resolve_actor_label(db: Optional[Session], actor_id: Optional[int], actor_role: str) -> str:
    if actor_id is None:
        return "anonymous"
    if db is not None and actor_role in ("user", "admin", "worker"):
        try:
            model = models.Worker if actor_role == "worker" else models.User
            row = db.query(model.email, model.full_name).filter(model.id == actor_id).first()
            if row:
                email, full_name = row
                if email and "@" in email:
                    return email.split("@", 1)[0][:60]
                if full_name:
                    return str(full_name).split()[0][:60]
        except Exception:
            pass
    return f"{actor_role}#{actor_id}"


def record_audit_log(
    db: Optional[Session],
    *,
    action: str,
    actor_id: Optional[int] = None,
    actor_role: str = "anonymous",
    actor_label: Optional[str] = None,
    description: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[Any] = None,
    result: str = "success",
    request: Optional[Request] = None,
    ip_address: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    standalone_commit: bool = False,
) -> Optional[models.AuditLog]:
    """Append an audit log entry.

    When `standalone_commit=True` (e.g., failed login or denied access before
    raising HTTPException), writes on an isolated DB session so the audit
    entry is persisted even when the caller's request rolls back.
    When `standalone_commit=False`, attaches to `db` so it commits atomically
    with the business transaction (if the transaction fails, no misleading
    'success' audit log is left behind).
    """
    norm_role = (actor_role or "anonymous").strip().lower()[:20]
    norm_result = result if result in ("success", "failure", "denied") else "success"
    res_id_str = str(resource_id)[:64] if resource_id is not None else None
    ip = ip_address or get_client_ip(request)
    safe_desc = redact_text(description or action)[:500]
    safe_details = sanitize_details(details)

    if standalone_commit or db is None:
        own_db = database.SessionLocal()
        try:
            label = actor_label or _resolve_actor_label(own_db, actor_id, norm_role)
            entry = models.AuditLog(
                actor_id=actor_id,
                actor_role=norm_role,
                actor_label=label,
                action=action[:100],
                description=safe_desc,
                resource_type=resource_type[:50] if resource_type else None,
                resource_id=res_id_str,
                result=norm_result,
                ip_address=ip,
                details=safe_details,
                created_at=datetime.utcnow(),
            )
            own_db.add(entry)
            own_db.commit()
            return entry
        except Exception as exc:
            own_db.rollback()
            logger.warning("audit log standalone write failed for action=%s: %s", action, exc.__class__.__name__)
            return None
        finally:
            own_db.close()

    label = actor_label or _resolve_actor_label(db, actor_id, norm_role)
    entry = models.AuditLog(
        actor_id=actor_id,
        actor_role=norm_role,
        actor_label=label,
        action=action[:100],
        description=safe_desc,
        resource_type=resource_type[:50] if resource_type else None,
        resource_id=res_id_str,
        result=norm_result,
        ip_address=ip,
        details=safe_details,
        created_at=datetime.utcnow(),
    )
    db.add(entry)
    return entry
