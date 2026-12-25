"""An independent answer key using only the appointment table and exclusion list."""

from __future__ import annotations

import re
from itertools import permutations, product


def from_text(text: str) -> dict[tuple[str, str], int]:
    pairs = re.findall(r"^(?:[A-G]{2}  ){6}[A-G]{2}$", text, re.MULTILINE)
    rows = re.findall(r"^\s*([1-7]) +([A-G]) +([A-G]) +([A-G]+) +([A-G]+) +(\d+)$", text, re.MULTILINE)
    if len(pairs) != 1 or [row[0] for row in rows] != list("1234567"):
        raise ValueError("incomplete rota")
    banned = {frozenset(p) for p in pairs[0].split()}
    if len(banned) != 7 or any(len(p) != 2 for p in banned):
        raise ValueError("bad conflicts")

    def allowed(column: int) -> list[str]:
        return [
            "".join(p)
            for p in permutations("ABCDEFG")
            if all(p[i] in row[column] for i, row in enumerate(rows))
        ]

    legal = {}
    for am, pm in product(allowed(3), allowed(4)):
        if any(a == b or frozenset((a, b)) in banned for a, b in zip(am, pm, strict=True)):
            continue
        cost = 0
        for i, (_, old_am, old_pm, _, _, fee) in enumerate(rows):
            cost += int(fee) * (2 - (am[i] == old_am) - (pm[i] == old_pm))
        legal[am, pm] = cost
    return legal
