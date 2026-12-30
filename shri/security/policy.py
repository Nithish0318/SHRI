"""Tool risk classification and blocked action policy."""

from __future__ import annotations

from enum import StrEnum

BLOCKED_ACTION_CATEGORIES: frozenset[str] = frozenset(
    {
        "payment",
        "permanent_delete",
        "credential_entry",
        "privilege_elevation",
        "external_send",
    }
)


class RiskLevel(StrEnum):
    """Risk classification for tool execution."""

    SAFE_READ = "safe_read"
    APPROVAL_REQUIRED = "approval_required"
    BLOCKED = "blocked"


def is_category_blocked(category: str) -> bool:
    """Return True if an action category is unconditionally blocked in release 1."""
    return category.strip().lower() in BLOCKED_ACTION_CATEGORIES
