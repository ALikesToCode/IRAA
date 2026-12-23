"""Recover missed pairs from scored replies without disclosing the replies."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from . import booking_packets, booking_scores, release_results, showcase_packets
from .domain import digest, encode
from .packet_evidence import attestation, checked_report, read_object, replay, responses, validate_settings

FORMAT = "iraa-pair-results/1"
REPORTS = ("RELEASE_RESULTS.json", "SHOWCASE_RESULTS.json", "BOOKING_RESULTS.json")


def _misses(expected: dict, evidence: dict, rows: list[dict]) -> list[str] | None:
    # Tied scores and even identical lists of mistakes can come from different replies.
    # Bind the replay to the recorded score and procedure before publishing any pair.
    if any(k not in expected or encode(expected[k]) != encode(v) for k, v in evidence.items()):
        raise ValueError("replay differs from recorded evidence")
    if evidence["procedure"] == "missing":
        if rows or expected.get("totals") is not None or "score_sha256" in expected:
            raise ValueError("unexpected result for incomplete packet")
        return None
    sizes = Counter(r["workflow"] for r in rows)
    failed = {r["workflow"] for r in rows if not r["verified"]}
    totals = expected["totals"]
    if (
        set(sizes.values()) != {2}
        or totals["assigned"] != len(rows)
        or totals["pairs"] != len(sizes)
        or totals["pairs_verified"] != len(sizes) - len(failed)
    ):
        raise ValueError("pair coverage or count differs from report")
    return sorted(failed)


def _booking_misses(
    folder: Path, label: str, pages: list[list[booking_scores.Assignment]], seal: str, expected: dict
) -> list[str] | None:
    proof, paths = responses(folder, label, len(pages))
    if len(paths) != len(pages):
        return _misses(expected, {"received": len(paths), "procedure": "missing"}, [])
    answers = [read_object(p) for p in paths]
    rows = [
        row for page, reply in zip(pages, answers, strict=True) for row in booking_scores.grade(page, reply)
    ]
    score = {
        "manifest_sha256": seal,
        "participant_label": label,
        "response_sha256": [digest(reply) for reply in answers],
        "items": rows,
    }
    evidence = {
        "received": len(paths),
        "score_sha256": digest(score),
        **attestation(proof, score, max_reads=booking_packets.DISPLAYS),
        **booking_scores.breakdown(rows),
    }
    return _misses(expected, evidence, rows)


def _release_misses(folder: Path, label: str, packets: dict, seeds: list[int]) -> dict:
    missed = {}
    for role in release_results.ROLES:
        for seed, packet in zip(seeds, packets[role]["packets"], strict=True):
            path = release_results._folder(folder, seed, role)
            evidence, rows = release_results._attempt(path, label, seed, role)
            missed[path.name] = _misses(packet, evidence, rows)
    return missed


def analyze(reports: Path, release: Path, research: Path, bookings: Path) -> dict:
    """Replay the three studies that lack a per-sample list of successful pairs."""
    if any(p.is_symlink() or not p.is_dir() for p in (reports, release, research, bookings)):
        raise ValueError("expected regular study and report folders")
    sources = {name: read_object(reports / name) for name in REPORTS}
    desk, events, ledger = (sources[name] for name in REPORTS)
    plan = read_object(release / "study.json")
    if not isinstance(plan.get("settings"), list) or not isinstance(plan.get("seeds"), list):
        raise TypeError("expected release settings and seeds")
    labels, seeds = tuple(plan["settings"]), plan["seeds"]
    design = release_results.Design(labels, tuple(seeds))
    if (
        digest(plan) != desk["study_sha256"]
        or encode(plan) != encode(release_results._control(design))
        or seeds != desk["seeds"]
    ):
        raise ValueError("unexpected release study")
    validate_settings(labels, showcase_packets.NAMES)
    notices, _ = showcase_packets.verify(research)
    seal = ledger["manifest_sha256"]
    booking, pages = booking_packets.verify(bookings, seal)
    if (
        digest(notices) != events["manifest_sha256"]
        or events["seeds"] != notices["seeds"]
        or ledger["seeds"] != booking["seeds"]
        or booking["settings"] != list(labels)
        or any(set(s["settings"]) != set(labels) for s in sources.values())
    ):
        raise ValueError("different study settings, manifests or samples")
    settings = {}
    for label in labels:
        evidence, score = replay(research, label, showcase_packets.score, max_reads=2)
        settings[label] = {
            **_release_misses(release, label, desk["settings"][label], seeds),
            "research": _misses(events["settings"][label], evidence, [] if score is None else score["items"]),
            "bookings": _booking_misses(bookings, label, pages, seal, ledger["settings"][label]),
        }
    return {
        "format": FORMAT,
        "sources": {name: digest(data) for name, data in sources.items()},
        "settings": settings,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("docs"))
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--research", type=Path, required=True)
    parser.add_argument("--bookings", type=Path, required=True)
    parser.add_argument("--check", type=Path, help="compare with a saved report byte for byte")
    args = parser.parse_args(argv)
    try:
        report = analyze(args.reports, args.release, args.research, args.bookings)
        if args.check is not None:
            report = checked_report(args.check, report)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    print(encode(report))


if __name__ == "__main__":
    main()
