"""SQLite database connection management and versioned migrations."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from shri.config.settings import get_runtime_data_dir


@dataclass(frozen=True, slots=True)
class Migration:
    """Ordered, immutable database schema migration."""

    version: int
    name: str
    upgrade: Callable[[sqlite3.Connection], None]


def _migrate_0001_initial(conn: sqlite3.Connection) -> None:
    """Create initial tables for metadata, notes, reminders, and activity outcomes."""
    statements = (
        """
        CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS notes (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS reminders (
            id TEXT PRIMARY KEY,
            occurrence_id TEXT NOT NULL UNIQUE,
            message TEXT NOT NULL,
            due_utc TEXT NOT NULL,
            timezone TEXT NOT NULL,
            recurrence_rule TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            fired_at TEXT
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS activity_outcomes (
            id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            tool_id TEXT NOT NULL,
            status TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
    )
    for stmt in statements:
        conn.execute(stmt)


def _migrate_0002_memory_and_usage(conn: sqlite3.Connection) -> None:
    """Create tables for approved facts, preferences, projects, tasks, summaries, and usage."""
    statements = (
        """
        CREATE TABLE IF NOT EXISTS approved_facts (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            fact_key TEXT NOT NULL,
            fact_value TEXT NOT NULL,
            consent_at TEXT NOT NULL,
            expires_at TEXT,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            due_utc TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS conversation_summaries (
            id TEXT PRIMARY KEY,
            summary_text TEXT NOT NULL,
            consent_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS usage_logs (
            id TEXT PRIMARY KEY,
            provider_id TEXT NOT NULL,
            model_id TEXT NOT NULL,
            duration_ms REAL NOT NULL,
            estimated_cost_usd REAL,
            error_code TEXT,
            created_at TEXT NOT NULL
        );
        """,
    )
    for stmt in statements:
        conn.execute(stmt)


def _migrate_0003_workflows(conn: sqlite3.Connection) -> None:
    """Create table for saved parameterized workflow templates (no approvals/secrets)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS workflows (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            app_identity TEXT NOT NULL DEFAULT '',
            compatible_version TEXT NOT NULL DEFAULT '',
            parameters_json TEXT NOT NULL DEFAULT '[]',
            steps_json TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            invalidated_reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )


MIGRATIONS: tuple[Migration, ...] = (
    Migration(version=1, name="0001_initial", upgrade=_migrate_0001_initial),
    Migration(version=2, name="0002_memory_and_usage", upgrade=_migrate_0002_memory_and_usage),
    Migration(version=3, name="0003_workflows", upgrade=_migrate_0003_workflows),
)


class Database:
    """Single-writer SQLite database manager with transactional migrations."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (get_runtime_data_dir() / "shri.db")
        self._write_lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._path

    def _connect(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._path, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    @contextmanager
    def write_transaction(self) -> Iterator[sqlite3.Connection]:
        """Acquire the single-writer lock and run a SQLite transaction."""
        with self._write_lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
            finally:
                conn.close()

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        """Open a read-only-style connection for queries."""
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def migrate(self) -> int:
        """Apply all pending migrations idempotently and return current version."""
        with self.write_transaction() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                );
                """
            )
            rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
            applied = {int(row["version"]) for row in rows}
            now_iso = datetime.now(UTC).isoformat()

            for migration in MIGRATIONS:
                if migration.version in applied:
                    continue
                migration.upgrade(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (migration.version, migration.name, now_iso),
                )
                applied.add(migration.version)

            return max(applied, default=0)

    def current_version(self) -> int:
        """Return the highest applied migration version, or 0 if uninitialized."""
        if not self._path.exists():
            return 0
        with self.read_connection() as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
            if row is None:
                return 0
            ver_row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations"
            ).fetchone()
            return int(ver_row["v"]) if ver_row is not None else 0
