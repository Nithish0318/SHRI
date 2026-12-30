"""APScheduler-backed background reminder polling runner."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress

from shri.services.notifications import NotificationService
from shri.services.reminders import DueReminderBatch, ReminderService


class ReminderSchedulerRunner:
    """Runs ReminderService.poll_due on a bounded APScheduler interval."""

    def __init__(
        self,
        *,
        reminder_service: ReminderService,
        notifications: NotificationService,
        on_due: Callable[[DueReminderBatch], None] | None = None,
    ) -> None:
        self._service = reminder_service
        self._notifications = notifications
        self._on_due = on_due
        self._scheduler: object | None = None

    def start(self, interval_seconds: int = 30) -> bool:
        if self._scheduler is not None:
            return True
        try:
            from apscheduler.schedulers.background import BackgroundScheduler

            # Fire missed-reminder summary once on startup/resume.
            initial = self._service.poll_due(is_resume=True)
            if initial.missed_summary:
                self._notifications.notify("SHRI Reminders", initial.missed_summary)
            if self._on_due is not None and (initial.due_now or initial.missed_summary):
                self._on_due(initial)

            sched = BackgroundScheduler(daemon=True)
            sched.add_job(self._tick, "interval", seconds=interval_seconds, id="shri_reminders")
            sched.start()
            self._scheduler = sched
            return True
        except Exception:
            self._scheduler = None
            return False

    def _tick(self) -> None:
        batch = self._service.poll_due(is_resume=False)
        for rem in batch.due_now:
            self._notifications.notify("SHRI Reminder", rem.message)
        if self._on_due is not None and batch.due_now:
            self._on_due(batch)

    def stop(self) -> None:
        if self._scheduler is not None:
            with suppress(Exception):
                self._scheduler.shutdown(wait=False)  # type: ignore[attr-defined]
            self._scheduler = None
