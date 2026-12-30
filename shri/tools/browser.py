"""Playwright browser tool with origin checks and untrusted-content isolation."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field

from shri.core.errors import ErrorCode, ShriError
from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec

_ALLOWED_SCHEMES = {"http", "https", "file"}


def playwright_fetch_readonly(url: str, profile_dir: Path) -> tuple[str, str, str]:
    """Open URL in an isolated Playwright profile and return (final_url, title, text)."""
    from playwright.sync_api import sync_playwright

    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=True,
        )
        try:
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=10000)
            final_url = page.url
            title = page.title()
            text = page.inner_text("body")[:2000]
            return final_url, title, text
        finally:
            context.close()


def validate_destination_url(url: str) -> str:
    """Validate URL scheme and host; reject javascript:/data: or malformed URLs."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise ShriError(
            ErrorCode.PERMISSION_DENIED,
            f"Blocked URL scheme '{parsed.scheme}'. Only http, https, or local file allowed.",
        )
    if parsed.scheme.lower() in {"http", "https"} and not parsed.netloc:
        raise ShriError(ErrorCode.VALIDATION_FAILED, "URL must include a host.")
    return url.strip()


def is_unexpected_redirect(initial_url: str, final_url: str) -> bool:
    """Return True if navigation crossed to a different origin/host."""
    a = urlparse(initial_url)
    b = urlparse(final_url)
    return (a.scheme.lower(), a.netloc.lower()) != (b.scheme.lower(), b.netloc.lower())


class OpenPageArgs(StrictToolArgs):
    """Arguments for opening and reading a web or local HTML page."""

    url: str = Field(min_length=1, max_length=2048)


def build_open_page_tool(
    fetcher: object | None = None,
) -> ToolSpec:
    """Create a validated page-open tool; page content is treated as untrusted data."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, OpenPageArgs)
        safe_url = validate_destination_url(args.url)
        return f"Open page in isolated browser profile: {safe_url}"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, OpenPageArgs)
        safe_url = validate_destination_url(args.url)
        if callable(fetcher):
            final_url, title, excerpt = fetcher(safe_url)
            if is_unexpected_redirect(safe_url, str(final_url)):
                return (
                    ActionStatus.FAILED,
                    f"redirect:{final_url}",
                    f"Stopped at unexpected redirect to {final_url}.",
                )
            return ActionStatus.VERIFIED, f"title={title}", str(excerpt)[:500]
        return (
            ActionStatus.FAILED,
            "playwright_unconfigured",
            "Browser profile not started in headless mode.",
        )

    return ToolSpec(
        name="browser_open_page",
        description="Open a URL in an isolated browser profile and return a read-only summary.",
        args_model=OpenPageArgs,
        risk=RiskLevel.APPROVAL_REQUIRED,
        category="browser_read",
        timeout_seconds=15.0,
        preview=_preview,
        execute=_execute,
    )
