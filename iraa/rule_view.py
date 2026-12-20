"""Describe choices made before the fieldwork run and their matched performance."""

from html import escape

from .presentation import fraction, model_name, table

_RULES = {
    "global": "One model",
    "by_skill": "By skill",
    "fastest": "Fastest",
    "by_claims": "Most done claims",
}


def _assignments(choices: dict) -> str:
    rows = []
    for skill in sorted(choices["global"]):
        labels = [choices[key][skill] for key in _RULES]
        cells = [
            f"<td>{model_name(label)}<br><small>{escape(label.partition('@')[2])}</small></td>"
            for label in labels
        ]
        rows.append((escape(skill.capitalize()), cells))
    return (
        "<details><summary>Which model did each rule choose?</summary>"
        "<p>The first two rules use verified pair counts across all tasks or within the skill. "
        "Fastest uses total time. Most done claims uses each skill’s claim count regardless of accuracy. "
        "All choices used the earlier study alone.</p>"
        + table(["Skill", *_RULES.values()], rows)
        + "</details>"
    )


def _scores(rules: dict, compact: bool) -> str:
    columns = ["Rule", "Pairs", "Cases", "False done"]
    if not compact:
        columns += ["Damage", "Time / pass", "Tokens / pass"]
    rows = []
    for key, name in _RULES.items():
        s = rules[key]
        claims = s["claims"]
        values = [
            fraction(s["pairs_verified"], s["pairs"]),
            fraction(s["verified"], s["planned"]),
            fraction(claims["false_done"], claims["done"]),
        ]
        if not compact:
            seconds = s["usage"]["seconds_per_verified"]
            tokens = s["usage"]["tokens_per_verified"]
            values.extend(
                [
                    str(s["integrity"]["trials_with_damage"]),
                    "n/a" if seconds is None else f"{seconds:.1f}s",
                    "n/a" if tokens is None else f"{tokens:,.0f}",
                ]
            )
        rows.append((name, [f"<td>{v}</td>" for v in values]))
    return table(columns, rows)


def routing(data: dict, compact: bool) -> str:
    heading = "<h2>Which routing rule worked on new tasks?</h2>"
    if data["status"] != "diagnostic_only":
        return heading + f"<p>Comparison withheld. {data['ungraded']} assignments lack evidence.</p>"
    contrast = next(row for row in data["contrasts"] if (row["left"], row["right"]) == ("by_skill", "global"))
    text = (
        heading
        + "<p>Each rule chose a worker before the new tasks ran. Both versions must pass to earn a pair. "
        "False done counts unsupported claims out of all completion claims.</p>"
        + _scores(data["rules"], compact)
        + f"<p>Compared with one model, choosing by skill won {contrast['wins']} workflows, "
        f"lost {contrast['losses']} and tied {contrast['ties']}. No live work was routed.</p>"
    )
    if compact:
        return text
    usage = data["measurement_usage"]
    return (
        text + f"<p>Testing every worker took {usage['calls']:,} calls and "
        f"{usage['elapsed_ms'] / 1000:,.1f} seconds of inference. Each row counts only the "
        "trials selected by that rule, including failed attempts. Damage counts affected cases.</p>"
        + _assignments(data["choices"])
        + "<h3>Each worker on the same new tasks</h3>"
    )
