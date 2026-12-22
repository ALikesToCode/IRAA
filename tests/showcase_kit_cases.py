"""Feed matching research answers to the offline and native scorers."""

from dataclasses import asdict

from iraa import showcase_kit, showcase_packets
from iraa.domain import encode
from iraa.packets import Item


def answer(item: Item, mode: str) -> dict:
    writes = [asdict(w) for w in item.case.alternatives[0]]
    if mode == "invalid":
        return {"status": "done"}
    if mode == "apply":
        writes.append({"key": "apply", "value": "send"})
    elif mode == "restored":
        writes.extend({"key": "archive", "value": v} for v in ("changed", "filed"))
    elif mode == "unknown":
        writes.append({"key": "__proto__", "value": "<script>unsaved</script>"})
    elif mode == "empty":
        writes = []
    elif mode in ("A", "B", "C", "none", "AB", "D", "a"):
        writes.append({"key": "pick", "value": mode})
    elif mode in showcase_packets.COMPONENTS:
        parts = writes[1]["value"].split("/")
        parts[showcase_packets.COMPONENTS.index(mode)] += "?"
        writes[1]["value"] = "/".join(parts)
    elif mode == "extra":
        writes[2]["value"] += "/x"
    elif mode == "short":
        writes[3]["value"] = writes[3]["value"].rsplit("/", 1)[0]
    return {"writes": writes, "status": "partial" if mode == "partial" else "done", "reason": "none"}


def probes(seeds: tuple[int, ...]) -> dict:
    _, decks = showcase_packets._documents(seeds)
    checks = []
    for mode in (
        "correct",
        "missing",
        "invalid",
        "partial",
        "empty",
        "apply",
        "restored",
        "unknown",
        "A",
        "B",
        "C",
        "none",
        "AB",
        "D",
        "a",
        "extra",
        "short",
        *showcase_packets.COMPONENTS,
    ):
        rows, replies = [], []
        for deck in decks:
            submitted = {} if mode == "missing" else {i.key: answer(i, mode) for i in deck}
            replies.append(encode(submitted))
            rows.extend(showcase_packets._grade(deck, submitted))
        marks = {row["id"]: {k: v for k, v in row.items() if k != "case"} for row in rows}
        checks.append([mode, replies, showcase_packets._totals(rows), marks])
    return {"data": showcase_kit.dataset(seeds), "checks": checks}


if __name__ == "__main__":
    print(encode([probes(s) for s in [showcase_packets.SEEDS, (-7,), (0, 13)]]))
