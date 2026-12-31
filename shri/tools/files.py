"""Reversible file operations restricted to user-approved roots (no deletion)."""

from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import Field

from shri.core.cancellation import checkpoint
from shri.core.errors import ErrorCode, ShriError
from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec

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
        checkpoint()
        dst.parent.mkdir(parents=True, exist_ok=True)
        checkpoint()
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
        checkpoint()
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            checkpoint()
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
        checkpoint()
        dst.parent.mkdir(parents=True, exist_ok=True)
        checkpoint()
        shutil.copy2(str(src), str(dst))
        entry = FileJournalEntry(op="copy", src=src, dst=dst, dst_hash_after=file_sha256(dst))
        self.journal.append(entry)
        return entry

    def rename_file(self, src_path: Path, new_name: str) -> FileJournalEntry:
        src = self._resolve_approved(src_path)
        if "/" in new_name or "\\" in new_name:
            raise ShriError(ErrorCode.VALIDATION_FAILED, "Rename target must be a filename.")
        dst = self._resolve_approved(src.parent / new_name)
        if not src.exists():
            raise ShriError(ErrorCode.NOT_FOUND, f"Source not found: {src.name}")
        if dst.exists():
            raise ShriError(ErrorCode.VALIDATION_FAILED, f"Collision: {dst.name} already exists.")
        checkpoint()
        shutil.move(str(src), str(dst))
        entry = FileJournalEntry(op="rename", src=src, dst=dst, dst_hash_after=file_sha256(dst))
        self.journal.append(entry)
        return entry

    def organize_folder(
        self, folder_path: Path, *, dry_run: bool = False
    ) -> tuple[list[tuple[Path, Path]], list[str]]:
        """Organize files in folder_path by extension category, skipping collisions."""
        folder = self._resolve_approved(folder_path)
        if not folder.is_dir():
            raise ShriError(ErrorCode.NOT_FOUND, f"Folder not found: {folder.name}")
        category_map = {
            ".pdf": "Documents",
            ".docx": "Documents",
            ".doc": "Documents",
            ".txt": "Documents",
            ".md": "Documents",
            ".xlsx": "Spreadsheets",
            ".xls": "Spreadsheets",
            ".csv": "Spreadsheets",
            ".png": "Images",
            ".jpg": "Images",
            ".jpeg": "Images",
            ".webp": "Images",
            ".mp3": "Audio",
            ".wav": "Audio",
            ".mp4": "Video",
        }
        planned: list[tuple[Path, Path]] = []
        skipped: list[str] = []
        for item in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
            if item.is_dir() or item.is_symlink():
                continue
            bucket = category_map.get(item.suffix.lower(), "Other")
            dst = folder / bucket / item.name
            if dst.exists():
                skipped.append(f"collision:{item.name}")
                continue
            planned.append((item, dst))
            if not dry_run:
                try:
                    self.move_file(item, dst)
                except ShriError as exc:
                    skipped.append(f"error:{item.name}:{exc.code}")
        return planned, skipped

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
                checkpoint()
                shutil.move(str(entry.dst), str(entry.src))
                undone += 1
            elif entry.op in {"create", "copy"}:
                checkpoint()
                entry.dst.unlink()
                undone += 1
        return undone, skipped


class SearchFilesArgs(StrictToolArgs):
    """Arguments for searching files within user-approved directories."""

    query: str = Field(min_length=1, max_length=120)
    limit: int = Field(default=20, ge=1, le=50)


