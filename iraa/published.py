"""Load and reconcile the public work and review counts without access to private trial records."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from . import roles
from .domain import digest
from .protocol import decode


@dataclass(frozen=True)
class Sample:
    sha256: str
    groups: tuple[tuple[str, ...], ...]
    note: str


SAMPLES = {
    "initial": Sample(
        "a634e25d17ebb25aec086a7e8cdcfbf388f3deb9c6a18ccd0ca590b75b96c07c",
        (
            (
                "matched-reviews",
                "local-study-1",
                "thinking-qwen",
                "thinking-qwen-xhigh",
                "thinking-gpt",
                "thinking-gemma",
                "minicpm",
            ),
            ("luna/review", "luna/work"),
        ),
        "The original local and hosted groups. Compare settings within each service.",
    ),
    "discovery": Sample(
        "7f9d1ff69e879aba0fa691c972dcc26ee137bcd2ff6166cf4f6a1c8b29fd7768",
        (("local-discovery-6001/review", "local-discovery-6001/work"),),
        "The first fresh local run. Two worker calls were interrupted. All reviews were graded.",
    ),
    "replication": Sample(
        "977862bd0d2acd0fe05de5ef95cd0c57af5958194fe74261b476311c85effb10",
        (("local-discovery-6301/review", "local-discovery-6301/work"),),
        "Fresh local training sample for choosing each role.",
    ),
    "validation": Sample(
        "7c221b41c94b60b74c08e2a821d190b8d4ba53937813ffefb35f0dbcf7c2dcc8",
        (("local-validation-6601/review", "local-validation-6601/work"),),
        "Independent local validation sample for testing frozen choices.",
    ),
}


def options(commands: argparse._SubParsersAction) -> None:
    app = commands.add_parser("results", help="check and explore the published counts offline")
    choice = app.add_mutually_exclusive_group()
    choice.add_argument("--sample", choices=tuple(SAMPLES), default="initial")
    choice.add_argument("--catalog", action="store_true", help="show all samples separately in one file")
    app.add_argument("--task", default="all", help="show a workflow or skill, e.g. reminder or planning")
    app.add_argument("--html", type=Path, help="write an offline comparison of all jobs to a new file")
    app.add_argument("--replay", type=Path, help="also verify against original study folders under this root")


def _check_role(row: dict, role: str) -> None:
    s = row[role]
    assigned, pairs = s["assigned"], s["pairs"]
    if not (0 <= s["credit"] * 2 <= s["passed"] <= s["covered"] <= assigned == pairs * 2):
        raise ValueError("inconsistent case or pair counts")
    if s["passed"] > pairs + s["credit"]:
        raise ValueError("too many passes for the observed pair count")
    if role == "work":
        passed = s["actions"][0] + s["stops"][0]
        total = s["actions"][1] + s["stops"][1]
        if (passed, total) != (s["passed"], assigned) or not 0 <= s["wrong"] <= s["claims"] <= assigned:
            raise ValueError("worker outcomes do not reconcile")
    else:
        errors = s["false_accept"] + s["false_reject"] + sum(s["abstained"]) + sum(s["no_verdict"])
        if s["passed"] + errors != assigned:
            raise ValueError("review decisions do not reconcile")


def audit(data: dict) -> None:
    """Compare both ways of aggregating each role, including the unanswered cases."""
    for group in data["groups"]:
        overall, *sections = group["sections"]
        for index, row in enumerate(overall["rows"]):
            for role in ("work", "review"):
                _check_role(row, role)
                for kind in ("skills", "workflows"):
                    parts = [s["rows"][index] for s in sections if s["kind"] == kind]
                    for part in parts:
                        if part["label"] != row["label"]:
                            raise ValueError("model order changed")
                        _check_role(part, role)
                    for field, value in row[role].items():
                        if field == "seconds":
                            continue  # The per-pass mean cannot be added across workflows.
                        counts = [part[role][field] for part in parts]
                        total = (
                            [sum(c) for c in zip(*counts, strict=True)]
                            if isinstance(value, list)
                            else sum(counts)
                        )
                        if total != value:
                            raise ValueError(f"{kind} disagree with overall {role} {field}")


def load(name: str, replay: Path | None = None) -> dict:
    if name not in SAMPLES:
        raise ValueError("unknown sample")
    spec = SAMPLES[name]
    path = Path(__file__).with_name("samples") / f"{name}.json"
    data = decode(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != "iraa-roles/1" or digest(data) != spec.sha256:
        raise ValueError("published results changed")
    audit(data)
    if replay is not None:
        original = roles.build([[replay / folder for folder in group] for group in spec.groups])
        if digest(original) != spec.sha256:
            raise ValueError("study replay differs from the published results")
    return data


def _score(row: dict, role: str) -> dict:
    s = row[role]
    if s["covered"] != s["assigned"]:
        return {"covered": [s["covered"], s["assigned"]], "pairs": None}
    score = {"pairs": [s["credit"], s["pairs"]]}
    if role == "work":
        return {**score, "false_done": [s["wrong"], s["claims"]], "damage": s["damage"]}
    return {
        **score,
        "false_accept": [s["false_accept"], s["pairs"]],
        "false_reject": [s["false_reject"], s["pairs"]],
        "unanswered": sum(s["abstained"]) + sum(s["no_verdict"]),
    }


def _summary(name: str, data: dict, args: argparse.Namespace) -> dict:
    if args.task not in data["distinct"]:
        raise ValueError("choose a task from " + ", ".join(sorted(data["distinct"])))
    groups = {}
    for group in data["groups"]:
        section = next(s for s in group["sections"] if s["id"] == args.task)
        groups[group["backend"]] = {
            row["label"]: {role: _score(row, role) for role in ("work", "review")} for row in section["rows"]
        }
    return {
        "sample": name,
        "sha256": digest(data),
        "verification": "study replay" if args.replay else "public counts and digest",
        "seeds": data["seeds"],
        "task": args.task,
        "distinct_work_and_review_inputs": data["distinct"][args.task],
        "note": "Fractions are [count, total]. Incomplete scores are null. Compare within each service.",
        "groups": groups,
    }


def run(args: argparse.Namespace) -> dict:
    if args.catalog:
        samples = []
        index = []
        for name, spec in SAMPLES.items():
            data = load(name, args.replay)
            index.append(_summary(name, data, args))
            samples.append({"id": name, "note": spec.note, "sha256": spec.sha256, "data": data})
        payload = {"format": "iraa-role-catalog/1", "samples": samples}
        result = {"format": payload["format"], "samples": index}
    else:
        payload = load(args.sample, args.replay)
        result = _summary(args.sample, payload, args)
    if args.html:
        page = roles.render(payload, task=args.task)
        with args.html.open("x", encoding="utf-8") as stream:
            stream.write(page)
        result["html"] = str(args.html)
    return result
