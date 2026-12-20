"""Reserve one maximum context before every grant call, then settle from provider usage."""

from __future__ import annotations

import os
import sqlite3
import stat
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path

CAP = 100_000_000
CONTEXT = 1_050_000


def _tokens(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid provider token usage")
    return value


class Budget:
    def __init__(self, workspace: Path):
        self.path = workspace / "runs" / "grant-usage.sqlite3"

    def initialize(self) -> None:
        parent = self.path.parent
        if parent.is_symlink():
            raise ValueError("expected a plain runs directory")
        parent.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with self._transaction() as db:
            db.execute("""CREATE TABLE calls (
                id INTEGER PRIMARY KEY,
                request_sha256 TEXT NOT NULL,
                effort TEXT NOT NULL,
                status TEXT NOT NULL,
                input_tokens INTEGER,
                output_tokens INTEGER,
                CHECK ((input_tokens IS NULL AND output_tokens IS NULL AND status != 'measured') OR
                       (typeof(input_tokens) = 'integer' AND typeof(output_tokens) = 'integer' AND
                        input_tokens > 0 AND output_tokens >= 0 AND status = 'measured'))
            )""")

    @contextmanager
    def _transaction(self) -> Generator[sqlite3.Connection]:
        meta = self.path.lstat()
        if (
            self.path.parent.is_symlink()
            or not stat.S_ISREG(meta.st_mode)
            or meta.st_nlink != 1
            or meta.st_uid != os.getuid()
            or meta.st_mode & 0o077
        ):
            raise ValueError("expected a private grant ledger")
        uri = self.path.absolute().as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _totals(db: sqlite3.Connection) -> dict:
        used_in, used_out, unknown = db.execute(
            """SELECT COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0),
                      COUNT(*) - COUNT(input_tokens + output_tokens) FROM calls"""
        ).fetchone()
        return {
            "limit": CAP,
            "input_tokens": used_in,
            "output_tokens": used_out,
            "measured": used_in + used_out,
            "held": unknown * CONTEXT,
            "remaining": CAP - used_in - used_out - unknown * CONTEXT,
        }

    def status(self) -> dict:
        with self._transaction() as db:
            counts = dict(db.execute("SELECT status, COUNT(*) FROM calls GROUP BY status"))
            return {**self._totals(db), "calls": counts}

    def check_room(self) -> None:
        with self._transaction() as db:
            self._require_context(db)

    def _require_context(self, db: sqlite3.Connection) -> None:
        if self._totals(db)["remaining"] < CONTEXT:
            raise ValueError("insufficient room for another full context in the grant budget")

    def reserve(self, signature: str, effort: str) -> int:
        with self._transaction() as db:
            self._require_context(db)
            cursor = db.execute(
                "INSERT INTO calls(request_sha256, effort, status) VALUES (?, ?, 'pending')",
                (signature, effort),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def settle(self, ticket: int, usage: object, maximum: int) -> tuple[int, int]:
        if not isinstance(usage, dict):
            raise TypeError("missing provider token usage")
        inputs, outputs, total = (
            _tokens(usage.get(k)) for k in ("input_tokens", "output_tokens", "total_tokens")
        )
        if inputs < 1 or outputs > maximum or total != inputs + outputs or total > CONTEXT:
            raise ValueError("invalid provider token usage")
        with self._transaction() as db:
            updated = db.execute(
                """UPDATE calls SET input_tokens=?, output_tokens=?, status='measured'
                   WHERE id=? AND status='pending'""",
                (inputs, outputs, ticket),
            )
            if updated.rowcount != 1:
                raise ValueError("unknown or settled grant reservation")
        return inputs, outputs

    def hold(self, ticket: int, reason: str) -> None:
        # No error body or model content belongs in the ledger.
        if reason not in {"deadline", "transport", "envelope"} and not (
            reason.startswith("http_") and len(reason) == 8 and reason[5:].isdigit()
        ):
            raise ValueError("unexpected reservation status")
        with self._transaction() as db:
            db.execute("UPDATE calls SET status=? WHERE id=? AND status='pending'", (reason, ticket))
