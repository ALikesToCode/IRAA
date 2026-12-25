"""Select a one-cell change that alters the need for a rental, without using model results."""

from __future__ import annotations

from dataclasses import dataclass
from random import Random

from .core import Board, Optimum, groups, solve
from .independent import collisions, minimum


def first_fit(board: Board) -> int:
    cards: list[list[set[str]]] = []
    for row in board:
        for card in cards:
            if all(len(s | {b}) < 3 for s, b in zip(card, row, strict=True)):
                for s, b in zip(card, row, strict=True):
                    s.add(b)
                break
        else:
            cards.append([{b} for b in row])
    return len(cards)


def plausible(board: Board) -> bool:
    if len(set(board)) < len(board):
        return False
    for col in zip(*board, strict=True):
        if any(col.count(bay) < 2 for bay in "123"):
            return False
    if first_fit(board) <= 3:
        return False
    # No report is isolated. Every report can share a code with at least three others.
    possible = 0
    for masks in groups(board):
        for mask in masks:
            if mask.bit_count() >= 4:
                possible |= mask
    return possible == (1 << len(board)) - 1


def candidate(board: Board) -> Optimum | None:
    if not plausible(board):
        return None
    try:
        optimum = solve(board)
    except ValueError as exc:
        if str(exc) != "four signals cannot cover this district":
            raise
        return None
    if optimum.signals == 3 and optimum.ways <= 4:
        return optimum
    if optimum.signals == 4 and optimum.ways >= 8:
        return optimum
    return None


@dataclass(frozen=True)
class Pair:
    included: Board
    rental: Board
    attempt: int


def draw(key: int, size: int) -> Pair:
    if type(key) is not int or key < 0 or size not in (12, 13, 14, 15):
        raise ValueError("unexpected district size or start")
    rng = Random(key)
    for attempt in range(1, 2001):
        board = tuple("".join(rng.choice("123") for _ in range(5)) for _ in range(size))
        base = candidate(board)
        if base is None or base.signals != 3:
            continue
        changes = [
            (i, j, b) for i, row in enumerate(board) for j, c in enumerate(row) for b in "123" if b != c
        ]
        rng.shuffle(changes)
        for i, j, b in changes:
            row = board[i]
            other = (*board[:i], row[:j] + b + row[j + 1 :], *board[i + 1 :])
            altered = candidate(other)
            if altered is None or altered.signals != 4:
                continue
            for problem, solution in ((board, base), (other, altered)):
                if minimum(problem) != solution.signals or collisions(problem, solution.code):
                    raise ValueError("independent cover check failed")
            return Pair(board, other, attempt)
    raise ValueError("no pair within the search limit")
