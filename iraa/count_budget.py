"""Keep usage receipts separate from conservative bounds for lost connections."""

from __future__ import annotations

import sqlite3

from . import prior_inputs
from .domain import digest
from .grant_budget import CONTEXT, Budget
from .protocol import Query

MAX_GENERATION = 128_000
ELIGIBLE = ("transport", "deadline")


def _exists(db: sqlite3.Connection) -> bool:
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='input_counts'").fetchone()
    )


def _bounds(db: sqlite3.Connection) -> dict:
    observed = closed = pending = controls = bounded_inputs = 0
    # The original calls table keeps every status and token receipt unchanged.
    for ticket, signature, fingerprint, tokens, seal, original, status, billed in db.execute("""
            SELECT k.ticket, k.request_sha256, k.count_sha256, k.inputs, k.seal,
                   c.request_sha256, c.status, c.input_tokens
            FROM input_counts k LEFT JOIN calls c ON k.ticket = c.id ORDER BY k.ticket"""):
        if original != signature or status not in (*ELIGIBLE, "measured"):
            raise ValueError("unexpected input count target")
        controls += int(status == "measured")
        if tokens is None:
            pending += 1
            continue
        if type(tokens) is not int or tokens < 1 or tokens + MAX_GENERATION > CONTEXT:
            raise ValueError("unsafe provider input count")
        if seal != digest([ticket, signature, fingerprint, tokens, status]):
            raise ValueError("changed input count receipt")
        if status == "measured":
            if billed != tokens:
                raise ValueError("input count control mismatch")
        else:
            closed += 1
            bounded_inputs += tokens
        observed += tokens
    if controls != 1:
        raise ValueError("expected one measured input count control")
    return {
        "bounded_calls": closed,
        "count_inputs": observed,
        "pending_counts": pending,
        "bounded_inputs": bounded_inputs,
    }


class FullReservationBudget(Budget):
    """Keep the original full-context holds on ledgers without input counts."""

    @staticmethod
    def _totals(db: sqlite3.Connection) -> dict:
        # Recheck inside each reservation transaction in case calibration started after preflight.
        if _exists(db):
            raise ValueError("this ledger has input counts, supply --proof with every receipt")
        return Budget._totals(db)


