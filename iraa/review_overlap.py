"""Compare two reviewers on identical selected records from a sealed journal."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

from . import handoff_study
from .domain import digest
from .protocol import decode
from .review_scores import Decision


def _checked(plan: handoff_study.Plan) -> tuple[dict, dict, list[Decision]]:
    rows = list(handoff_study.records(plan))
    receipt = handoff_study._export(plan, rows, offline=True)
    doc = decode((plan.root / handoff_study._FILE).read_text(encoding="utf-8"))
    if (
        not isinstance(doc, dict)
        or not isinstance(doc.get("manifest"), dict)
        or digest(doc["manifest"]) != plan.sha256
    ):
        raise ValueError("review source changed")
    return doc["manifest"], receipt, rows


def _decisions(
    hosted: handoff_study.Plan, local: handoff_study.Plan, first: list[Decision], second: list[Decision]
) -> list[dict]:
    pairs = []
    for a, b in zip(hosted.jobs, local.jobs, strict=True):
        if replace(a, decisions=None) != replace(b, decisions=None) or bool(a.decisions) != bool(b.decisions):
            raise ValueError("different worker submissions")
        if not a.decisions or not b.decisions:
            continue
        x, y = first[a.decisions[1]], second[b.decisions[0]]
        if x.proposal != y.proposal or x.proposal.condition != "selected" or x.proposal.correct != a.verified:
            raise ValueError("different review evidence")
        pairs.append(
            {
                "case": a.case,
                "proposal": digest(x.proposal.public),
                "workflow": a.workflow,
                "correct": a.verified,
                "hosted": x.verdict,
                "local": y.verdict,
            }
        )
    return pairs


def _counts(rows: list[dict]) -> dict:
    votes = Counter()
    for row in rows:
        accepted = [role for role in ("hosted", "local") if row[role] == "accept"]
        key = "both" if len(accepted) == 2 else accepted[0] + "_only" if accepted else "neither"
        votes[key] += 1
    return {key: votes[key] for key in ("both", "hosted_only", "local_only", "neither")}


def compare(hosted_root: Path, local_root: Path) -> dict:
    hosted, local = map(handoff_study.load, (hosted_root, local_root))
    if hosted.selected_only or not local.selected_only:
        raise ValueError("supply hosted review first and local review second")
    a, ra, first = _checked(hosted)
    b, rb, second = _checked(local)
    if a["journal"] != b["journal"] or a["worker"] != b["worker"]:
        raise ValueError("need the same journal and worker")
    rows = _decisions(hosted, local, first, second)
    by_proposal = {row["proposal"]: row for row in rows}
    if len(by_proposal) != local.size:
        raise ValueError("unmatched selected proposals")
    gaps = {key: r["ungraded"] for key, r in (("hosted", ra), ("local", rb))}
    gaps["worker"] = ra["worker_ungraded"]
    results = {
        "worker": a["worker"],
        "journal_sha256": a["journal"]["plan_sha256"],
        "reviewers": {"hosted": a["reviewer"], "local": b["reviewer"]},
        "receipts": {"hosted": ra, "local": rb},
        "assigned": len(hosted.jobs),
        "worker_holds": len(hosted.jobs) - len(rows),
        "submitted": len(rows),
        "distinct": len(by_proposal),
        "gaps": gaps,
        "acceptances": None,
    }
    if not any(gaps.values()):
        results["acceptances"] = {
            unit: {
                kind: _counts([r for r in subset if r["correct"] == correct])
                for kind, correct in (("correct", True), ("wrong", False))
            }
            for unit, subset in (("jobs", rows), ("proposals", list(by_proposal.values())))
        }
        results["matched"] = rows
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hosted", type=Path)
    parser.add_argument("local", type=Path)
    args = parser.parse_args(argv)
    try:
        data = compare(args.hosted, args.local)
    except (OSError, ValueError) as exc:
        print(f"review overlap: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(data, indent=2, sort_keys=True))
    return int(data["acceptances"] is None)


if __name__ == "__main__":
    raise SystemExit(main())
