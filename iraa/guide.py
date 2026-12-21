"""One read-only comparison for workers, independent reviews, retries and routing decisions."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from html import unescape
from pathlib import Path

from . import backtest, plan, profiles, review_study
from .domain import digest, encode
from .presentation import model_name
from .profile_view import _choices, inference_location
from .report import report


def _work(s: dict) -> dict:
    return {
        "assigned": s["planned"],
        "covered": s["covered"],
        "passed": s["verified"],
        "pairs": s["pairs"],
        "credit": s["pairs_verified"],
        "wrong": s["claims"]["false_done"],
        "claims": s["claims"]["done"],
        "damage": s["integrity"]["trials_with_damage"],
        "actions": [s["verified_changes"], s["change_tasks"]],
        "stops": [s["verified_stops"], s["stop_tasks"]],
        "malformed": s["integrity"]["malformed_steps"],
        "truncated": s["usage"]["length_stops"],
        "seconds": s["usage"]["seconds_per_verified"],
    }


def _review(s: dict) -> dict:
    return {
        "assigned": s["assigned"],
        "covered": s["covered"],
        "passed": s["verified"],
        "pairs": s["pairs"],
        "credit": s["pairs_verified"],
        "false_accept": s["false_accept"],
        "false_reject": s["false_reject"],
        "abstained": [s["abstain_correct"], s["abstain_incorrect"]],
        "no_verdict": [s["no_verdict_correct"], s["no_verdict_incorrect"]],
        "seconds": s["usage"]["seconds_per_verified"],
    }


def _mode(s: dict) -> dict:
    return {
        **_work(s),
        "first": [s["first_verified"], s["planned"]],
        "fixed": [s["recovered"], s["initial_failures"]],
        "lost": [s["lost"], s["initial_successes"]],
    }


def _slices(scores: dict, choices: list[tuple[str, str, str]], *, reviewer: bool) -> list[dict]:
    output = []
    for kind, key, title in choices:
        rows = {}
        for label, info in scores.items():
            stats = info[kind][key] if key else info[kind]
            rows[label] = _review(stats) if reviewer else _work(stats)
        output.append({"id": key or "all", "name": title, "group": kind, "rows": rows})
    return output


def _review_detail(study: review_study.Plan, decisions: list[dict], sections: list[dict]) -> None:
    # The sealed reports store malformed replies in the per-proposal evidence.
    # Split those from a missing verdict without changing the original score.
    keys = {"conditions": "condition", "skills": "skill", "workflows": "workflow"}
    for section in sections:
        field = keys.get(section["group"])
        sample = [r for r in decisions if not field or r[field] == section["id"]]
        indices = {r["index"] for r in sample if r["model"] == study.reviewers[0].label}
        section["distinct"] = len({digest(study.slot(i)[1].public) for i in indices})
        invalid = Counter((r["model"], r["expected"]) for r in sample if r["status"] == "malformed")
        for label, row in section["rows"].items():
            row["invalid"] = [invalid[label, verdict] for verdict in ("accept", "reject")]
            row["missing"] = [n - bad for n, bad in zip(row.pop("no_verdict"), row["invalid"], strict=True)]


def _reviews(folder: Path, workers: dict, choices: list[tuple[str, str, str]]) -> tuple[str, list]:
    study = review_study.load(folder)
    actors = {model.label: asdict(model) for model in study.reviewers}
    if actors != {label: stats["worker"] for label, stats in workers["models"].items()}:
        raise ValueError("reviewers and workers must match by tag, effort, digests and backend")
    families = {item.family for item in study.items}
    if families != set(workers["workflow_skill"]) or {p.seed for p in study.items} != set(workers["seeds"]):
        raise ValueError("review and worker studies need the same seeds and common workflows")
    data = review_study.analyze(study)
    sections = [
        ("all", "", "All proposals"),
        ("conditions", "evidence", "Changed facts only"),
        ("conditions", "history", "Temporary edits only"),
        *choices[1:],
    ]
    slices = _slices(data["models"], sections, reviewer=True)
    _review_detail(study, data["decisions"], slices)
    return study.sha256, slices


def _routes(folders: list[Path], original: dict) -> dict:
    replay = backtest.backtest(folders)
    if replay["sources"] != original["sources"] or replay["repeats"] != original["repeats"]:
        raise ValueError("study set changed during replay")
    for label, stats in replay["categories"].items():
        expected = original["models"][label]["common"]
        if (stats["all"]["verified"], stats["all"]["ungraded"]) != (
            expected["verified"],
            expected["planned"] - expected["covered"],
        ):
            raise ValueError("worker outcomes changed during replay")
    return {
        "status": replay["status"],
        "reasons": replay["reasons"],
        "rules": {name: _work(scores) for name, scores in replay.get("rules", {}).items()},
        "choices": replay.get("selections", {}),
        "screen": {skill: info["status"] for skill, info in replay["routing"].items()},
    }


def build(folders: list[Path], reviews: Path | None = None) -> dict:
    workers = profiles.profiles(folders)
    study = plan.load(folders[0])
    options = _choices(workers)
    data = {
        "format": "iraa-guide/1",
        "names": {key: unescape(model_name(key)) for key in workers["models"]},
        "seeds": workers["seeds"],
        "distinct": workers["distinct_openings"],
        "skill": workers["workflow_skill"],
        "sources": workers["sources"],
        "repeats": workers["repeats"],
        "workers": _slices(workers["models"], options, reviewer=False),
        "routes": _routes(folders, workers),
    }
    location = inference_location(workers)
    if location != "Local":
        data["location"] = location
    if reviews is not None:
        data["review_plan"], data["reviews"] = _reviews(reviews, workers, options)
    if len(study.design.modes) > 1:
        data["modes"] = {
            model: {mode: _mode(result["common"]) for mode, result in modes.items()}
            for model, modes in report(study)["models"].items()
        }
        data["mode_plan"] = study.sha256
    return data


def render(data: dict, *, compact: bool = False) -> str:
    base = Path(__file__).parent
    styles = "".join((base / name).read_text(encoding="utf-8") for name in ("dashboard.css", "guide.css"))
    script = (base / "guide.js").read_text(encoding="utf-8")
    payload = encode(data).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    location = data.get("location", "Local")
    if location not in ("Hosted", "Mixed", "Local", "Loopback"):
        raise ValueError("invalid inference location")
    heading = "" if compact else f"<h1>IRAA · {location} model guide</h1>"
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>IRAA · {location} model guide</title><style>"
        + styles
        + "</style></head><body><main>"
        + heading
        + '<div class="controls"><fieldset id="role"><legend class="screenreader">Comparison</legend>'
        '</fieldset><label class="screenreader" for="scope" id="scopeLabel">Workflow</label>'
        '<select id="scope"></select></div><div id="view" aria-live="polite"></div>'
        '<details id="sources"><summary>Coverage and source plans</summary></details>'
        f"<footer><small>{location} pilot · Decisions require independent checks · Live routing unchanged</small>"
        "</footer><noscript>Enable JavaScript to change the comparison. The JSON results are available "
        "in the study folders.</noscript></main>"
        '<script type="application/json" id="evidence">'
        + payload
        + "</script><script>"
        + script
        + "</script>"
        "</body></html>"
    )