class CountedBudget(Budget):
    """Use an exact input count plus the model's entire output window on eligible calls."""

    @staticmethod
    def _totals(db: sqlite3.Connection) -> dict:
        base = Budget._totals(db)
        if not _exists(db):
            return base
        extra = _bounds(db)
        bounded = extra["bounded_calls"]
        links = prior_inputs.read(db, MAX_GENERATION)
        linked = sum(m.inputs + MAX_GENERATION for m in links)
        # Charge every counting request at its full input size as a precaution.
        remote = extra["bounded_inputs"] + bounded * MAX_GENERATION
        other = base["held"] - (bounded + len(links)) * CONTEXT
        counting = extra["count_inputs"] + extra["pending_counts"] * CONTEXT
        held = remote + other + counting + linked
        return {
            **base,
            **extra,
            "prior_calls": len(links),
            "prior_holds": linked,
            "full_context_holds": other,
            "bounded_holds": remote,
            "counting_holds": counting,
            "held": held,
            "remaining": base["limit"] - base["measured"] - held,
        }

    def control(self, request: Query, fingerprint: str, tokens: int, *, pending: bool = False) -> int:
        """Bind one calibration count to a measured generation receipt."""
        with self._transaction() as db:
            if _exists(db):
                raise ValueError("count control already registered")
            self._require_context(db)
            row = db.execute(
                """SELECT id FROM calls WHERE status='measured' AND request_sha256=?
                AND effort=? AND input_tokens=? ORDER BY id LIMIT 1""",
                (request.signature, request.actor.effort, tokens),
            ).fetchone()
            if not row or type(tokens) is not int or not 0 < tokens <= CONTEXT - MAX_GENERATION:
                raise ValueError("control has no matching usage")
            if db.execute(
                "SELECT 1 FROM calls WHERE request_sha256=? AND status!='measured'", (request.signature,)
            ).fetchone():
                raise ValueError("control must contain only measured requests")
            seal = digest([row[0], request.signature, fingerprint, tokens, "measured"])
            db.execute("""CREATE TABLE input_counts (
                ticket INTEGER PRIMARY KEY REFERENCES calls(id),
                request_sha256 TEXT NOT NULL UNIQUE, count_sha256 TEXT NOT NULL,
                inputs INTEGER, seal TEXT)""")
            db.execute(
                "INSERT INTO input_counts VALUES (?,?,?,?,?)",
                (
                    row[0],
                    request.signature,
                    fingerprint,
                    None if pending else tokens,
                    None if pending else seal,
                ),
            )
            return row[0]

    def eligible(self) -> dict[str, int]:
        with self._transaction() as db:
            if not _exists(db):
                raise ValueError("register a measured control first")
            if _bounds(db)["pending_counts"]:
                raise ValueError("unknown count response, preserve the reservation")
            return dict(
                db.execute("""SELECT c.request_sha256, c.id FROM calls c
                LEFT JOIN input_counts k ON k.ticket=c.id
                WHERE c.status IN ('transport','deadline') AND k.ticket IS NULL
                AND NOT EXISTS (SELECT 1 FROM calls d WHERE d.request_sha256=c.request_sha256
                    AND d.status NOT IN ('measured','deadline','transport'))""")
            )

    def begin_count(self, ticket: int, request: Query, fingerprint: str) -> None:
        with self._transaction() as db:
            self._require_context(db)
            if not _exists(db) or _bounds(db)["pending_counts"]:
                raise ValueError("input count control missing or count pending")
            rows = db.execute(
                """SELECT id, status, effort FROM calls
                WHERE request_sha256=? AND status!='measured'""",
                (request.signature,),
            ).fetchall()
            if len(rows) != 1 or rows[0] not in [(ticket, s, request.actor.effort) for s in ELIGIBLE]:
                raise ValueError("only a unique lost connection may be counted")
            db.execute(
                "INSERT INTO input_counts VALUES (?,?,?,NULL,NULL)", (ticket, request.signature, fingerprint)
            )

    def finish_count(self, ticket: int, tokens: int) -> None:
        if type(tokens) is not int or not 0 < tokens <= CONTEXT - MAX_GENERATION:
            raise ValueError("unexpected input count")
        with self._transaction() as db:
            row = db.execute(
                """SELECT c.request_sha256, k.count_sha256, c.status
                FROM calls c JOIN input_counts k ON k.ticket=c.id
                WHERE k.ticket=? AND k.inputs IS NULL AND c.request_sha256=k.request_sha256""",
                (ticket,),
            ).fetchone()
            if not row or row[2] not in (*ELIGIBLE, "measured"):
                raise ValueError("no such open count")
            if db.execute(
                """SELECT 1 FROM calls WHERE request_sha256=?
                    AND status='measured' AND input_tokens!=?""",
                (row[0], tokens),
            ).fetchone():
                raise ValueError("count disagrees with a prior usage receipt")
            seal = digest([ticket, row[0], row[1], tokens, row[2]])
            db.execute("UPDATE input_counts SET inputs=?, seal=? WHERE ticket=?", (tokens, seal, ticket))

    def link_prior(self, matches: list[prior_inputs.Match]) -> None:
        with self._transaction() as db:
            if not _exists(db) or _bounds(db)["pending_counts"]:
                raise ValueError("require an input count control and no pending counts")
            prior_inputs.register(db, matches, MAX_GENERATION)

    def prior(self) -> list[prior_inputs.Match]:
        with self._transaction() as db:
            return prior_inputs.read(db, MAX_GENERATION)

    def proofs(self) -> dict[str, tuple[int, str, int | None]]:
        with self._transaction() as db:
            if not _exists(db):
                return {}
            _bounds(db)
            return {
                key: (ticket, fingerprint, tokens)
                for key, ticket, fingerprint, tokens in db.execute(
                    "SELECT request_sha256, ticket, count_sha256, inputs FROM input_counts ORDER BY ticket"
                )
            }
