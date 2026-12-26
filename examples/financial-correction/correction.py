"""Correct an extracted financial value, once, and only as an analyst approved it.

The change is in our own database, so we can record "action X was done" in the same
transaction. Afterwards that record answers every question about the outcome, also when this
process dies before it tells Atlas.
"""

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import timedelta

from atlas import Action, Atlas, Resource

SCHEMA = """
CREATE TABLE IF NOT EXISTS financial_fields (id TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS processed_actions (
    action_id TEXT PRIMARY KEY,
    result_hash TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Correction:
    """Everything that the analyst needs to see is part of what they approve."""

    id: str
    field: str
    old_value: str
    new_value: str
    document: str
    page: int
    quote: str


class ValueChangedError(Exception):
    """The field no longer has the value that the analyst saw."""


class Fields:
    def __init__(self, path: str) -> None:
        self._path = path
        with closing(self._connect()) as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=10)

    def apply(self, action: Action, correction: Correction) -> str:
        """Change the value and remember the action, in one transaction."""
        result = json.dumps(asdict(correction), sort_keys=True)
        result_hash = hashlib.sha256(result.encode()).hexdigest()
        with closing(self._connect()) as db, db:
            changed = db.execute(
                "UPDATE financial_fields SET value = ? WHERE id = ? AND value = ?",
                (correction.new_value, correction.field, correction.old_value),
            )
            if changed.rowcount != 1:
                raise ValueChangedError
            # The primary key refuses a second time, whatever else goes wrong.
            db.execute(
                "INSERT INTO processed_actions VALUES (?, ?)", (str(action.id), result_hash)
            )
        return result_hash

    # The change takes milliseconds and starts only while the lease is valid, so after half a
    # minute no process can still be about to commit it.
    absence_proven_after = timedelta(seconds=30)

    async def find(self, action: Action, idempotency_key: str) -> str | None:
        """Tell Atlas what became of an action (atlas.ProviderLookup)."""
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT result_hash FROM processed_actions WHERE action_id = ?",
                (str(action.id),),
            ).fetchone()
        return row and row[0]


async def correct(atlas: Atlas, fields: Fields, correction: Correction) -> None:
    """Raises atlas.ApprovalPendingError until an analyst has approved; then call it again."""
    async with atlas.action(
        name="financial_field.update",
        operation_key=f"correction:{correction.id}",
        agent="extraction-agent",
        resource=Resource("financial_field", correction.field),
        input=asdict(correction),
    ) as attempt:
        if not attempt.lease_is_valid:
            attempt.mark_not_applied(reason="Too late to start", retriable=True)
            return
        try:
            result = fields.apply(attempt.action, correction)
        except ValueChangedError:
            attempt.mark_not_applied(reason="The value changed meanwhile", retriable=False)
            raise
        attempt.mark_applied(provider_reference=result)
