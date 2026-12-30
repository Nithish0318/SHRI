"""Reversible file operations restricted to user-approved roots (no deletion)."""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from shri.core.errors import ErrorCode, ShriError

_RESERVED_WINDOWS_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True, slots=True)
class FileJournalEntry:
    """Single reversible file operation recorded for undo."""

    op: str  # "create" | "move" | "copy" | "rename"
    src: Path | None
    dst: Path
    dst_hash_after: str


@dataclass(slots=True)
class SafeFileManager:
    """Performs approved-root file operations with journaling and reverse-order undo."""

    approved_roots: list[Path]
    journal: list[FileJournalEntry] = field(default_factory=list)

    def _resolve_approved(self, target: Path) -> Path:
        if target.stem.upper() in _RESERVED_WINDOWS_NAMES:
            raise ShriError(
                ErrorCode.PERMISSION_DENIED,
                f"Reserved Windows filename rejected: {target.name}",
            )
        # Check for symlink/junction on existing components before resolving
        for part in [target, *target.parents]:
            if part.exists() and (part.is_symlink() or os.path.islink(part)):
                raise ShriError(
                    ErrorCode.PERMISSION_DENIED,
                    f"Symlink/junction escape rejected: {part}",
                )
        resolved = target.resolve(strict=False)
        for root in self.approved_roots:
            root_resolved = root.resolve(strict=False)
            try:
                resolved.relative_to(root_resolved)
                return resolved
            except ValueError:
                continue
        raise ShriError(
            ErrorCode.PERMISSION_DENIED,
            f"Path '{target}' is outside user-approved folders.",
        )

    def create_file(self, path: Path, content: str) -> FileJournalEntry:
        dst = self._resolve_approved(path)
        if dst.exists():
            raise ShriError(ErrorCode.VALIDATION_FAILED, f"Collision: {dst.name} already exists.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
        entry = FileJournalEntry(op="create", src=None, dst=dst, dst_hash_after=file_sha256(dst))
        self.journal.append(entry)
        return entry

    def move_file(self, src_path: Path, dst_path: Path) -> FileJournalEntry:
        src = self._resolve_approved(src_path)
        dst = self._resolve_approved(dst_path)
        if not src.exists():
            raise ShriError(ErrorCode.NOT_FOUND, f"Source not found: {src.name}")
        if dst.exists():
            raise ShriError(ErrorCode.VALIDATION_FAILED, f"Collision: {dst.name} already exists.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(src), str(dst))
        except OSError as exc:
            raise ShriError(
                ErrorCode.PERMISSION_DENIED,
                f"Skipped locked or inaccessible file {src.name}: {type(exc).__name__}",
            ) from exc
        entry = FileJournalEntry(op="move", src=src, dst=dst, dst_hash_after=file_sha256(dst))
        self.journal.append(entry)
        return entry

    def copy_file(self, src_path: Path, dst_path: Path) -> FileJournalEntry:
        src = self._resolve_approved(src_path)
        dst = self._resolve_approved(dst_path)
        if not src.exists():
            raise ShriError(ErrorCode.NOT_FOUND, f"Source not found: {src.name}")
        if dst.exists():
            raise ShriError(ErrorCode.VALIDATION_FAILED, f"Collision: {dst.name} already exists.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))
        entry = FileJournalEntry(op="copy", src=src, dst=dst, dst_hash_after=file_sha256(dst))
        self.journal.append(entry)
        return entry

    def undo_last_batch(self) -> tuple[int, list[str]]:
        """Undo journaled operations in reverse order after checking for intervening edits."""
        undone = 0
        skipped: list[str] = []
        while self.journal:
            entry = self.journal.pop()
            if not entry.dst.exists():
                skipped.append(f"missing:{entry.dst.name}")
                continue
            if file_sha256(entry.dst) != entry.dst_hash_after:
                skipped.append(f"modified:{entry.dst.name}")
                continue
            if entry.op == "move" and entry.src is not None:
                if entry.src.exists():
                    skipped.append(f"collision:{entry.src.name}")
                    continue
                shutil.move(str(entry.dst), str(entry.src))
                undone += 1
            elif entry.op in {"create", "copy"}:
                entry.dst.unlink()
                undone += 1
        return undone, skipped
