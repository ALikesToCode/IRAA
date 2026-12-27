"""Find the parts of a text that code can check: record ids, dates, times, class names, people and numbers."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import date, timedelta

MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
YEAR = r"(?:,?\s+(20\d\d))?"
ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
DAY_FIRST = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{MONTH}\b{YEAR}", re.IGNORECASE)
MONTH_FIRST = re.compile(rf"\b{MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b{YEAR}", re.IGNORECASE)
SLASHED = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b")
CLOCK = re.compile(r"\b(\d{1,2})[:.](\d\d)\s*(am|pm|a\.m\.|p\.m\.)?(?![\d])", re.IGNORECASE)
RECORD = re.compile(r"\b[A-Z]{1,4}-[A-Z0-9]+(?:-[A-Z0-9]+)*\b")
BUS = re.compile(r"(?<![a-z0-9])(?:TR-|bus[\s_-]*)(\d+)(?!\w)", re.IGNORECASE)
CLASS = re.compile(r"\b[6-8][A-D]\b")
TITLED = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+([A-Z][a-z]+)(?:\s+([A-Z][a-z]+))?")
NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?!\w)")
REFUSAL = re.compile(  # "do_not_contact" holds the word "not", so an underscore ends a word here.
    r"(?<![a-z])(?:not|no|never|avoid|cannot|blocked|barred|restricted|except"
    r"|other[ _-]than|rather[ _-]than|instead[ _-]of)(?![a-z])"
    r"|n['’]t\b",
    re.IGNORECASE,
)
ABSENT = re.compile(r"\b(?:not (?:in|on|found|listed)|no (?:record|note|entry))\b", re.IGNORECASE)
EARLIER = re.compile(
    r"\b(?:previous(?:ly)?|earlier|former(?:ly)?|old|older|original(?:ly)?|before|was"
    r"|supersede[sd]|replace[sd]|newer\s+than)\b",
    re.IGNORECASE,
)
CORRECTS = re.compile(
    r"\b(?:correct(?:s|ed|ing|ion|ions)?|disregard|mistakes?|wrong(?:ly)?|sorry)\b", re.IGNORECASE
)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SPOKEN_DAY = re.compile(rf"\b(yesterday|tomorrow|{'|'.join(WEEKDAYS)})\b", re.IGNORECASE)
TODAY = re.compile(r"\btoday\b", re.IGNORECASE)
ALLOWED = re.compile(r"\b(?:not|no longer)\s+(?:blocked|barred|restricted)\b", re.IGNORECASE)
CLAUSE = re.compile(  # Inside a fact or sentence: what a word like "not" can reach.
    r"[;,.!?](?<!Mr\.)(?<!Mrs\.)(?<!Ms\.)(?<!Dr\.)\s+|\n|[—–]|\b(?:but|and|so)\b", re.IGNORECASE
)
SENTENCE = re.compile(r"(?<=[.!?;])(?<!Mr\.)(?<!Mrs\.)(?<!Ms\.)(?<!Dr\.)\s+|\n")


def leaves(value: object) -> Iterator[str]:
    """Every key and value inside a record, as text."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from leaves(v)
    elif isinstance(value, list | tuple):
        for v in value:
            yield from leaves(v)
    else:
        yield str(value)


class Names:
    """People by full name, and by one name when only one person has it."""

    def __init__(self, people: Iterable[tuple[str, str]]):
        self.full = {name.lower(): id for id, name in people}
        count = Counter(w for name in self.full for w in name.split())
        self.words = set(count)
        self.single = {w: id for name, id in self.full.items() for w in name.split() if count[w] == 1}
        both = sorted(self.full, key=len, reverse=True)
        self.pattern = re.compile(r"\b(" + "|".join(map(re.escape, both or ["\0"])) + r")\b", re.IGNORECASE)


def people(records: Iterable[dict]) -> Names:
    rows = []
    for r in records:
        if r["kind"] in ("staff", "pupil"):
            rows.append((r["id"], r["fields"]["name"]))
            rows += [(g["id"], g["name"]) for g in r["fields"].get("guardians", ())]
    return Names(rows)


def clock(hour: int, minute: int, half: str | None) -> str:
    half = (half or "").lower()[:1]
    if hour < 12 and (half == "p" or (not half and hour < 7)):  # A bare 3:25 is an afternoon bus.
        hour += 12
    return f"{hour:02d}:{minute:02d}"


def parts(text: str, names: Names) -> set[str]:
    """The checkable parts, each in one standard form, so 29 Jan and 2027-01-29 are equal."""
    found: set[str] = set()

    def take(pattern: re.Pattern, form) -> None:
        nonlocal text

        def swap(m: re.Match) -> str:
            value = form(m)
            if value is None:
                return m.group()
            found.add(value)
            return " | "  # Not a space, or "Mr. Rafiq Jadhav Monday" would hold a Mr. Monday.

        text = pattern.sub(swap, text)

    def date(year: str | None, month: str, day: str) -> str:
        number = MONTHS[month[:3].lower()] if month[:1].isalpha() else int(month)
        return f"{year or 2027}-{number:02d}-{int(day):02d}"

    take(RECORD, lambda m: m.group())  # First, so that "P-15 may" is a pupil and not a day in May.
    take(ISO, lambda m: m.group())
    take(DAY_FIRST, lambda m: date(m[3], m[2], m[1]))
    take(MONTH_FIRST, lambda m: date(m[3], m[1], m[2]))
    take(SLASHED, lambda m: date(m[3], m[2], m[1]))
    take(CLOCK, lambda m: clock(int(m[1]), int(m[2]), m[3]) if int(m[1]) < 24 and int(m[2]) < 60 else None)
    take(CLASS, lambda m: m.group())
    take(names.pattern, lambda m: names.full[m.group().lower()])
    take(TITLED, lambda m: _titled(m, names))
    for word in re.findall(r"\b[A-Z][a-z]+\b", text):
        if word.lower() in names.single:
            found.add(names.single[word.lower()])
    take(
        NUMBER, lambda m: f"{float(m.group().replace(',', '')):g}" if m.group()[-1] != "," else m.group()[:-1]
    )
    return found


def spoken_days(text: str, day: str) -> set[str]:
    """What "tomorrow" or "Monday" can mean in a mail: for a weekday, the last one and the next one."""
    if not day:
        return set()
    today, steps = date.fromisoformat(day), set()
    for word in (w.lower() for w in SPOKEN_DAY.findall(text)):
        if word in WEEKDAYS:
            back = (today.weekday() - WEEKDAYS.index(word)) % 7
            steps |= {-back, 7 - back}
        else:
            steps.add(1 if word == "tomorrow" else -1)
    return {(today + timedelta(days=n)).isoformat() for n in steps}


def _titled(m: re.Match, names: Names) -> str | None:
    words = [w.lower() for w in m.groups() if w]
    known = [names.single[w] for w in words if w in names.single]
    if known:
        return known[-1]
    return None if any(w in names.words for w in words) else f"unknown:{words[-1]}"
