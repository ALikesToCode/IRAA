"""Choose workers and reviewers from past observations. Score the unchanged choices on new seeds."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict

from .comparison import sign_probability
from .domain import digest
from .results import PROBE
from .review_items import proposals
from .workflows import WORKFLOWS, cases

FAMILIES = {name: w.skill for name, w in WORKFLOWS.items() if w.split == "evaluation" and name != PROBE}
CONTRASTS = {
    "work": (("workflow", "fixed"), ("skill", "fixed")),
    "review": (("workflow", "fixed"), ("skill", "fixed"), ("workflow", "worker_pick")),
}
TESTS = sum(map(len, CONTRASTS.values()))
type Table = dict[str, dict[str, dict]]
type Picks = dict[str, dict[str, str]]


def _table(group: dict, seeds: list[int]) -> Table:
    sections = group["sections"]
    table = {s["id"]: {row["label"]: row for row in s["rows"]} for s in sections}
    expected = {"all", *FAMILIES, *FAMILIES.values()}
    if len(sections) != len(expected) or set(table) != expected or len(table["all"]) < 2:
        raise ValueError("expected all common jobs and at least two settings")
    labels = table["all"].keys()
    for section in sections:
        key = section["id"]
        cells = table[key]
        n = sum(key in ("all", job, skill) for job, skill in FAMILIES.items())
        if len(section["rows"]) != len(labels) or cells.keys() != labels:
            raise ValueError("inconsistent routing cohort")
        for row in cells.values():
            for role, multiplier in (("work", 1), ("review", 2)):
                if row[role]["pairs"] != multiplier * n * len(seeds):
                    raise ValueError("unexpected assignment denominator")
    return table


def _pick(cells: dict[str, dict], role: str) -> str:
    def rank(label: str) -> tuple:
        stats = cells[label][role]
        errors = (
            (stats["damage"], stats["wrong"]) if role == "work" else (stats["false_accept"], -stats["passed"])
        )
        return -stats["credit"], *errors, stats["tokens"], label

    return min(cells, key=rank)


def _choices(table: Table, role: str) -> Picks:
    winners = {key: _pick(rows, role) for key, rows in table.items()}
    return {
        "fixed": dict.fromkeys(FAMILIES, winners["all"]),
        "skill": {job: winners[skill] for job, skill in FAMILIES.items()},
        "workflow": {job: winners[job] for job in FAMILIES},
    }


def _gaps(table: Table, role: str) -> int:
    return sum(row[role]["assigned"] - row[role]["covered"] for row in table["all"].values())


def training_gaps(training: dict, group: dict) -> list[dict]:
    table = _table(group, training["seeds"])
    return [
        {"role": role, "setting": label, "workflow": job, "ungraded": s["assigned"] - s["covered"]}
        for job in FAMILIES
        for label, row in table[job].items()
        for role in CONTRASTS
        if (s := row[role])["covered"] != s["assigned"]
    ]


def fit(training: dict, group: dict) -> dict:
    seeds = training["seeds"]
    table = _table(group, seeds)
    if any(_gaps(table, role) for role in CONTRASTS):
        raise ValueError("use complete past observations for both roles")
    routes = {role: _choices(table, role) for role in CONTRASTS}
    routes["review"]["worker_pick"] = routes["work"]["workflow"].copy()
    body = {
        "format": "iraa-role-choices/1",
        "backend": group["backend"],
        "training_sha256": digest(group),
        "seeds": seeds,
        "limits": training["limits"],
        "settings": sorted(table["all"]),
        "routes": routes,
    }
    return {**body, "sha256": digest(body)}


def _openings(data: dict) -> dict[str, list[tuple[str, str]]]:
    seeds = tuple(data["seeds"])
    records = [c for s in seeds for c in cases(s, "evaluation") if c.workflow in FAMILIES]
    items = proposals(seeds)
    if digest([asdict(p) for p in items]) != data["proposals_sha256"]:
        raise ValueError("review inputs changed since collection")
    return {
        "work": [(c.workflow, digest((c.brief(), c.initial()))) for c in records],
        "review": [(p.family, digest(p.public)) for p in items],
    }


def _totals(cells: list[dict], role: str) -> dict:
    keys = ["pairs", "credit", "assigned", "passed", "tokens", "calls", "truncated"]
    keys += ["damage", "claims", "wrong"] if role == "work" else ["false_accept", "false_reject"]
    totals = {key: sum(s[key] for s in cells) for key in keys}
    if role == "review":
        for key in ("abstained", "no_verdict"):
            totals[key] = sum(sum(s[key]) for s in cells)
    return totals


def _compare(left: dict, right: dict, *, sensitivity: bool) -> dict:
    margins = {job: cell["credit"] - right[job]["credit"] for job, cell in left.items()}
    wins = sum(x > 0 for x in margins.values())
    losses = sum(x < 0 for x in margins.values())
    counts = {
        "wins": wins,
        "losses": losses,
        "ties": len(margins) - wins - losses,
        "pair_margin": sum(margins.values()),
        "by_job": margins,
    }
    if sensitivity:
        return counts
    p = sign_probability(wins, losses)
    return {**counts, "sign_p": p, "adjusted_p": min(1.0, p * TESTS) if p is not None else None}


def _score(table: Table, choices: Picks, role: str, exclude: set[str] | None = None) -> dict:
    jobs = [job for job in FAMILIES if not exclude or job not in exclude]
    if not jobs:
        return {"status": "no_distinct_workflows"}
    scores = {rule: {job: table[job][picks[job]][role] for job in jobs} for rule, picks in choices.items()}
    return {
        "status": "scored",
        "jobs": jobs,
        "rules": {rule: _totals(list(cells.values()), role) for rule, cells in scores.items()},
        "contrasts": {
            f"{a}_vs_{b}": _compare(scores[a], scores[b], sensitivity=exclude is not None)
            for a, b in CONTRASTS[role]
        },
    }


def _screen(past: Table, new: Table, role: str, overlap: dict[str, int], min_seeds: int) -> dict:
    """Track every setting with full pair credit in training, independently of the tie breaks."""
    if min_seeds < 3:
        return {"status": "too_few_seeds"}
    jobs = {}
    for job in sorted(FAMILIES):
        before = {label: row[role] for label, row in past[job].items()}
        after = {label: row[role] for label, row in new[job].items()}
        first = sorted(label for label, s in before.items() if s["credit"] == s["pairs"])
        jobs[job] = {
            "training_best": max(s["credit"] for s in before.values()),
            "training_pairs": next(iter(before.values()))["pairs"],
            "test_pairs": next(iter(after.values()))["pairs"],
            "seen_in_training": overlap.get(job, 0),
            "perfect_in_training": first,
            "test_credit": {label: after[label]["credit"] for label in first},
            "perfect_in_both": [label for label in first if after[label]["credit"] == after[label]["pairs"]],
        }

    def count(rows: list[dict]) -> dict:
        return {
            "jobs": len(rows),
            "perfect_in_training": sum(len(row["perfect_in_training"]) for row in rows),
            "perfect_in_both": sum(len(row["perfect_in_both"]) for row in rows),
        }

    return {
        "status": "diagnostic_only",
        "all": count(list(jobs.values())),
        "no_shared_inputs": count([row for row in jobs.values() if not row["seen_in_training"]]),
        "jobs": jobs,
    }


def evaluate(
    choices: dict, training: dict, past: dict, holdout: dict, new: dict, *, screen: bool = False
) -> dict:
    if choices != fit(training, past):
        raise ValueError("selections differ from training")
    if set(choices["seeds"]).intersection(holdout["seeds"]):
        raise ValueError("hold out whole seeds before selecting routes")
    if choices["limits"] != holdout["limits"] or choices["backend"] != new["backend"]:
        raise ValueError("routing limits or backend changed")
    table = _table(new, holdout["seeds"])
    if sorted(table["all"]) != choices["settings"]:
        raise ValueError("settings changed between samples")
    a, b = _openings(training), _openings(holdout)
    outcomes = {}
    for role, picks in choices["routes"].items():
        seen = set(a[role])
        overlap = Counter(job for job, key in b[role] if (job, key) in seen)
        missing = _gaps(table, role)
        usage = Counter()
        for row in table["all"].values():
            usage.update({k: row[role][k] for k in ("calls", "tokens", "assigned", "covered")})
        outcomes[role] = {
            "ungraded": missing,
            "distinct_inputs": len(set(b[role])),
            "seen_in_training": dict(sorted(overlap.items())),
            "measurement": dict(usage),
            "primary": None if missing else _score(table, picks, role),
            "sensitivity": None if missing else _score(table, picks, role, set(overlap)),
        }
        if screen:
            size = min(len(set(training["seeds"])), len(set(holdout["seeds"])))
            outcomes[role]["screen"] = (
                None if missing else _screen(_table(past, training["seeds"]), table, role, overlap, size)
            )
    return {
        "format": "iraa-role-test/1",
        "choices_sha256": choices["sha256"],
        "holdout_sha256": digest(new),
        "seeds": holdout["seeds"],
        "status": "incomplete" if any(v["ungraded"] for v in outcomes.values()) else "complete",
        **outcomes,
    }
