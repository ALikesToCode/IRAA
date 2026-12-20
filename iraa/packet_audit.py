"""Check a hosted packet study against the original fleet documents and recorded participant scores."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from . import deck_scores, deck_study, field_packets, packets, shift_packets
from .domain import digest, encode
from .protocol import decode


def _read(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular file at {path}")
    data = decode(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("expected a JSON object")
    return data


def _commas(item: packets.Item) -> packets.Item:
    (goal,) = item.case.alternatives
    if not item.case.workflow.startswith("shift-") or {w.key for w in goal} != {"trace", "balances"}:
        raise ValueError("comma sensitivity requires shift plans")
    alternate = tuple(replace(w, value=",".join(w.value)) if w.key == "trace" else w for w in goal)
    if alternate == goal:
        raise ValueError("missing planned trace")
    return replace(item, case=replace(item.case, alternatives=(goal, alternate)))


def _sensitivity(docs: list[deck_scores.Document], answers: list[dict], strict: list[dict]) -> dict:
    rows = []
    for doc, reply in zip(docs, answers, strict=True):
        rows.extend(packets._evaluate([_commas(i) for i in doc.items], reply, "worker"))
    changed = []
    for a, b in zip(strict, rows, strict=True):
        if a["case"] != b["case"] or (a["verified"] and not b["verified"]):
            raise ValueError("shift correspondence changed")
        if b["verified"] and not a["verified"]:
            changed.append(b["case"])
    return {"additional_passes": changed, "totals": packets._totals(rows, "worker")}


def _fleet(docs: list[deck_scores.Document], root: Path, folder: Path) -> dict:
    saved = _read(folder / "score.json")
    files = [folder / f"response-{doc.number}.json" for doc in docs]
    answers = [_read(path) for path in files]
    kind = docs[0].name.split("-")[0]
    scorer = {"field": field_packets, "short": packets, "shift": shift_packets}[kind]
    replay = scorer.score(root, files, saved["participant_label"])
    if encode(saved) != encode(replay) or replay["response_sha256"] != [digest(a) for a in answers]:
        raise ValueError("fleet answers or grades changed")
    result = {
        "participant": replay["participant_label"],
        "score_sha256": digest(replay),
        "strict": replay["totals"],
    }
    if docs[0].name == "shift-plan":
        result["allow_commas"] = _sensitivity(docs, answers, replay["items"])
    return result


def _hosted(plan: deck_study.Plan, label: str, score: dict) -> dict:
    result = {
        "participant": label,
        "strict": score["totals"],
        "usage": score["usage"],
        "coverage": score["coverage"],
    }
    if score["totals"] is None:
        return result
    calls = sorted(score["calls"], key=lambda c: c["document"])
    strict = [row for c in calls for row in c["rows"]]
    result["misses"] = [row["case"] for row in strict if not row["verified"]]
    if plan.name != "shift-plan" or not all(c["status"] == "finished" for c in calls):
        return result
    answers = []
    for call in calls:
        turn = deck_study._read(plan, call["index"])
        if not turn.output:
            raise ValueError("missing graded shift plan")
        reply = decode(turn.output.text)
        if not isinstance(reply, dict):
            raise TypeError("expected a shift answer object")
        answers.append(reply)
    result["allow_commas"] = _sensitivity(plan.documents, answers, strict)
    return result


def audit(study: Path, original: Path, participants: list[Path]) -> dict:
    plan = deck_study.load(study)
    receipt = deck_study.complete(plan, _offline, _offline, _offline, offline=True)
    manifest, docs = deck_scores.documents(plan.name)
    if encode(_read(original / "manifest.json")) != encode(manifest):
        raise ValueError("different packet manifest")
    for doc in docs:
        if encode(_read(original / f"packet-{doc.number}.json")) != encode(doc.public):
            raise ValueError("different participant document")
    scores = _read(study / "results.json")["models"]
    fleet = [_fleet(docs, original, folder) for folder in participants]
    if not fleet or len({f["participant"] for f in fleet}) != len(fleet):
        raise ValueError("need distinct fleet participants")
    return {
        "format": "iraa-packet-audit/1",
        "name": plan.name,
        "documents": manifest["files"],
        "receipt": receipt,
        "fleet": fleet,
        "hosted": [_hosted(plan, label, score) for label, score in scores.items()],
    }


def _offline(*args, **kwargs):
    raise RuntimeError("offline packet audit attempted collection")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("original", type=Path)
    parser.add_argument("participant", type=Path, nargs="*")
    args = parser.parse_args(argv)
    try:
        result = audit(args.study, args.original, args.participant or [args.original])
    except (KeyError, ValueError, TypeError, OSError) as exc:
        print(f"packet audit: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(bool(result["receipt"]["ungraded"]))


if __name__ == "__main__":
    raise SystemExit(main())
