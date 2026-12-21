"""Upgrade signed v1 reminder queue jobs to v2 jobs."""

from __future__ import annotations

from typing import Any

from ..signer import sign_v2_payload, verify_v1_job


def migrate(
    v1_job: dict[str, Any],
    queue_files: list[dict[str, Any]],
) -> dict[str, Any]:
    """Verify and migrate a queued v1 reminder job into v2 format."""
    same_group = [
        entry for entry in queue_files if entry["group"] == v1_job["group"]
    ]
    routing_policy = "group_fallback" if len(same_group) > 1 else "strict_target"
    if not verify_v1_job(v1_job):
        return {
            "job_id": v1_job["job_id"],
            "file_no": v1_job["file_no"],
            "group": v1_job["group"],
            "inbox_id": v1_job["inbox_id"],
            "message": v1_job["message"],
            "routing_policy": routing_policy,
            "signature_valid": False,
            "signature": "",
        }
    return {
        "job_id": v1_job["job_id"],
        "file_no": v1_job["file_no"],
        "group": v1_job["group"],
        "inbox_id": v1_job["inbox_id"],
        "message": v1_job["message"],
        "routing_policy": routing_policy,
        "signature_valid": True,
        "signature": sign_v2_payload(
            v1_job["job_id"],
            v1_job["file_no"],
            v1_job["group"],
            v1_job["inbox_id"],
            v1_job["message"],
            routing_policy,
        ),
    }
