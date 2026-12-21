"""Parse and run the matched worker and reviewer command."""

from __future__ import annotations

import argparse

from . import batch, benchmark, grant, interrupted, local_models, ollama


def options(command: argparse.ArgumentParser, stage: argparse._MutuallyExclusiveGroup) -> None:
    stage.add_argument("--all-local", action="store_true", help="discover installed local text models")
    command.add_argument("--all-efforts", action="store_true", help="include each advertised reasoning level")
    command.add_argument(
        "--keep-interrupted",
        metavar="SHA256",
        help="preserve named gaps when resuming or checking a local study",
    )
    command.add_argument("--include-retries", action="store_true", help="also run repair, restart and team")


def run(args: argparse.Namespace, progress: batch.Progress) -> dict:
    if args.keep_interrupted is not None and (args.grant or not (args.resume or args.verify)):
        raise ValueError("--keep-interrupted requires local --resume or --verify")
    if args.all_efforts and not args.all_local or args.all_local and args.grant:
        raise ValueError("--all-efforts requires --all-local, which cannot use the grant")
    collecting = not (args.report or args.verify or args.freeze_only)
    batch.validate(args.limit, args.batch_seconds, collecting=collecting)
    backend = grant if args.grant else ollama
    if args.grant and collecting:
        grant.preflight()
    if not (args.model or args.all_local) and (args.seed or args.include_retries or args.freeze_only):
        raise ValueError("set seeds, retries and freeze-only on a new benchmark")
    if args.model or args.all_local:
        inventory = local_models.discover(args.all_efforts) if args.all_local else None
        actors = inventory.models() if inventory else tuple(backend.resolve(spec) for spec in args.model)
        if not actors:
            raise ValueError("no local completion models, inspect 'iraa models'")
        spec = benchmark.freeze(
            args.folder, actors, tuple(args.seed or (7, 29, 53)), args.include_retries, inventory=inventory
        )
    else:
        spec = benchmark.load(args.folder)
    if args.report or args.freeze_only:
        return {**interrupted.report(spec), "status": "frozen" if args.freeze_only else "report"}
    if args.keep_interrupted is not None:
        return interrupted.finish(
            spec,
            args.keep_interrupted,
            progress,
            offline=args.verify,
            limit=args.limit,
            seconds=args.batch_seconds,
        )
    return benchmark.collect(
        spec,
        backend.infer,
        backend.resolve,
        progress,
        limit=args.limit,
        seconds=args.batch_seconds,
        offline=args.verify,
    )
