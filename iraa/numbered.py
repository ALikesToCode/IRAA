"""Publish paired decisions for the six study settings without releasing generation inputs."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable
from hashlib import sha256
from pathlib import Path

from .chat_page import write_or_verify
from .contrasts import pair_keys
from .difficulty import render_tables, tables
from .domain import encode
from .matchup import matchup
from .packet_evidence import checked_report, read_object

# A valid local label can still identify a person or contain an account name.
PUBLISHED = frozenset(
    name + suffix
    for name in ("opusmax", "opus", "astra", "sonnet", "neon", "helium")
    for suffix in ("", "-py", "-sheets")
)


def _check_names(names: Iterable[str]) -> None:
    if not set(names) <= PUBLISHED:
        raise ValueError("expected published setting names only")


def _numbers(report: dict) -> dict[int, int]:
    _check_names(report["settings"])
    return {seed: i for i, seed in enumerate(report["seeds"], 1)}


def _number_table(report: dict, study: dict) -> None:
    numbers = _numbers(report)
    pairs = pair_keys(report)
    within: Counter[int] = Counter()
    names = []
    for key in study["pair_names"]:
        draw = numbers[pairs[key]]
        within[draw] += 1
        names.append((draw, within[draw]))
    # Several graders sort pair keys by generation value. Publishing those rows
    # in grader order would still disclose the relative order of the inputs.
    order = sorted(range(len(names)), key=names.__getitem__)
    study["pair_names"] = [f"{names[i][0]}/{names[i][1]}" for i in order]
    for group in study["conditions"].values():
        counts = group["counts"]
        if counts is not None:
            counts["split_draws"] = counts.pop("split_seeds")
        for row in group["settings"].values():
            row["outcomes"] = [row["outcomes"][i] for i in order]
            row["loss_draws"] = sorted(numbers[n] for n in row["loss_draws"])
            for error in row.get("by_error", {}).values():
                error["loss_draws"] = sorted(numbers[n] for n in error.pop("loss_seeds"))


def summary(reports: Iterable[dict]) -> dict:
    """Number the graded pairs. Keep both digests bound to the original private inputs."""
    docs = list(reports)
    studies = tables(docs)
    for report in docs:
        _number_table(report, studies[report["format"]])
    return {"format": "iraa-numbered-calibration/1", "studies": studies}


def comparison(reports: Iterable[dict], first: str, second: str) -> dict:
    """Preserve each comparison and leave-one-draw-out gap under the same numbering."""
    _check_names((first, second))
    docs = list(reports)
    result = matchup(docs, first, second)
    for report in docs:
        numbers = _numbers(report)
        study = result["studies"][report["format"]]
        for key in ("first", "second"):
            row = study[key]
            if row["status"] == "matched":
                row["loss_draws"] = sorted(numbers[n] for n in row["loss_draws"])
        if study["comparison"] is not None:
            draws = study["comparison"]["draws"]
            for item in draws:
                item["draw"] = numbers[item["draw"]]
            draws.sort(key=lambda item: item["draw"])
    result["format"] = "iraa-numbered-matchup/1"
    return result


def chart(reports: Iterable[dict]) -> str:
    return render_tables(summary(reports)["studies"], numbered=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--compare", nargs=2, metavar=("FIRST", "SECOND"))
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--check", type=Path)
    target.add_argument("--html", type=Path)
    target.add_argument("--verify", type=Path)
    args = parser.parse_args(argv)
    if args.compare and (args.html or args.verify):
        parser.error("the chart includes every setting, omit --compare")
    try:
        docs = [read_object(path) for path in args.reports]
        if args.html or args.verify:
            page = chart(docs).encode()
            write_or_verify(page, args.html, args.verify, "difficulty")
            print(encode({"sha256": sha256(page).hexdigest()}))
            return
        result = comparison(docs, *args.compare) if args.compare else summary(docs)
        print(encode(checked_report(args.check, result) if args.check else result))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError) as exc:
        parser.error(f"could not number studies: {exc}")


if __name__ == "__main__":
    main()
