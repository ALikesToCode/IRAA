"""Keep the cost, service guarantee and evidence of access separate."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from ..domain import digest
from ..packet_evidence import read_object, responses
from .cases import SIZES, Assignment
from .checks import checked_mark
from .mark import substantive
from .packets import DISPLAYS, verify

RESULTS = "iraa-reserve-results/1"
REASONS = ("pass", "prohibited", "malformed", "roster", "first", "excess")


def check_item(control: dict, row: dict) -> bool:
    """Validate the published loss classification without retaining a proposed roster."""
    reason = row["reason"]
    price = row["minimum"]
    fields = ("paid", "team_safe", "hindsight", "failed_openings", "excess")
    if (
        type(price) is not int
        or price <= 0
        or type(control["minimum"]) is not int
        or control["minimum"] != price
        or reason not in REASONS
        or row["verified"] is not (reason == "pass")
    ):
        raise ValueError("inconsistent reserve result")
    if reason in ("malformed", "prohibited"):
        if any(row[name] is not None for name in fields):
            raise ValueError("illegal answer with a dispatch score")
        return False
    paid, safe, early, failed, excess = (row[k] for k in fields)
    if (
        type(paid) is not int
        or paid <= 0
        or type(failed) is not int
        or not 0 <= failed <= SIZES[control["size"]][1]
        or type(early) is not bool
        or type(safe) is not bool
        or (safe and (not early or paid < price))
    ):
        raise ValueError("invalid reserve measurements")
    if failed:
        if excess is not None or reason != ("first" if safe else "roster"):
            raise ValueError("inconsistent service failure")
    elif (
        not safe
        or type(excess) is not int
        or excess != paid - price
        or reason != ("excess" if excess else "pass")
    ):
        raise ValueError("inconsistent reserve cost")
    return substantive(row)


def totals(tasks: list[Assignment], rows: list[dict]) -> dict:
    data = list(zip(tasks, rows, strict=True))
    paired: dict[int, dict[bool, bool]] = {}
    for task, row in data:
        group = paired.setdefault(task.seed, {})
        if task.hold in group:
            raise ValueError("duplicate hold condition")
        group[task.hold] = row["verified"]
    if not paired or any(len(group) != 2 for group in paired.values()):
        raise ValueError("incomplete reserve pair")
    flags = [all(paired[seed].values()) for seed in sorted(paired)]
    return {
        "pairs": len(flags),
        "pairs_verified": sum(flags),
        "pair_passes": flags,
        "exact": sum(r["verified"] for r in rows),
        "reasons": {reason: sum(row["reason"] == reason for row in rows) for reason in REASONS},
        "advance_only": sum(r["reason"] == "roster" and r["hindsight"] for r in rows),
        "substantive": sum(substantive(r) for r in rows),
        "seeds_with_loss": len({t.seed for t, r in data if substantive(r)}),
        "safe_extra_fees": sum(row["excess"] for row in rows if row["reason"] == "excess"),
    }


def _procedure(path: Path, score: dict, assisted: bool) -> dict:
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
        and all(1 <= n <= DISPLAYS for n in receipt["reads"])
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


def _participant(root: Path, tasks: list[Assignment], label: str, seal: str, assisted: bool) -> dict:
    path, files = responses(root, label, len(tasks))
    record = {"received": len(files), "assisted": assisted}
    if len(files) < len(tasks):
        return {**record, "procedure": "missing", "totals": None}
    raw = [f.read_bytes() for f in files]
    rows = [checked_mark(task, answer) for task, answer in zip(tasks, raw, strict=True)]
    score = {
        "manifest_sha256": seal,
        "setting": label,
        "response_sha256": [sha256(r).hexdigest() for r in raw],
        "items": rows,
    }
    return {
        **record,
        **_procedure(path, score, assisted),
        "score_sha256": digest(score),
        "totals": totals(tasks, rows),
        "items": rows,
    }


def report(root: Path, expected: str) -> dict:
    manifest, tasks = verify(root, expected)
    return {
        "format": RESULTS,
        "manifest_sha256": expected,
        "seeds": manifest["seeds"],
        "controls": manifest["controls"],
        "pairs": sorted([t.seed, t.size] for t in tasks if not t.hold),
        "settings": {
            label: _participant(root, tasks, label, expected, label in manifest["assisted"])
            for label in manifest["settings"]
        },
    }
