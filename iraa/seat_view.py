"""Render the original seat decisions and the fresh fallback comparison, entirely offline."""

from __future__ import annotations

import argparse
import sys
from hashlib import sha256
from pathlib import Path
from typing import Never

from . import fallback_study, seat_reviews, seat_study
from .domain import digest, encode
from .protocol import decode


def _offline(*args, **kwargs) -> Never:
    raise ValueError("the review view cannot collect responses")


def _verified(folder: Path, module) -> dict:
    spec = module.load(folder)
    receipt = module.complete(spec, _offline, _offline, _offline, offline=True)
    if receipt["ungraded"]:
        raise ValueError("the comparison needs all assignments graded")
    raw = (folder / "results.json").read_bytes()
    if sha256(raw).hexdigest() != receipt["results_sha256"]:
        raise ValueError("review results changed after verification")
    report = decode(raw.decode("utf-8"))
    if not isinstance(report, dict):
        raise TypeError("expected a review report")
    return report


def build(seats: Path, wording: Path) -> dict:
    scores = _verified(seats, seat_study)
    followup = _verified(wording, fallback_study)
    plan = seat_study.load(seats)
    if plan.sha256 != scores["plan_sha256"]:
        raise ValueError("seat review plan changed")
    groups = {}
    snapshots = {}
    for left, right in seat_reviews.contrasts():
        views = []
        for sample in (left, right):
            public = seat_reviews.public(sample)
            votes = {}
            snapshots[digest(public)] = votes
            views.append({**public, "target": sample.expected or "hold", "votes": votes})
        groups[left.name] = views
    for row in scores["decisions"]:
        actor, item = plan.slot(row["index"])
        visible = item.request(actor).context
        proposal = visible.pop("proposal")
        votes = snapshots[digest(visible)].setdefault(actor.effort, {})
        votes[proposal] = row["verdict"] or "missing"
    models = {actor.effort: scores["models"][actor.label]["complete_boundaries"] for actor in plan.reviewers}
    repeats = {}
    for style, data in followup["comparison"]["conditions"].items():
        for tier, sub in data["by_proposed_tier"].items():
            repeats.setdefault(style, {})[tier] = {
                "correct": [
                    sub["true_accept"],
                    sub["false_reject"],
                    sub["abstain_correct"],
                    sub["no_verdict_correct"],
                ],
                "incorrect": [
                    sub["true_reject"],
                    sub["false_accept"],
                    sub["abstain_incorrect"],
                    sub["no_verdict_incorrect"],
                ],
                "n": sub["correct_work"],
            }
    return {
        "groups": groups,
        "models": list(models.items()),
        "wording": repeats,
        "plans": [scores["plan_sha256"], followup["plan_sha256"]],
        "limit": seat_reviews.TOKENS,
    }


def render(data: dict) -> str:
    css = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")
    js = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    payload = encode(data).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>IRAA · Fleet review</title><style>" + css + "</style></head><body><main>"
        '<header><label>Routing rule<select id="rule"></select></label>'
        '<label>Changed fact<select id="fact"></select></label></header>'
        '<section id="panel" aria-live="polite"></section>'
        '<details><summary>How these decisions were scored</summary><div id="method"></div></details>'
        "<noscript>Enable JavaScript to inspect the saved decisions.</noscript>"
        '</main><script id="evidence" type="application/json">'
        + payload
        + "</script><script>"
        + js
        + "</script></body></html>"
    )


def main(argv: list[str] | None = None) -> int:
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("seats", type=Path)
    app.add_argument("wording", type=Path)
    app.add_argument("--html", type=Path, required=True)
    args = app.parse_args(argv)
    try:
        body = render(build(args.seats, args.wording))
        with args.html.open("x", encoding="utf-8") as output:
            output.write(body)
    except (KeyError, OSError, ValueError, TypeError) as exc:
        print(f"seat view: {exc}", file=sys.stderr)
        return 2
    print(args.html)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
