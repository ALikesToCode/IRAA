"""Parse and run the matched worker and reviewer command."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import batch, benchmark, chat, grant, interrupted, local_models, ollama


def endpoint_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--endpoint", type=Path, help="non-secret JSON profile for a compatible service")
    command.add_argument("--trust-host", metavar="HOST[:PORT]", help="confirm the exact host for live access")


def models(args: argparse.Namespace) -> dict:
    if args.endpoint:
        if args.all_efforts:
            raise ValueError("a compatible service lists IDs without a standard capability description")
        profile = chat.Profile.read(args.endpoint)
        client = profile.service.connect(args.trust_host)
        return {
            "service": profile.service.public,
            "listed": client.models(),
            "configured": profile.labels,
            "note": "A listed ID does not establish chat capabilities, alias identity or model access.",
        }
    if args.trust_host is not None:
        raise ValueError("--trust-host requires --endpoint")
    return local_models.discover(args.all_efforts).document()


def _chat(args: argparse.Namespace, progress: batch.Progress) -> dict:
    if args.grant or args.all_local or args.all_efforts or args.keep_interrupted is not None:
        raise ValueError("choose one provider, compatible services cannot use local or grant options")
    if not args.endpoint:
        raise ValueError("supply --endpoint with a compatible service profile")
    if args.report or args.verify:
        raise ValueError("omit --endpoint and --trust-host for offline inspection")
    if args.resume and (args.seed or args.include_retries or args.freeze_only):
        raise ValueError("set seeds, retries and freeze-only on a new benchmark")
    profile = chat.Profile.read(args.endpoint)
    spec = benchmark.load(args.folder) if args.resume else None
    if spec and spec.chat != profile.recipe:
        raise ValueError("different profile or adapter since freeze")
    labels = [m.label for m in spec.work.design.workers] if spec else args.model
    actors = profile.select(labels)
    adapter = None
    if not args.freeze_only:
        if (not profile.service.local or profile.service.auth) and args.limit is None:
            raise ValueError("set an explicit assignment --limit for hosted or authenticated access")
        adapter = chat.Adapter(profile.service.connect(args.trust_host), profile.recipe)
    elif args.trust_host is not None:
        raise ValueError("omit --trust-host for offline freezing")
    if spec is None:
        spec = benchmark.freeze(
            args.folder, actors, tuple(args.seed or (7, 29, 53)), args.include_retries, chat=profile.recipe
        )
    if adapter is None:
        return {**benchmark.status(spec), "status": "frozen"}
    return benchmark.collect(
        spec, adapter.infer, profile.recipe.resolve, progress, limit=args.limit, seconds=args.batch_seconds
    )


def options(command: argparse.ArgumentParser, stage: argparse._MutuallyExclusiveGroup) -> None:
    endpoint_options(command)
    stage.add_argument("--configured", action="store_true", help="use every setting listed in --endpoint")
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
    if args.endpoint or args.configured or args.trust_host is not None:
        return _chat(args, progress)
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
        if spec.chat and collecting:
            raise ValueError("resume with the original --endpoint profile")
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
