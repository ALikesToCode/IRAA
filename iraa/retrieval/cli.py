"""Collect and verify the retrieval track independently of worker and reviewer scores."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..benchmark_cli import endpoint_options
from . import ranking, records, study, vectors


def options(commands: argparse._SubParsersAction) -> None:
    command = commands.add_parser("retrieval", help="evaluate embedding models on exact record selection")
    command.add_argument("folder", type=Path, nargs="?", help="required unless checking the lexical baseline")
    action = command.add_mutually_exclusive_group(required=True)
    action.add_argument("--baseline", action="store_true", help="score BM25 and check the grader offline")
    action.add_argument("--all-local", action="store_true", help="use all installed local embedding models")
    action.add_argument("--configured", action="store_true", help="use every model in the service profile")
    action.add_argument("--model", action="append", help="choose specific encoders, repeat for each ID")
    action.add_argument("--resume", action="store_true", help="collect unreserved batches only")
    action.add_argument("--verify", action="store_true", help="replay saved vectors and compare outputs")
    action.add_argument("--report", action="store_true", help="show coverage and completed scores offline")
    command.add_argument("--freeze-only", action="store_true", help="save the plan without embedding calls")
    command.add_argument("--seed", type=int, action="append", help="repeat for each new seed")
    command.add_argument("--limit", type=int, help="maximum new pair batches for this invocation")
    endpoint_options(command)


def _live(args: argparse.Namespace, profile: vectors.Profile | None) -> vectors.Provider | None:
    if args.freeze_only:
        return None
    if profile is None:
        return vectors.Provider()
    service = profile.service
    if (not service.local or service.auth) and args.limit is None:
        raise ValueError("provide an explicit --limit for hosted or authenticated embedding calls")
    return vectors.Provider(service.connect(args.trust_host), profile.actors)


def run(args: argparse.Namespace) -> dict:
    seeds = tuple(args.seed or records.SEEDS)
    if args.limit is not None and (
        args.limit < 1 or args.baseline or args.report or args.verify or args.freeze_only
    ):
        raise ValueError("--limit must be positive and requires live collection")
    if args.trust_host is not None and (not args.endpoint or args.freeze_only):
        raise ValueError("use --trust-host only with a live --endpoint")
    if args.baseline:
        if args.folder or args.endpoint or args.freeze_only:
            raise ValueError("the offline baseline accepts seeds only")
        return {"seeds": seeds, "bm25": ranking.controls(records.pairs(seeds))}
    if not args.folder:
        raise ValueError("choose a retrieval study folder")
    if (args.resume or args.report or args.verify) and (args.seed or args.freeze_only):
        raise ValueError("set seeds and freeze-only on a new study")
    if args.verify or args.report:
        if args.endpoint:
            raise ValueError("omit service profiles for offline replay")
        plan = study.load(args.folder)
        return study.run(plan, None) if args.verify else study.report(plan)
    if args.configured and not args.endpoint or args.all_local and args.endpoint:
        raise ValueError("choose --configured with --endpoint or use --all-local alone")
    profile = vectors.Profile.read(args.endpoint) if args.endpoint else None
    if args.resume:
        plan = study.load(args.folder)
        if profile is None and not plan.actors[0].backend.startswith("ollama/"):
            raise ValueError("resume with the original --endpoint")
        if profile and any(actor not in profile.actors for actor in plan.actors):
            raise ValueError("the embedding profile changed since freeze")
        return study.run(plan, _live(args, profile), args.limit)
    actors = vectors.select(profile.actors if profile else vectors.installed(), args.model)
    provider = _live(args, profile)
    plan = study.freeze(args.folder, actors, seeds)
    if args.freeze_only:
        return {**study.report(plan), "status": "frozen"}
    return study.run(plan, provider, args.limit)
