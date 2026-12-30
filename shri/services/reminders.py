"""Reminder scheduling, missed-reminder summary, and recurrence service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from shri.core.ports import Clock, ReminderRecord, SystemClock
from shri.memory.repositories.local_store import SqliteReminderRepository


@dataclass(frozen=True, slots=True)
class DueReminderBatch:
    """Due and missed reminders evaluated at a given clock instant."""

    due_now: list[ReminderRecord]
    missed_summary: str | None


class ReminderService:
    """Evaluates SQLite reminders with occurrence deduplication and recurrence."""

    def __init__(
        self,
        repo: SqliteReminderRepository,
        clock: Clock | None = None,
    ) -> None:
        self._repo = repo
        self._clock = clock or SystemClock()

    def poll_due(self, *, is_resume: bool = False) -> DueReminderBatch:
        """Return reminders due at or before now, marking each fired once."""
        now = self._clock.now()
        pending = self._repo.list_pending()
        due_items: list[ReminderRecord] = []
        missed_items: list[ReminderRecord] = []

        for rem in pending:
            if rem.due_utc <= now:
                marked = self._repo.mark_fired(rem.id, now)
                if not marked:
                    continue
                if is_resume and (now - rem.due_utc) > timedelta(minutes=2):
                    missed_items.append(rem)
                else:
                    due_items.append(rem)

                if rem.recurrence_rule == "daily":
                    next_due = rem.due_utc + timedelta(days=1)
                    self._repo.create(
                        message=rem.message,
                        due_utc=next_due,
                        timezone=rem.timezone,
                        recurrence_rule="daily",
                        occurrence_id=f"{rem.id}:{next_due.isoformat()}",
                    )
                elif rem.recurrence_rule == "weekly":
                    next_due = rem.due_utc + timedelta(weeks=1)
                    self._repo.create(
                        message=rem.message,
                        due_utc=next_due,
                        timezone=rem.timezone,
                        recurrence_rule="weekly",
                        occurrence_id=f"{rem.id}:{next_due.isoformat()}",
                    )

        summary: str | None = None
        if missed_items:
            titles = ", ".join(r.message for r in missed_items[:5])
            summary = (
                f"Missed {len(missed_items)} reminder(s) while laptop was off/asleep: {titles}."
            )
        return DueReminderBatch(due_now=due_items, missed_summary=summary)
