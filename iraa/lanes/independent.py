"""Independent check by enumerating what the driver can do with one received code."""

from __future__ import annotations

from itertools import combinations, product


def responses(board: tuple[str, ...]) -> set[int]:
    """The driver prints one bay per local report, ignorant of the radio operator's row."""
    masks = set()
    for plan in product("123", repeat=len(board[0])):
        covered = 0
        for i, row in enumerate(board):
            if all(bay != blocked for bay, blocked in zip(plan, row, strict=True)):
                covered |= 1 << i
        if covered:
            masks.add(covered)
    return masks


def minimum(board: tuple[str, ...]) -> int:
    """Can a union of response cards cover all reports? Overlap is harmless."""
    cards = responses(board)
    full = (1 << len(board)) - 1
    if full in cards:
        return 1
    pairs = {a | b for a, b in combinations(cards, 2)}
    if full in pairs:
        return 2
    if any(a | b == full for a in cards for b in pairs):
        return 3
    # Split any four-card cover across two pairs. The second must cover the first pair's gaps.
    covered = bytearray(full + 1)
    for p in pairs:
        covered[p] = 1
    for i in range(len(board)):
        bit = 1 << i
        for p in range(full + 1):
            if covered[p]:
                covered[p & ~bit] = 1
    if any(covered[full ^ p] for p in pairs):
        return 4
    raise ValueError("no cover with four cards")


def collisions(board: tuple[str, ...], code: str) -> list[tuple[str, int]]:
    result = []
    for sign in "1234":
        relevant = [board[i] for i, c in enumerate(code) if c == sign]
        for j in range(len(board[0])):
            possible = [bay for bay in "123" if all(row[j] != bay for row in relevant)]
            if not possible:
                result.append((sign, j + 1))
    return result
