"""Read paired responses and bind operator measurements to the replies being scored."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from .domain import digest, encode
from .protocol import decode

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+_@-]{0,79}")


def validate_settings(labels: tuple[str, ...], reserved: tuple[str, ...]) -> None:
    if not labels or any(
        not isinstance(name, str) or not _NAME.fullmatch(name) or name.lower() in (*reserved, "manifest.json")
        for name in labels
    ):
        raise ValueError("supply public setting labels, using only letters, numbers and .+_@-")
    if len({name.lower() for name in labels}) != len(labels):
        raise ValueError("settings must be distinct")


def read_object(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected regular file at {path.name}")
    data = decode(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"expected JSON object at {path.name}")
    return data


def checked_report(path: Path, report: dict) -> dict:
    """Verify canonical bytes, including the trailing newline, without rewriting the original."""
    if path.is_symlink() or not path.is_file() or path.read_bytes() != (encode(report) + "\n").encode():
        raise ValueError(f"missing or changed results at {path.name}")
    return {"verified": True, "report_sha256": digest(report)}


def attestation(path: Path, score: dict, *, max_reads: int) -> dict:
    # These are operator declarations tied to parsed replies. They cannot authenticate a provider.
    if type(max_reads) is not int or max_reads < 1:
        raise ValueError("expected positive file display limit")
    count = len(score["response_sha256"])
    if not count:
        raise ValueError("expected recorded responses")
    if not path.exists() and not path.is_symlink():
        return {"procedure": "unrecorded"}
    data = read_object(path)
    expected = {
        "manifest_sha256",
        "response_sha256",
        "setting",
        "reads",
        "elapsed_ms",
        "outputs",
        "identity_confirmed",
        "other_tools",
    }
    if set(data) != expected or data["setting"] != score["participant_label"]:
        raise ValueError("invalid setting or receipt fields")
    if any(data[k] != score[k] for k in ("manifest_sha256", "response_sha256")):
        raise ValueError("receipt refers to different work")
    if type(data["identity_confirmed"]) is not bool:
        raise ValueError("expected an identity check")
    for key in ("reads", "elapsed_ms", "outputs", "other_tools"):
        values = data[key]
        if (
            not isinstance(values, list)
            or len(values) != count
            or not all(type(v) is int and v >= 0 for v in values)
        ):
            raise ValueError(f"invalid receipt field {key}")
    return {
        "procedure": "matched"
        if all(1 <= n <= max_reads for n in data["reads"])
        and not any(data["other_tools"])
        and data["identity_confirmed"]
        else "departure",
        "identity_confirmed": data["identity_confirmed"],
        "other_tools": data["other_tools"],
        "reads": data["reads"],
        "elapsed_ms": sum(data["elapsed_ms"]),
        "output_tokens": sum(data["outputs"]),
    }


def responses(folder: Path, label: str, count: int) -> tuple[Path, list[Path]]:
    """Reject aliases and orphan measurements before reading any participant data."""
    if type(count) is not int or count < 1:
        raise ValueError("expected positive file count")
    validate_settings((label,), ())
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("expected regular packet folder")
    source = folder / label
    if source.is_symlink() or (source.exists() and not source.is_dir()):
        raise ValueError("expected regular participant directory")
    paths = [source / f"answer-{i}.json" for i in range(1, count + 1)]
    if any(p.is_symlink() or (p.exists() and not p.is_file()) for p in paths):
        raise ValueError("response must be a regular file")
    proof = source / "measurement.json"
    found = [p for p in paths if p.is_file()]
    if len(found) < count and (proof.exists() or proof.is_symlink()):
        raise ValueError("measurement without all responses")
    return proof, found


def replay(
    folder: Path,
    label: str,
    score: Callable[[Path, list[Path], str], dict],
    *,
    max_reads: int,
) -> tuple[dict, dict | None]:
    """Withhold incomplete packets and keep procedure evidence separate from score details."""
    proof, paths = responses(folder, label, 2)
    received = len(paths)
    if received < 2:
        return {"received": received, "procedure": "missing"}, None
    scored = score(folder, paths, label)
    result = {
        "received": received,
        "score_sha256": digest(scored),
        "totals": scored["totals"],
        **attestation(proof, scored, max_reads=max_reads),
    }
    return result, scored
