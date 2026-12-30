"""Minimal SQLite repositories for notes and reminders (Phase 02+)."""

from __future__ import annotations

import uuid
from datetime import datetime

from shri.core.ports import Clock, NoteRecord, ReminderRecord, SystemClock
from shri.memory.database import Database


class SqliteNoteRepository:
    """SQLite-backed note store."""

    def __init__(self, database: Database, clock: Clock | None = None) -> None:
        self._db = database
        self._clock = clock or SystemClock()

    def create(self, title: str, body: str) -> NoteRecord:
        now = self._clock.now()
        note_id = uuid.uuid4().hex[:12]
        now_iso = now.isoformat()
        with self._db.write_transaction() as conn:
            conn.execute(
                "INSERT INTO notes (id, title, body, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (note_id, title, body, now_iso, now_iso),
            )
        return NoteRecord(
            id=note_id,
            title=title,
            body=body,
            created_at=now,
            updated_at=now,
        )

    def list_all(self) -> list[NoteRecord]:
        with self._db.read_connection() as conn:
            rows = conn.execute(
                "SELECT id, title, body, created_at, updated_at FROM notes ORDER BY created_at DESC"
            ).fetchall()
        return [
            NoteRecord(
                id=str(row["id"]),
                title=str(row["title"]),
                body=str(row["body"]),
                created_at=datetime.fromisoformat(str(row["created_at"])),
                updated_at=datetime.fromisoformat(str(row["updated_at"])),
            )
            for row in rows
        ]

    def delete(self, note_id: str) -> bool:
        with self._db.write_transaction() as conn:
            cursor = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return cursor.rowcount > 0


class SqliteReminderRepository:
    """SQLite-backed reminder store with unique occurrence IDs."""

    def __init__(self, database: Database, clock: Clock | None = None) -> None:
        self._db = database
        self._clock = clock or SystemClock()

    def create(
        self,
        message: str,
        due_utc: datetime,
        timezone: str,
        recurrence_rule: str | None = None,
        occurrence_id: str | None = None,
    ) -> ReminderRecord:
        now = self._clock.now()
        reminder_id = uuid.uuid4().hex[:12]
        occ_id = occurrence_id or f"{reminder_id}:{due_utc.isoformat()}"
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO reminders (
                    id, occurrence_id, message, due_utc, timezone,
                    recurrence_rule, status, created_at, fired_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, NULL)
                """,
                (
                    reminder_id,
                    occ_id,
                    message,
                    due_utc.isoformat(),
                    timezone,
                    recurrence_rule,
                    now.isoformat(),
                ),
            )
        return ReminderRecord(
            id=reminder_id,
            occurrence_id=occ_id,
            message=message,
            due_utc=due_utc,
            timezone=timezone,
            recurrence_rule=recurrence_rule,
            status="pending",
            created_at=now,
            fired_at=None,
        )

    def list_pending(self) -> list[ReminderRecord]:
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, occurrence_id, message, due_utc, timezone,
                       recurrence_rule, status, created_at, fired_at
                FROM reminders
                WHERE status = 'pending'
                ORDER BY due_utc ASC
                """
            ).fetchall()
        return [
            ReminderRecord(
                id=str(row["id"]),
                occurrence_id=str(row["occurrence_id"]),
                message=str(row["message"]),
                due_utc=datetime.fromisoformat(str(row["due_utc"])),
                timezone=str(row["timezone"]),
                recurrence_rule=(
                    str(row["recurrence_rule"]) if row["recurrence_rule"] is not None else None
                ),
                status=str(row["status"]),
                created_at=datetime.fromisoformat(str(row["created_at"])),
                fired_at=(
                    datetime.fromisoformat(str(row["fired_at"]))
                    if row["fired_at"] is not None
                    else None
                ),
            )
            for row in rows
        ]

    def mark_fired(self, reminder_id: str, fired_at: datetime) -> bool:
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE reminders
                SET status = 'fired', fired_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (fired_at.isoformat(), reminder_id),
            )
            return cursor.rowcount > 0
