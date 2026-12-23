"""Count delivered replies, retries and interruptions using two public reports."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

from .domain import digest, encode
from .packet_evidence import checked_report, read_object, validate_settings


def _count(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative count")
    return value


def _cost(usage: dict, name: str) -> int | None:
    missing = _count(usage[name + "_missing"])
    total = usage[name]
    if missing > usage["attempts"] or (total is None) != bool(missing):
        raise ValueError("usage disagrees with missing measurements")
    if not usage["attempts"] and total != 0:
        raise ValueError("usage without attempts")
    return None if missing else _count(total)


def _stops(row: dict, assigned: int) -> tuple[set[int], set[int], set[int]]:
    absent = row["unobserved"]
    stops = row["interruptions"]
    if not isinstance(absent, list) or not isinstance(stops, list):
        raise TypeError("expected lists of unobserved assignments and interruptions")
    unseen = {_count(n) for n in absent}
    if len(unseen) != len(absent) or any(not 1 <= n <= assigned for n in unseen):
        raise ValueError("invalid unobserved assignment")
    retried: set[int] = set()
    ended: set[int] = set()
    for stop in stops:
        n = _count(stop["ordinal"])
        if not 1 <= n <= assigned or n in unseen or n in ended:
            raise ValueError("invalid or already closed assignment")
        if type(stop["retried"]) is not bool or type(stop["accessed"]) is not bool:
            raise ValueError("expected retry and access flags")
        if stop["reason"] not in ("provider", "output_limit", "deadline"):
            raise ValueError("unknown interruption")
        if stop["retried"]:
            if n in retried or stop["accessed"] or stop["reason"] != "provider":
                raise ValueError("invalid retry")
            retried.add(n)
        else:
            ended.add(n)
    return unseen, retried, ended


def _setting(score: dict, row: dict) -> dict:
    assigned = _count(row["assigned"])
    unseen, retries, ended = _stops(row, assigned)
    answered, stopped = row["answered"], row["stopped"]
    received = _count(score["received"])
    if (
        not assigned
        or received + len(unseen) + len(ended) != assigned
        or received != _count(answered["attempts"])
        or len(row["interruptions"]) != _count(stopped["attempts"])
        or score["procedure"] not in ("matched", "missing", "departure", "unrecorded")
        or score["procedure"] != row["procedure"]
        or (received < assigned) != (score["procedure"] == "missing")
    ):
        raise ValueError("attempts disagree with assigned work or results")

    # A second stop on the same document spends the retry without delivering a reply.
    recovered = len(retries - ended)
    result = {
        "procedure": score["procedure"],
        "assigned": assigned,
        "unobserved": len(unseen),
        "first_replies": received - recovered,
        "retry_replies": recovered,
        "no_reply": len(ended),
        "attempts": received + stopped["attempts"],
        "interruptions": dict(Counter(stop["reason"] for stop in row["interruptions"])),
        "after_access": sum(stop["accessed"] for stop in row["interruptions"]),
    }
    for field in ("elapsed_ms", "outputs"):
        used, lost = _cost(answered, field), _cost(stopped, field)
        result[field] = None if used is None or lost is None else used + lost
    return result


def delivery(study: dict, audit: dict) -> dict:
    """Reconcile a packet study with its attempt audit without deriving quality scores."""
    if (
        audit["format"] != "iraa-attempt-coverage/1"
        or not re.fullmatch(r"iraa-[a-z-]+-results/1", study["format"])
        or not re.fullmatch(r"[a-f0-9]{64}", audit["manifest_sha256"])
        or not re.fullmatch(r"[a-f0-9]{64}", audit["attempts_sha256"])
        or audit["manifest_sha256"] != study["manifest_sha256"]
        or audit["report_sha256"] != digest(study)
        or audit["settings"].keys() != study["settings"].keys()
    ):
        raise ValueError("expected matching results and attempt coverage")
    validate_settings(tuple(study["settings"]), ())
    return {
        "format": "iraa-delivery/1",
        "study": study["format"],
        "report_sha256": audit["report_sha256"],
        "coverage_sha256": digest(audit),
        "settings": {
            label: _setting(score, audit["settings"][label]) for label, score in study["settings"].items()
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("coverage", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        result = delivery(read_object(args.results), read_object(args.coverage))
        print(encode(checked_report(args.check, result) if args.check else result))
    except (KeyError, ValueError, TypeError, AttributeError, OSError) as exc:
        parser.error(f"could not reconcile replies: {exc}")


if __name__ == "__main__":
    main()
