"""Account for an unknown call using a separate, earlier receipt with the same input."""

from __future__ import annotations

import sqlite3
from dataclasses import astuple, dataclass

from .domain import digest
from .grant_budget import CONTEXT


@dataclass(frozen=True)
class Match:
    unknown: str
    measured: str
    effort: str
    input_sha256: str
    inputs: int
    outputs: int


def _validate(db: sqlite3.Connection, match: Match, maximum: int) -> tuple[int, int, str]:
    if (
        type(match.inputs) is not int
        or not 0 < match.inputs <= CONTEXT - maximum
        or type(match.outputs) is not int
        or not 0 <= match.outputs <= maximum
    ):
        raise ValueError("invalid reference usage")
    holds = db.execute(
        "SELECT id, status, effort FROM calls WHERE request_sha256=? AND status!='measured'",
        (match.unknown,),
    ).fetchall()
    if len(holds) != 1 or holds[0][1] not in ("http_400", "envelope") or holds[0][2] != match.effort:
        raise ValueError("expected a unique closed hold without a usage receipt")
    ticket, status, _ = holds[0]
    anchor = db.execute(
        """SELECT id FROM calls WHERE request_sha256=? AND status='measured' AND effort=?
        AND input_tokens=? AND output_tokens=? AND id < ? ORDER BY id LIMIT 1""",
        (match.measured, match.effort, match.inputs, match.outputs, ticket),
    ).fetchone()
    if not anchor:
        raise ValueError("missing prior measurement")
    if db.execute(
        """SELECT 1 FROM calls WHERE request_sha256 IN (?,?) AND status='measured' AND input_tokens!=?
        UNION ALL SELECT 1 FROM input_counts WHERE ticket=?""",
        (match.unknown, match.measured, match.inputs, ticket),
    ).fetchone():
        raise ValueError("conflicting or duplicate reservation bound")
    return ticket, anchor[0], status


def read(db: sqlite3.Connection, maximum: int) -> list[Match]:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='prior_inputs'").fetchone():
        return []
    rows = db.execute(
        """SELECT ticket, anchor, status, unknown_sha256, measured_sha256, effort, input_sha256,
        inputs, outputs, seal FROM prior_inputs ORDER BY ticket"""
    )
    result = []
    for ticket, anchor, status, *fields, seal in rows:
        match = Match(*fields)
        if digest([ticket, anchor, status, *fields]) != seal:
            raise ValueError("changed prior receipt link")
        if (ticket, anchor, status) != _validate(db, match, maximum):
            raise ValueError("prior receipt no longer matches the ledger")
        result.append(match)
    return result


def register(db: sqlite3.Connection, matches: list[Match], maximum: int) -> None:
    """Append proof links in one transaction. Neither original request is ever edited."""
    if not matches or db.execute("SELECT 1 FROM calls WHERE status='pending'").fetchone():
        raise ValueError("need matches and an idle generation ledger")
    if len({m.unknown for m in matches}) != len(matches):
        raise ValueError("a hold cannot be counted twice")
    previous = {m.unknown for m in read(db, maximum)}
    rows = []
    for match in matches:
        if match.unknown in previous:
            raise ValueError("prior receipt already registered")
        fields = (*_validate(db, match, maximum), *astuple(match))
        rows.append((*fields, digest(fields)))
    db.execute("""CREATE TABLE IF NOT EXISTS prior_inputs (
        ticket INTEGER PRIMARY KEY REFERENCES calls(id), anchor INTEGER NOT NULL REFERENCES calls(id),
        status TEXT NOT NULL, unknown_sha256 TEXT NOT NULL UNIQUE, measured_sha256 TEXT NOT NULL,
        effort TEXT NOT NULL, input_sha256 TEXT NOT NULL, inputs INTEGER NOT NULL, outputs INTEGER NOT NULL,
        seal TEXT NOT NULL)""")
    db.executemany("INSERT INTO prior_inputs VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
