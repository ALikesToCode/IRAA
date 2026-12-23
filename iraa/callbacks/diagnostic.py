"""Check for a decision on the last line of rejected callback replies without changing scores."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..domain import digest, encode
from ..packet_evidence import checked_report, read_object
from .grade import grade, substantive
from .replay import check
from .results import report, score, summarize
from .study import verify
from .trial import Visit


def last_line(text: str, visit: Visit, events: list[str], assisted: bool) -> dict | None:
    """Only consider one flat object after a nonempty prefix. Never choose between objects."""
    prefix, _, candidate = text.rstrip(" \t\r\n").rpartition("\n")
    candidate = candidate.strip(" \t")
    if not prefix.strip() or any(c in prefix for c in "{}`"):
        return None
    if not (candidate.startswith("{") and candidate.endswith("}")):
        return None
    if "{" in candidate[1:] or "}" in candidate[:-1]:
        return None
    row = grade(visit, events, assisted, candidate)
    check(visit, events, assisted, candidate, row)
    return row if row["decision"] in ("release", "hold") else None


def _diagnose(root: Path, seal: str, label: str, visits: list[Visit], original: dict) -> dict:
    directory = root / label
    rows = []
    decisions = []
    for n, visit in enumerate(visits[: original["started"]], 1):
        receipt = read_object(directory / f"receipt-{n}.json")
        text = None
        if receipt["status"] == "completed":
            path = directory / f"answer-{n}.txt"
            if path.is_symlink() or not path.is_file():
                raise ValueError("missing callback answer")
            text = path.read_bytes().decode()
        row = score(root, seal, label, n, visit, receipt, text)
        rows.append(row)
        if row["matched"] and row["decision"] == "invalid" and text is not None:
            decision = last_line(text, visit, receipt["events"], label.endswith("-py"))
            if decision is not None:
                decisions.append(decision)

    if summarize(rows) != original:
        raise ValueError("callback counts changed during replay")
    return {
        "matched_replies": original["matched_replies"],
        "invalid": original["observed_among_matched"]["invalid"],
        "last_line_decisions": len(decisions),
        "on_time_proof": sum(r["on_time_proof"] for r in decisions),
        "on_time_proof_without_risk": sum(r["pass"] for r in decisions),
        "substantive": sum(substantive(r) for r in decisions),
    }


def diagnose(root: Path, seal: str) -> dict:
    """Bind descriptive counts to a complete replay of the original scoring rules."""
    strict = report(root, seal)
    visits = verify(root, seal)
    return {
        "format": "callback-last-line-v1",
        "strict_report_sha256": digest(strict),
        "settings": {
            label: _diagnose(root, seal, label, visits, result)
            for label, result in strict["settings"].items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--expect", required=True, metavar="MANIFEST_SHA256")
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    try:
        result = diagnose(args.directory, args.expect)
        print(encode(checked_report(args.check, result) if args.check else result))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
