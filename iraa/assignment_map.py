"""Build an offline task guide from matched workers and choices made on other seeds."""

from __future__ import annotations

import argparse
import sys
from html import unescape
from pathlib import Path

from . import recurring
from .domain import encode
from .fieldwork import CATALOG
from .journal_map import TASKS
from .presentation import model_name
from .profiles import Sample
from .protocol import EFFORTS
from .results import summarize


def _numbers(rows: Sample, assigned: int) -> dict:
    stats = summarize(rows)
    claims = stats["claims"]
    usage = stats["usage"]
    if stats["covered"] != stats["planned"]:
        return {"covered": stats["covered"], "assigned": assigned}
    return {
        "assigned": assigned,
        "covered": stats["covered"],
        "held": assigned - stats["planned"],
        "passed": stats["pairs_verified"],
        "verified": stats["verified"],
        "false": claims["false_done"],
        "done": claims["done"],
        "damage": stats["integrity"]["trials_with_damage"],
        "malformed": stats["integrity"]["malformed_steps"],
        "length": usage["length_stops"],
        "tokens": usage["input_tokens"] + usage["output_tokens"],
        "calls": usage["calls"],
        "seconds": round(usage["elapsed_ms"] / 1000, 1),
    }


def _entry(rows: recurring.Groups, folds: dict, job: str) -> dict:
    def include(row):
        return not job or row.record.trial.case.workflow == job

    samples = {label: [r for r in group if include(r)] for label, group in rows.items()}
    assigned = len(next(iter(samples.values())))
    workers = {label: _numbers(group, assigned) for label, group in samples.items()}
    picks: recurring.Groups = {}
    choices = {}
    for label, group in samples.items():
        for row in group:
            case = row.record.trial.case
            seed = str(case.seed)
            if seed not in folds:
                continue
            choice = folds[seed]["workflows"][case.workflow]["choices"]
            if job:
                choices[seed] = choice
            for rule, selected in choice.items():
                picks.setdefault(rule, [])
                if selected == label:
                    picks[rule].append(row)
    return {
        "workers": workers,
        "rules": {key: _numbers(group, assigned) for key, group in picks.items()},
        "choices": choices,
    }


def cohort(folders: list[Path], limit: int | None = None) -> dict:
    rows, sources, repeats = recurring.load_samples(folders, limit)
    analysis = recurring.analyze(rows)
    actors = [samples[0].record.trial.worker for samples in rows.values()]
    actors.sort(key=lambda a: (a.name, EFFORTS.index(a.effort)))
    labels = {}
    for actor in actors:
        base = "Luna" if actor.name == "gpt-6-luna" else unescape(model_name(actor.label))
        labels[actor.label] = [base, actor.effort]
    families = {r.record.trial.case.workflow for r in next(iter(rows.values()))}
    kind = "Longer jobs" if families.issubset(CATALOG) else "Short jobs"
    models = {pair[0] for pair in labels.values()}
    provider = "Local models" if actors[0].backend.startswith("ollama/") else actors[0].backend
    name = next(iter(models)) if len(models) == 1 else provider
    cap = analysis["limits"]["per_call"]
    menu = {
        "": ("All jobs", "A job can require a change or a justified stop. Each pair tests both versions.")
    }
    menu.update({f: TASKS.get(f, (f, "")) for f in sorted(families)})
    return {
        "name": f"{kind} · {name} · {cap:,} per call",
        "backend": actors[0].backend,
        "labels": list(labels.items()),
        "seeds": analysis["seeds"],
        "limits": analysis["limits"],
        "jobs": menu,
        "scores": {job: _entry(rows, analysis.get("folds", {}), job) for job in menu},
        "sources": sources,
        "repeats": repeats,
        "observations": analysis["observations"],
    }


def render(groups: list[dict]) -> str:
    if not groups:
        raise ValueError("include at least one cohort")
    root = Path(__file__).parent
    style = (root / "assignment_map.css").read_text(encoding="utf-8")
    script = (root / "assignment_map.js").read_text(encoding="utf-8")
    payload = encode(groups).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>IRAA · Job guide</title><style>" + style + "</style></head><body><main>"
        '<header><label>Sample<select id="cohort"></select></label>'
        '<label>Job<select id="job"></select></label></header>'
        '<section id="results" aria-live="polite"></section>'
        '<details><summary>Study design and evidence</summary><div id="source"></div></details>'
        "<noscript>Use the study results JSON files if JavaScript is unavailable.</noscript>"
        '</main><script id="data" type="application/json">'
        + payload
        + "</script><script>"
        + script
        + "</script></body></html>"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", type=Path, nargs="+", action="append", default=[])
    parser.add_argument("--budget", metavar="LIMIT_OR_PATH", nargs="+", action="append", default=[])
    parser.add_argument("--html", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        groups = [cohort(paths) for paths in args.group]
        for limit, *paths in args.budget:
            if limit not in {"1024", "2048", "4096"} or not paths:
                raise ValueError("supply 1024, 2048 or 4096 followed by at least one allowance study")
            groups.append(cohort([Path(p) for p in paths], int(limit)))
        body = render(groups)
        with args.html.open("x", encoding="utf-8") as stream:
            stream.write(body)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        print(f"job guide: {exc}", file=sys.stderr)
        return 2
    print(args.html)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
