"""Approved persistent memory repository with consent, expiry, search, export, and clear."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from shri.core.ports import Clock, SystemClock
from shri.memory.database import Database


@dataclass(frozen=True, slots=True)
class ApprovedFact:
    id: str
    category: str
    fact_key: str
    fact_value: str
    consent_at: datetime
    expires_at: datetime | None
    updated_at: datetime


class SqliteMemoryRepository:
    """SQLite-backed approved fact store (no unapproved screen text)."""

    def __init__(self, database: Database, clock: Clock | None = None) -> None:
        self._db = database
        self._clock = clock or SystemClock()

    def save_fact(
        self,
        *,
        category: str,
        fact_key: str,
        fact_value: str,
        expires_at: datetime | None = None,
    ) -> ApprovedFact:
        now = self._clock.now()
        fact_id = uuid.uuid4().hex[:12]
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO approved_facts (
                    id, category, fact_key, fact_value, consent_at, expires_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fact_id,
                    category,
                    fact_key,
                    fact_value,
                    now.isoformat(),
                    expires_at.isoformat() if expires_at else None,
                    now.isoformat(),
                ),
            )
        return ApprovedFact(
            id=fact_id,
            category=category,
            fact_key=fact_key,
            fact_value=fact_value,
            consent_at=now,
            expires_at=expires_at,
            updated_at=now,
        )

    def edit_fact(self, fact_id: str, new_value: str) -> bool:
        now = self._clock.now()
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                "UPDATE approved_facts SET fact_value = ?, updated_at = ? WHERE id = ?",
                (new_value, now.isoformat(), fact_id),
            )
            return cursor.rowcount > 0

    def delete_fact(self, fact_id: str) -> bool:
        with self._db.write_transaction() as conn:
            cursor = conn.execute("DELETE FROM approved_facts WHERE id = ?", (fact_id,))
            return cursor.rowcount > 0

    def search_facts(self, query: str = "") -> list[ApprovedFact]:
        now = self._clock.now()
        like = f"%{query.strip()}%"
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, category, fact_key, fact_value, consent_at, expires_at, updated_at
                FROM approved_facts
                WHERE fact_key LIKE ? OR fact_value LIKE ? OR category LIKE ?
                ORDER BY updated_at DESC
                """,
                (like, like, like),
            ).fetchall()
        results: list[ApprovedFact] = []
        for row in rows:
            exp = (
                datetime.fromisoformat(str(row["expires_at"]))
                if row["expires_at"] is not None
                else None
            )
            if exp is not None and exp <= now:
                continue
            results.append(
                ApprovedFact(
                    id=str(row["id"]),
                    category=str(row["category"]),
                    fact_key=str(row["fact_key"]),
                    fact_value=str(row["fact_value"]),
                    consent_at=datetime.fromisoformat(str(row["consent_at"])),
                    expires_at=exp,
                    updated_at=datetime.fromisoformat(str(row["updated_at"])),
                )
            )
        return results

    def export_all(self) -> list[dict[str, str | None]]:
        return [
            {
                "id": f.id,
                "category": f.category,
                "fact_key": f.fact_key,
                "fact_value": f.fact_value,
                "consent_at": f.consent_at.isoformat(),
                "expires_at": f.expires_at.isoformat() if f.expires_at else None,
                "updated_at": f.updated_at.isoformat(),
            }
            for f in self.search_facts("")
        ]

    def clear_all(self) -> int:
        with self._db.write_transaction() as conn:
            cursor = conn.execute("DELETE FROM approved_facts")
            return cursor.rowcount
