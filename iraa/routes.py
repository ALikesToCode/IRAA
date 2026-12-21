"""Offline command for fixing routing choices before a second benchmark."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import benchmark, published, role_rules, roles


def options(commands: argparse._SubParsersAction) -> None:
    command = commands.add_parser("routes", help="choose by role on past results, then check on fresh seeds")
    training = command.add_mutually_exclusive_group(required=True)
    training.add_argument("--train", type=Path, help="past benchmark folder")
    training.add_argument("--sample", choices=tuple(published.SAMPLES), help="published local sample")
    command.add_argument("--against", choices=tuple(published.SAMPLES), help="published validation sample")
    command.add_argument("--test", type=Path, help="separate benchmark folder with the same settings")
    command.add_argument("--expect", help="require the earlier choice digest before inspecting the test")
    command.add_argument(
        "--screen", action="store_true", help="check which perfect scores repeat for the same role and job"
    )


def _counts(spec: benchmark.Benchmark) -> dict:
    data = roles.build([[spec.review.root, spec.work.root]])
    published.audit(data)
    return data


def _local(data: dict) -> dict:
    groups = [g for g in data["groups"] if g["backend"].startswith("ollama/")]
    if len(groups) != 1:
        raise ValueError("need a single local group")
    return groups[0]


def run(args: argparse.Namespace) -> dict:
    if (args.sample and args.test) or (args.train and args.against):
        raise ValueError("pair --sample with --against or --train with --test")
    if args.screen and not (args.test or args.against):
        raise ValueError("the screen needs a second sample via --test or --against")
    original = benchmark.load(args.train) if args.train else None
    training = _counts(original) if original else published.load(args.sample)
    past = training["groups"][0] if original else _local(training)
    gaps = role_rules.training_gaps(training, past)
    if gaps:
        return {"status": "incomplete", "training_gaps": gaps, "routes": None}
    choices = role_rules.fit(training, past)
    if args.expect is not None and choices["sha256"] != args.expect:
        raise ValueError("choice digest changed")
    if args.against:
        holdout = published.load(args.against)
        new = _local(holdout)
    elif args.test and original:
        target = benchmark.load(args.test)
        if set(original.work.design.workers) != set(target.work.design.workers):
            raise ValueError("model identities changed between benchmarks")
        holdout = _counts(target)
        new = holdout["groups"][0]
    else:
        return choices
    outcome = role_rules.evaluate(choices, training, past, holdout, new, screen=args.screen)
    return {**outcome, "choices": choices}
