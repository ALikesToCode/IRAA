"""Find districts where even a one-site improvement search leaves places unfilled."""

from __future__ import annotations

import argparse
from itertools import combinations
from typing import NamedTuple

from ..domain import encode
from .cases import EDITS, pair
from .coverage import District
from .grading import optimum


class Search(NamedTuple):
    first: str
    final: str
    swaps: int
    initial_loss: int
    final_loss: int


def _options(area: District, held: str) -> list[str]:
    """Extend a partial hold only if the remaining cheapest offers still fit."""
    permitted = []
    allowed = area.allowed
    for candidate in allowed:
        if candidate in held:
            continue
        changed = "".join(sorted(held + candidate))
        left = area.reserve - len(changed)
        remaining = sorted(area.cost(s) for s in allowed if s not in changed)
        if len(remaining) >= left and area.cost(changed) + sum(remaining[:left]) <= area.budget:
            permitted.append(changed)
    return permitted


def improve(area: District) -> Search:
    """Build up sites, then keep the best improving single swap until none remains."""
    scores: dict[str, tuple[int, int, int]] = {}

    def score(held: str) -> tuple[int, int, int]:
        if held not in scores:
            width = min(len(held), area.teams)
            by_route = [
                max(area.attendance(route, "".join(s)) for s in combinations(held, width))
                for route, _ in area.buses
            ]
            scores[held] = min(by_route), sum(by_route), -area.cost(held)
        return scores[held]

    live = ""
    for _ in range(area.reserve):
        live = max(_options(area, live), key=score)
    first = live
    swaps = 0
    while True:
        candidates = {x for site in live for x in _options(area, live.replace(site, ""))}
        winner = max(sorted(candidates), key=score)
        if score(winner) <= score(live):
            break
        live = winner
        swaps += 1
    # The optimum is used only to assess the completed search.
    best = optimum(area).guarantee
    return Search(first, live, swaps, best - score(first)[0], best - score(live)[0])


def losses(seed: int, change: str) -> list[int]:
    jobs = pair(seed, change).jobs
    result = [improve(jobs[0].area).final_loss]
    result.append(result[0] if change == "receipt" else improve(jobs[1].area).final_loss)
    return result


def qualifies(seed: int) -> bool:
    """Require a five-place miss on a regional job and misses on two regional pairs."""
    receipt = losses(seed, "receipt")[0]
    stop = max(losses(seed, "stop"))
    if not receipt and not stop:
        return False
    fee = max(losses(seed, "fee"))
    return sum(x > 0 for x in (receipt, stop, fee)) >= 2 and max(receipt, stop, fee) >= 5


def screen(start: int, limit: int = 100) -> dict:
    for seed in range(start, start + limit):
        if qualifies(seed):
            return {
                "start": start,
                "seed": seed,
                "draws": seed - start + 1,
                "lost": {name: losses(seed, name) for name in EDITS},
            }
    raise ValueError("no qualifying sample in this range")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, action="append", required=True)
    args = parser.parse_args()
    try:
        print(encode([screen(start) for start in args.start]))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
