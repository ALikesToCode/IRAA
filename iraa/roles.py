"""Compare matched worker and reviewer roles within each inference backend."""

from __future__ import annotations

import base64
from dataclasses import asdict
from hashlib import sha256
from html import escape, unescape
from pathlib import Path

from . import guide, plan, profiles, review_study
from .domain import digest, encode
from .presentation import model_name
from .profile_view import _choices


def _pair_group(folders: list[Path], workers: dict) -> tuple[review_study.Plan, list[str], str]:
    if len(folders) < 2:
        raise ValueError("give the review folder followed by its worker studies")
    review = review_study.load(folders[0])
    labels = set()
    for path in folders[1:]:
        design = plan.load(path).design
        if design.repeats != 1:
            raise ValueError("each role needs one observation per item")
        labels.update(actor.label for actor in design.workers)
    actors = {actor.label: asdict(actor) for actor in review.reviewers}
    if actors != {label: workers["models"][label]["worker"] for label in labels}:
        raise ValueError("worker and reviewer identities must match within each group")
    backends = {model.backend for model in review.reviewers}
    if len(backends) != 1:
        raise ValueError("separate inference backends into groups")
    expected = {(family, seed) for family in workers["workflow_skill"] for seed in workers["seeds"]}
    if {(p.family, p.seed) for p in review.items} != expected:
        raise ValueError("worker and review samples differ")
    return review, list(actors), backends.pop()


def _metrics(stats: dict, review: bool) -> dict:
    row = guide._review(stats) if review else guide._work(stats)
    usage = stats["usage"]
    return {
        **row,
        "truncated": usage["length_stops"],
        "tokens": usage["input_tokens"] + usage["output_tokens"],
        "calls": usage["calls"],
    }


def _section(kind: str, key: str, title: str, workers: dict, reviews: dict, labels: list[str]) -> dict:
    group = "all" if kind == "common" else kind
    rows = []
    for label in labels:
        work = workers["models"][label][kind]
        judge = reviews[label][group]
        rows.append(
            {
                "label": label,
                "work": _metrics(work[key] if key else work, False),
                "review": _metrics(judge[key] if key else judge, True),
            }
        )
    return {"id": key or "all", "name": title, "kind": kind, "rows": rows}


def _distinct(workers: dict, study: review_study.Plan) -> dict:
    openings = workers["distinct_openings"]
    facts = {p.family: set() for p in study.items}
    for p in study.items:
        facts[p.family].add(digest(p.public))
    result = {}
    for kind, key, _ in _choices(workers):
        selected = [
            family
            for family, skill in workers["workflow_skill"].items()
            if not key or (family if kind == "workflows" else skill) == key
        ]
        result[key or "all"] = [
            sum(openings[k] for k in selected),
            len(set().union(*(facts[k] for k in selected))),
        ]
    return result


def build(groups: list[list[Path]]) -> dict:
    if not groups or any(len(group) < 2 for group in groups):
        raise ValueError("each group needs one review study and at least one worker study")
    workers = profiles.profiles([path for group in groups for path in group[1:]])
    seen = set()
    cohorts = []
    distinct = {}
    proposals = None
    for folders in groups:
        review, labels, backend = _pair_group(folders, workers)
        if seen.intersection(labels):
            raise ValueError("a model setting belongs to only one group")
        seen.update(labels)
        fingerprint = digest([asdict(item) for item in review.items])
        if proposals is not None and proposals != fingerprint:
            raise ValueError("review inputs or reference decisions differ")
        if proposals is None:
            proposals = fingerprint
            distinct = _distinct(workers, review)
        reviews = review_study.analyze(review)["models"]
        sections = [_section(*item, workers, reviews, labels) for item in _choices(workers)]
        cohorts.append({"backend": backend, "review_plan": review.sha256, "sections": sections})
    return {
        "format": "iraa-roles/1",
        "seeds": workers["seeds"],
        "limits": workers["limits"],
        "sources": workers["sources"],
        "repeats": workers["repeats"],
        "names": {label: unescape(model_name(label)) for label in workers["models"]},
        "distinct": distinct,
        "proposals_sha256": proposals,
        "groups": cohorts,
    }


def render(data: dict, *, task: str = "all") -> str:
    base = Path(__file__).parent
    style = (base / "roles.css").read_text(encoding="utf-8")
    script = (base / "roles.js").read_text(encoding="utf-8")
    pin = base64.b64encode(sha256(script.encode()).digest()).decode()
    task_id = escape(task, quote=True)
    picker = (
        '<label class="switch">Study<select id="sample"></select></label>'
        if data.get("format") == "iraa-role-catalog/1"
        else ""
    )
    payload = encode(data).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        f"script-src 'sha256-{pin}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        "<title>IRAA · Work and review</title><style>" + style + "</style></head><body><main>"
        '<header><h1>IRAA <span>Work and review</span></h1><div class="pickers">'
        + picker
        + f'<label class="switch">Task<select id="scope" data-start="{task_id}"></select></label>'
        "</div></header>"
        '<fieldset id="metric"><legend>Choose a comparison</legend></fieldset>'
        '<div id="view" aria-live="polite"></div><details id="sources"><summary>Study design and evidence</summary></details>'
        "<noscript>Enable JavaScript to switch tasks or use the JSON results in the study folders.</noscript>"
        '</main><script id="scores" type="application/json">'
        + payload
        + "</script><script>"
        + script
        + "</script></body></html>"
    )
