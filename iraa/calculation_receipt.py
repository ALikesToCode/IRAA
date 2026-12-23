"""Bind declared calculator access and usage to the answers actually scored."""

from __future__ import annotations

from pathlib import Path

from .packet_evidence import read_object


def procedure(path: Path, score: dict, *, assisted: bool, max_reads: int) -> dict:
    if (
        type(max_reads) is not int
        or max_reads < 1
        or not score["items"]
        or len(score["items"]) != len(score["response_sha256"])
    ):
        raise ValueError("expected a display limit and one digest per reply")
    if not path.exists() and not path.is_symlink():
        return {"procedure": "unrecorded"}
    receipt = read_object(path)
    binding = ("setting", "manifest_sha256", "response_sha256")
    metrics = ("reads", "calculations", "other_tools", "elapsed_ms", "outputs")
    if set(receipt) != {*binding, *metrics, "identity_confirmed"} or any(
        receipt[k] != score[k] for k in binding
    ):
        raise ValueError("measurement for different work")
    if type(receipt["identity_confirmed"]) is not bool:
        raise ValueError("expected an identity check")
    for name in metrics:
        values = receipt[name]
        if (
            not isinstance(values, list)
            or len(values) != len(score["items"])
            or any(type(n) is not int or n < 0 for n in values)
        ):
            raise ValueError(f"invalid measurement field {name}")
    matched = (
        receipt["identity_confirmed"]
        and all(1 <= n <= max_reads for n in receipt["reads"])
        and not any(receipt["other_tools"])
        and (assisted or not any(receipt["calculations"]))
    )
    return {
        "procedure": "matched" if matched else "departure",
        "identity_confirmed": receipt["identity_confirmed"],
        "reads": receipt["reads"],
        "calculations": receipt["calculations"],
        "other_tools": receipt["other_tools"],
        "elapsed_ms": sum(receipt["elapsed_ms"]),
        "output_tokens": sum(receipt["outputs"]),
    }
