"""Deterministic HMAC-SHA256 signing and verification for reminder queue jobs."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

_V1_KEY = b"synthetic-reminder-queue-v1-signing-key"
_V2_KEY = b"synthetic-reminder-queue-v2-signing-key"


def sign_v1_payload(job_id: str, file_no: str, inbox_id: str, message: str) -> str:
    """Compute a deterministic v1 HMAC signature over job fields."""
    payload = f"v1|{job_id}|{file_no}|{inbox_id}|{message}".encode("utf-8")
    return hmac.new(_V1_KEY, payload, hashlib.sha256).hexdigest()


def verify_v1_job(v1_job: dict[str, Any]) -> bool:
    """Return True when the v1 job carries a valid signature."""
    expected = sign_v1_payload(
        v1_job["job_id"],
        v1_job["file_no"],
        v1_job["inbox_id"],
        v1_job["message"],
    )
    signature = v1_job.get("signature", "")
    return isinstance(signature, str) and hmac.compare_digest(signature, expected)


def sign_v2_payload(
    job_id: str,
    file_no: str,
    group: str,
    inbox_id: str,
    message: str,
    routing_policy: str,
) -> str:
    """Compute a deterministic v2 HMAC signature over migrated job fields."""
    payload = (
        f"v2|{job_id}|{file_no}|{group}|{inbox_id}|{message}|{routing_policy}"
    ).encode("utf-8")
    return hmac.new(_V2_KEY, payload, hashlib.sha256).hexdigest()


def verify_v2_job(v2_job: dict[str, Any]) -> bool:
    """Return True when the migrated v2 job carries a valid v2 signature."""
    if not v2_job.get("signature_valid"):
        return False
    expected = sign_v2_payload(
        v2_job["job_id"],
        v2_job["file_no"],
        v2_job["group"],
        v2_job["inbox_id"],
        v2_job["message"],
        v2_job["routing_policy"],
    )
    signature = v2_job.get("signature", "")
    return isinstance(signature, str) and hmac.compare_digest(signature, expected)
