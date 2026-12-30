"""Narrow Protocol interfaces owned by core and implemented by adapters."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from shri.core.models import ProviderCapability, ProviderEvent, ProviderRequest


class Clock(Protocol):
    """Injectable time source for deterministic testing."""

    def now(self) -> datetime: ...


class SystemClock:
    """Production UTC clock."""

    def now(self) -> datetime:
        return datetime.now(UTC)


@dataclass(frozen=True, slots=True, repr=False)
class OcrResult:
    """Extracted text from an approved screen crop."""

    text: str
    language: str | None


class TextReader(Protocol):
    """Local OCR or UI text extractor contract."""

    async def read(self, approved_crop: bytes) -> OcrResult: ...


@dataclass(frozen=True, slots=True)
class NoteRecord:
    """Persisted note record."""

    id: str
    title: str
    body: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ReminderRecord:
    """Persisted reminder record."""

    id: str
    occurrence_id: str
    message: str
    due_utc: datetime
    timezone: str
    recurrence_rule: str | None
    status: str
    created_at: datetime
    fired_at: datetime | None = None


class NoteRepository(Protocol):
    """Storage contract for notes."""

    def create(self, title: str, body: str) -> NoteRecord: ...
    def list_all(self) -> list[NoteRecord]: ...
    def delete(self, note_id: str) -> bool: ...


class ReminderRepository(Protocol):
    """Storage contract for reminders."""

    def create(
        self,
        message: str,
        due_utc: datetime,
        timezone: str,
        recurrence_rule: str | None = None,
    ) -> ReminderRecord: ...

    def list_pending(self) -> list[ReminderRecord]: ...
    def mark_fired(self, reminder_id: str, fired_at: datetime) -> bool: ...


class IntelligenceProvider(Protocol):
    """Provider-independent intelligence contract."""

    @property
    def capabilities(self) -> ProviderCapability: ...

    async def health(self) -> tuple[bool, str]: ...

    def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]: ...

    async def cancel(self, request_id: str) -> None: ...

    async def close(self) -> None: ...
