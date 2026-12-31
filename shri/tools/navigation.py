"""Fail-closed, semantic local navigation. No pointer coordinates or key sequences."""

from __future__ import annotations

import re
import time
from typing import Any

from pydantic import Field

from shri.core.cancellation import checkpoint
from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.desktop import Outcome, windows
from shri.tools.registry import StrictToolArgs, ToolSpec


class Navigate(StrictToolArgs):
    target: str = Field(min_length=1, max_length=180)
    label: str = Field(min_length=1, max_length=100)
    field: bool = False
    value: str = Field(default="", max_length=1000)


DANGER = re.compile(
    r"password|passcode|security|credential|payment|purchase|checkout|sign in|"
    r"login|install|delete|remove|submit|publish|send|transfer|confirm|"
    r"transaction|bank|order|otp|terminal|powershell|command prompt|administra|"
    r"invoice|save|authorize|approve|pay now",
    re.I,
)
ROLES = {"TabItem", "MenuItem", "Button", "Hyperlink", "Edit", "Document"}


def tree(root: Any) -> list[Any]:
    return [
        c
        for c in root.descendants()[:300]
        if c.element_info.control_type in ROLES and c.is_visible() and c.is_enabled()
    ]


def signature(controls: list[Any]) -> tuple[tuple[str, str], ...]:
    return tuple((c.element_info.control_type, c.element_info.name) for c in controls)


def run(args: StrictToolArgs) -> Outcome:
    import win32gui
    from pywinauto import Desktop

    assert isinstance(args, Navigate)
    matches = [w for w in windows() if args.target.casefold() in w[1].casefold()]
    if len(matches) != 1:
        return ActionStatus.FAILED, "window", "Choose a single visible window."
    hwnd, title, path = matches[0]
    if DANGER.search(title + " " + path + " " + args.label):
        return ActionStatus.DENIED, "sensitive", "Use a dedicated confirmed action for this task."
    root = Desktop(backend="uia").window(handle=hwnd)
    controls = tree(root)
    before = signature(controls)
    candidates = [
        c
        for c in controls
        if (c.element_info.control_type in {"Edit", "Document"}) == args.field
        and c.element_info.name.strip().casefold() == args.label.casefold()
    ]
    if len(candidates) != 1:
        return (
            ActionStatus.FAILED,
            "ambiguous",
            "Could not identify one enabled control. Specify its accessible name.",
        )
    ctrl = candidates[0]
    role = ctrl.element_info.control_type
    parent = ctrl.parent()
    context = str(parent.element_info.name) + " " + str(ctrl.element_info.automation_id)
    if (
        DANGER.search(context)
        or not win32gui.IsWindow(hwnd)
        or win32gui.GetWindowText(hwnd) != title
    ):
        return ActionStatus.DENIED, "unsafe_context", "The control context is sensitive or changed."
    checkpoint()
    if args.field:
        if (
            not re.fullmatch(
                r"(?:customer name|ledger name|draft|notes?|search|message draft|document|"
                r"text editor)",
                args.label,
                re.I,
            )
            or not args.value.isprintable()
            or ctrl.element_info.element.CurrentIsPassword
        ):
            return ActionStatus.DENIED, "field", "Choose an ordinary named draft field."
        if ctrl.iface_value.CurrentIsReadOnly or ctrl.iface_value.CurrentValue:
            return ActionStatus.DENIED, "existing_text", "Select an empty editable field."
        checkpoint()
        ctrl.iface_value.SetValue(args.value)
    elif role == "TabItem":
        ctrl.select()
    elif role == "MenuItem" and ctrl.iface_expand_collapse.CurrentExpandCollapseState == 0:
        ctrl.expand()
    elif role in {"Button", "Hyperlink"}:
        # A navigation landmark and surrounding actions must both support a safe transition.
        labels = {n.casefold() for r, n in before if r in {"Button", "Hyperlink"}}
        if (
            args.label.casefold()
            not in {"next", "back", "continue", "settings", "ledger creation", "previous"}
            or not labels.intersection({"back", "previous", "next", "cancel", "home"})
            or any(DANGER.search(n) for n in labels)
            or not re.search(
                r"navigation|wizard|welcome|step [0-9]|tutorial|getting started|dashboard",
                title + " " + context,
                re.I,
            )
        ):
            return (
                ActionStatus.DENIED,
                "uncertain",
                "Cannot verify routine navigation. Review this step manually.",
            )
        checkpoint()
        ctrl.invoke()
    else:
        return (
            ActionStatus.DENIED,
            "unsupported",
            "Only tabs, expandable menus and routine navigation are supported.",
        )
    for _ in range(10):
        time.sleep(0.1)
        checkpoint()
        if args.field:
            changed = ctrl.iface_value.CurrentValue == args.value
        elif role == "TabItem":
            changed = bool(ctrl.iface_selection_item.CurrentIsSelected)
        elif role == "MenuItem":
            changed = ctrl.iface_expand_collapse.CurrentExpandCollapseState == 1
        else:
            changed = before != signature(tree(root))
        if changed:
            return (
                ActionStatus.VERIFIED,
                "uia_postcondition",
                f"Verified {args.label} in {args.target}.",
            )
    return (
        ActionStatus.UNKNOWN,
        "no_change",
        "No verified change. Check the window before retrying.",
    )


NAVIGATION = ToolSpec(
    name="navigate",
    description="Verified local UI navigation",
    args_model=Navigate,
    risk=RiskLevel.MEDIUM_RISK,
    category="desktop",
    timeout_seconds=8,
    preview=lambda a: f"Navigate {a.target} • {a.label}" if isinstance(a, Navigate) else "Navigate",
    execute=run,
)