def build_search_files_tool(
    get_approved_roots: Callable[[], list[Path]],
) -> ToolSpec:
    """Create a Level 1 read-only file search tool restricted to approved folders."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, SearchFilesArgs)
        return f"Search approved folders for '{args.query}'"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, SearchFilesArgs)
        roots = get_approved_roots()
        if not roots:
            return (
                ActionStatus.VERIFIED,
                "no_approved_folders",
                "No approved folders configured yet.",
            )
        needle = args.query.lower()
        matches: list[str] = []
        for root in roots:
            resolved_root = root.resolve(strict=False)
            if not resolved_root.exists() or not resolved_root.is_dir():
                continue
            for item in resolved_root.rglob("*"):
                if item.is_symlink():
                    continue
                if needle in item.name.lower():
                    matches.append(str(item))
                    if len(matches) >= args.limit:
                        break
            if len(matches) >= args.limit:
                break
        if not matches:
            return ActionStatus.VERIFIED, "search_empty", f"No files matching '{args.query}'."
        return (
            ActionStatus.VERIFIED,
            f"matches={len(matches)}",
            "Found files:\n" + "\n".join(matches),
        )

    return ToolSpec(
        name="search_files",
        description="Search filenames within user-approved directories.",
        args_model=SearchFilesArgs,
        risk=RiskLevel.LOW_RISK,
        category="file_search",
        timeout_seconds=10.0,
        preview=_preview,
        execute=_execute,
    )


class CopyFileArgs(StrictToolArgs):
    """Arguments for copying a file within approved directories."""

    src: str = Field(min_length=1, max_length=512)
    dst: str = Field(min_length=1, max_length=512)
    overwrite: bool = False


def build_copy_file_tool(
    get_approved_roots: Callable[[], list[Path]],
) -> ToolSpec:
    """Create a file copy tool (Level 2 non-overwriting; Level 3 if overwrite=True)."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, CopyFileArgs)
        mode = "OVERWRITE" if args.overwrite else "copy"
        return f"{mode.title()} file '{args.src}' -> '{args.dst}'"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, CopyFileArgs)
        mgr = SafeFileManager(approved_roots=get_approved_roots())
        src_p = Path(args.src)
        dst_p = Path(args.dst)
        if args.overwrite:
            src_res = mgr._resolve_approved(src_p)
            dst_res = mgr._resolve_approved(dst_p)
            if not src_res.exists():
                raise ShriError(ErrorCode.NOT_FOUND, f"Source not found: {src_res.name}")
            dst_res.parent.mkdir(parents=True, exist_ok=True)
            checkpoint()
            shutil.copy2(str(src_res), str(dst_res))
            return ActionStatus.VERIFIED, "copy_overwrite", f"Copied (overwrote) {dst_res.name}."
        entry = mgr.copy_file(src_p, dst_p)
        return ActionStatus.VERIFIED, "copy_safe", f"Copied {entry.dst.name}."

    return ToolSpec(
        name="copy_file",
        description="Copy a file within user-approved directories.",
        args_model=CopyFileArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="file_copy",
        timeout_seconds=10.0,
        preview=_preview,
        execute=_execute,
    )


class OrganizeFolderArgs(StrictToolArgs):
    """Arguments for reversibly organizing an approved folder."""

    folder: str = Field(min_length=1, max_length=512)
    dry_run: bool = False


class UndoFileOpsArgs(StrictToolArgs):
    """Arguments for undoing the last journaled file batch."""

    confirm: bool = True


def build_organize_folder_tool(
    get_approved_roots: Callable[[], list[Path]],
    shared_manager: SafeFileManager | None = None,
) -> ToolSpec:
    mgr = shared_manager or SafeFileManager(approved_roots=get_approved_roots())

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, OrganizeFolderArgs)
        mgr.approved_roots = get_approved_roots()
        planned, skipped = mgr.organize_folder(Path(args.folder), dry_run=True)
        return f"Organize '{args.folder}': {len(planned)} moves, {len(skipped)} skipped."

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, OrganizeFolderArgs)
        mgr.approved_roots = get_approved_roots()
        planned, skipped = mgr.organize_folder(Path(args.folder), dry_run=args.dry_run)
        return (
            ActionStatus.VERIFIED,
            f"moved={len(planned)};skipped={len(skipped)}",
            f"Organized '{Path(args.folder).name}': {len(planned)} moved, {len(skipped)} skipped.",
        )

    return ToolSpec(
        name="organize_folder",
        description="Reversibly organize files in an approved folder by type.",
        args_model=OrganizeFolderArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="file_organize",
        timeout_seconds=15.0,
        preview=_preview,
        execute=_execute,
    )


def build_undo_file_ops_tool(shared_manager: SafeFileManager) -> ToolSpec:
    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, UndoFileOpsArgs)
        undone, skipped = shared_manager.undo_last_batch()
        return (
            ActionStatus.VERIFIED,
            f"undone={undone};skipped={len(skipped)}",
            f"Undid {undone} file operations ({len(skipped)} skipped).",
        )

    return ToolSpec(
        name="undo_file_ops",
        description="Undo the last journaled file operation batch.",
        args_model=UndoFileOpsArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="file_undo",
        timeout_seconds=15.0,
        preview=lambda _a: "Undo last file operation batch",
        execute=_execute,
    )
