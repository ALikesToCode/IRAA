"""Compare recorded recommendations without publishing any prompts or replies."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import showcase_packets as packets
from .domain import digest, encode
from .packet_evidence import replay, validate_settings
from .showcases import CHANGES


def _participant(folder: Path, label: str, expected: str, count: int) -> dict:
    evidence, score = replay(folder, label, packets.score, max_reads=2)
    if score is not None and score["manifest_sha256"] != expected:
        raise ValueError("showcase changed during replay")
    assigned = len(CHANGES) * count
    totals = evidence.get("totals")
    if totals is not None and totals["pairs"] != assigned:
        raise ValueError("incorrect pair count")
    strict = evidence["procedure"] == "matched"
    passes = misses = None
    if totals is not None and strict and count >= 3:
        credits = totals["credit_by_change"]
        passes = [k for k in CHANGES if credits[k] == count]
        misses = [k for k in CHANGES if count - credits[k] >= 2]
    return {
        **evidence,
        "assigned_pairs": assigned,
        "graded_pairs": assigned if score is not None else 0,
        "totals": totals,
        "strict": strict,
        "repeated_pass": passes,
        "repeated_miss": misses,
    }


def analyze(folder: Path, settings: tuple[str, ...], expected: str) -> dict:
    validate_settings(settings, packets.NAMES)
    manifest, _ = packets.verify(folder)
    if digest(manifest) != expected:
        raise ValueError("unexpected showcase manifest digest")
    seeds = manifest["seeds"]
    rows = {name: _participant(folder, name, expected, len(seeds)) for name in settings}
    return {
        "format": "iraa-showcase-results/1",
        "manifest_sha256": expected,
        "seeds": seeds,
        "settings": rows,
        "all_matched": all(row["strict"] for row in rows.values()),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--setting", action="append", required=True)
    parser.add_argument("--expect", required=True, help="manifest digest recorded before collection")
    parser.add_argument("--check", type=Path, help="require identical bytes in this existing report")
    args = parser.parse_args(argv)
    try:
        report = analyze(args.folder, tuple(args.setting), args.expect)
        body = encode(report)
        if args.check is not None:
            check = args.check
            if check.is_symlink() or not check.is_file() or check.read_bytes() != (body + "\n").encode():
                raise ValueError("missing or changed research results")
            body = encode({"verified": True, "report_sha256": digest(report)})
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(body)


if __name__ == "__main__":
    main()
