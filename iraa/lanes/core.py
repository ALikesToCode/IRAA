"""Find every safe group of road reports and tile the district with as few as possible."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache

Board = tuple[str, ...]


def validate(board: Board) -> None:
    if type(board) is not tuple or not 1 <= len(board) <= 16:
        raise ValueError("expected one to sixteen reports")
    for row in board:
        if type(row) is not str or not re.fullmatch("[123]{1,6}", row) or len(row) != len(board[0]):
            raise ValueError("expected a rectangular table of blocked bays")


def conflicts(board: Board, code: str) -> list[tuple[str, int]]:
    """List every signal and column for which no single bay is safe."""
    validate(board)
    if type(code) is not str or len(code) != len(board) or not set(code) <= set("1234"):
        raise ValueError("each row needs one signal from 1 through 4")
    bad = []
    for signal in sorted(set(code)):
        for j in range(len(board[0])):
            blocked = {row[j] for row, letter in zip(board, code, strict=True) if letter == signal}
            if len(blocked) == 3:
                bad.append((signal, j + 1))
    return bad


def groups(board: Board) -> list[list[int]]:
    """Once a column blocks all three bays, no superset can work."""
    validate(board)
    by_first: list[list[int]] = [[] for _ in board]
    bits = [sum(1 << (3 * j + int(c) - 1) for j, c in enumerate(row)) for row in board]
    starts = sum(1 << (3 * j) for j in range(len(board[0])))

    def extend(mask: int, block: int, first: int, at: int) -> None:
        by_first[first].append(mask)
        for i in range(at, len(board)):
            combined = block | bits[i]
            if not (combined & (combined >> 1) & (combined >> 2) & starts):
                extend(mask | (1 << i), combined, first, i + 1)

    for i in range(len(board)):
        extend(1 << i, bits[i], i, i + 1)
        by_first[i].sort(key=int.bit_count, reverse=True)
    return by_first


@dataclass(frozen=True)
class Optimum:
    signals: int
    ways: int
    code: str


def solve(board: Board) -> Optimum:
    """Count optimal partitions once each, naming groups by their earliest row."""
    by_first = groups(board)
    safe = frozenset(mask for masks in by_first for mask in masks)
    largest = max(map(int.bit_count, safe))

    @cache
    def tile(left: int, limit: int) -> tuple[int, tuple[int, ...]]:
        if not left:
            return 1, ()
        if limit == 1:
            return (1, (left,)) if left in safe else (0, ())
        first = (left & -left).bit_length() - 1
        count = 0
        sample: tuple[int, ...] = ()
        for mask in by_first[first]:
            if left.bit_count() - mask.bit_count() > (limit - 1) * largest:
                break
            if mask & left == mask:
                ways, rest = tile(left ^ mask, limit - 1)
                if ways and not count:
                    sample = (mask, *rest)
                count += ways
        return count, sample

    for limit in range(1, 5):
        count, sample = tile((1 << len(board)) - 1, limit)
        if count:
            labels = [
                str(next(i for i, m in enumerate(sample, 1) if (m >> j) & 1)) for j in range(len(board))
            ]
            return Optimum(limit, count, "".join(labels))
    raise ValueError("four signals cannot cover this district")
