"""Local deterministic command routing and user request handling."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from shri.application.execute_tool import ApprovalCallback, ToolExecutor
from shri.core.models import UserRequest
from shri.core.ports import Clock, NoteRepository, ReminderRepository, SystemClock

_IN_MINUTES_RE = re.compile(r"\bin\s+(\d+)\s*(?:min|mins|minute|minutes)\b", re.IGNORECASE)
_IN_HOURS_RE = re.compile(r"\bin\s+(\d+)\s*(?:hr|hrs|hour|hours)\b", re.IGNORECASE)
_CLOCK_TIME_RE = re.compile(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", re.IGNORECASE)
_HTTP_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_SITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
}


@dataclass(frozen=True, slots=True)
class CommandResponse:
    """Result of handling a UserRequest."""

    request_id: str
    reply_text: str
    handled_locally: bool
    needs_clarification: bool = False


class RequestHandler:
    """Routes deterministic local commands before any model call."""

    def __init__(
        self,
        *,
        tool_executor: ToolExecutor,
        notes: NoteRepository,
        reminders: ReminderRepository,
        timezone_name: str = "Asia/Kolkata",
        clock: Clock | None = None,
    ) -> None:
        self._tool_executor = tool_executor
        self._notes = notes
        self._reminders = reminders
        self._timezone_name = timezone_name
        self._clock = clock or SystemClock()

    def handle(
        self,
        request: UserRequest,
        *,
        approval_callback: ApprovalCallback | None = None,
        allow_ambiguous_clarification: bool = True,
    ) -> CommandResponse:
        if request.cancellation.is_cancelled:
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Request cancelled.",
                handled_locally=True,
            )

        raw = request.text.strip()
        lower = raw.lower()

        if not raw:
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Enna venum Nithish? Type 'help' for local commands.",
                handled_locally=True,
            )

        if lower in {"help", "udavi", "commands", "?"}:
            return CommandResponse(
                request_id=request.request_id,
                reply_text=(
                    "Local commands: 'time', 'status', 'open calculator', "
                    "'open notepad', 'note <text>', 'notes', "
                    "'remind <message> in <N> minutes', 'reminders'."
                ),
                handled_locally=True,
            )

        if lower in {"time", "neram", "what time is it", "time enna"}:
            tz = ZoneInfo(self._timezone_name)
            local_now = self._clock.now().astimezone(tz)
            return CommandResponse(
                request_id=request.request_id,
                reply_text=(
                    f"Time ippo {local_now.strftime('%I:%M %p')} "
                    f"({local_now.strftime('%Y-%m-%d')} {self._timezone_name})."
                ),
                handled_locally=True,
            )

        if lower in {"status", "system status"}:
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="system_status",
                raw_args={},
                cancellation=request.cancellation,
                approval_callback=approval_callback,
            )
            return CommandResponse(
                request_id=request.request_id,
                reply_text=res.summary,
                handled_locally=True,
            )

        # Notes
        if lower in {"notes", "list notes"}:
            items = self._notes.list_all()
            if not items:
                return CommandResponse(
                    request_id=request.request_id,
                    reply_text="Notes ethuvum illa.",
                    handled_locally=True,
                )
            lines = [f"- [{n.id}] {n.title}: {n.body}" for n in items[:10]]
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Saved notes:\n" + "\n".join(lines),
                handled_locally=True,
            )

        if lower.startswith("note "):
            body = raw[5:].strip()
            if not body:
                return CommandResponse(
                    request_id=request.request_id,
                    reply_text="Note content empty-aa irukku. Example: 'note buy milk'.",
                    handled_locally=True,
                    needs_clarification=True,
                )
            title = body[:40]
            record = self._notes.create(title=title, body=body)
            return CommandResponse(
                request_id=request.request_id,
                reply_text=f"Note save pannitten [{record.id}]: {record.body}",
                handled_locally=True,
            )

        # Reminders
        if lower in {"reminders", "list reminders"}:
            pending = self._reminders.list_pending()
            if not pending:
                return CommandResponse(
                    request_id=request.request_id,
                    reply_text="Pending reminders ethuvum illa.",
                    handled_locally=True,
                )
            tz = ZoneInfo(self._timezone_name)
            lines = [
                f"- [{r.id}] {r.message} @ {r.due_utc.astimezone(tz).strftime('%Y-%m-%d %I:%M %p')}"
                for r in pending[:10]
            ]
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Pending reminders:\n" + "\n".join(lines),
                handled_locally=True,
            )

        if lower.startswith("remind "):
            return self._handle_remind_command(request.request_id, raw[7:].strip())

        # Browser URL / site launch commands (English + Tanglish)
        url_match = self._match_open_url(raw, lower)
        if url_match is not None:
            url, browser = url_match
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="open_browser_url",
                raw_args={"url": url, "browser": browser},
                cancellation=request.cancellation,
                approval_callback=approval_callback,
            )
            return CommandResponse(
                request_id=request.request_id,
                reply_text=res.summary,
                handled_locally=True,
            )

        # App launch commands (English + Tanglish)
        app_id = self._match_launch_app(lower)
        if app_id is not None:
            if app_id == "AMBIGUOUS":
                if allow_ambiguous_clarification:
                    return CommandResponse(
                        request_id=request.request_id,
                        reply_text="Endha app open pannanum? (calculator, notepad, explorer)",
                        handled_locally=True,
                        needs_clarification=True,
                    )
            else:
                res = self._tool_executor.execute_request(
                    request_id=request.request_id,
                    source=request.origin.value,
                    tool_name="launch_app",
                    raw_args={"app_id": app_id},
                    cancellation=request.cancellation,
                    approval_callback=approval_callback,
                )
                return CommandResponse(
                    request_id=request.request_id,
                    reply_text=res.summary,
                    handled_locally=True,
                )

        return CommandResponse(
            request_id=request.request_id,
            reply_text=(
                "Offline local-commands mode active. "
                "Try 'open calculator', 'time', 'status', 'note <text>', "
                "or 'remind <msg> in 10 minutes'."
            ),
            handled_locally=False,
        )

    def _match_open_url(self, raw: str, lower: str) -> tuple[str, str] | None:
        has_open_intent = (
            lower.startswith("open ")
            or "open pannu" in lower
            or " in chrome" in lower
            or " in edge" in lower
            or "chrome la " in lower
            or "edge la " in lower
        )
        if not has_open_intent:
            return None
        browser = "chrome" if "chrome" in lower else ("edge" if "edge" in lower else "default")
        url_m = _HTTP_URL_RE.search(raw)
        if url_m:
            return url_m.group(0).rstrip(".,)"), browser
        for keyword, target_url in _SITE_SHORTCUTS.items():
            if re.search(rf"\b{keyword}\b", lower):
                return target_url, browser
        return None

    def _match_launch_app(self, lower: str) -> str | None:
        if "calculator" in lower or re.search(r"\bcalc\b", lower):
            return "calculator"
        if "notepad" in lower:
            return "notepad"
        if "explorer" in lower:
            return "explorer"
        if "chrome" in lower:
            return "chrome"
        if "edge" in lower:
            return "edge"
        if "vscode" in lower or "vs code" in lower:
            return "vscode"
        if "settings" in lower:
            return "settings"
        if lower.startswith("open ") or "open pannu" in lower:
            return "AMBIGUOUS"
        return None

    def _handle_remind_command(self, request_id: str, body: str) -> CommandResponse:
        if not body:
            return CommandResponse(
                request_id=request_id,
                reply_text=(
                    "Reminder message + time sollunga. Example: 'remind call mom in 15 minutes'."
                ),
                handled_locally=True,
                needs_clarification=True,
            )

        now_utc = self._clock.now()
        tz = ZoneInfo(self._timezone_name)
        local_now = now_utc.astimezone(tz)

        min_match = _IN_MINUTES_RE.search(body)
        if min_match:
            mins = int(min_match.group(1))
            due_utc = now_utc + timedelta(minutes=mins)
            msg = _IN_MINUTES_RE.sub("", body).strip(" ,.-") or "Reminder"
            rec = self._reminders.create(msg, due_utc, self._timezone_name)
            due_local = rec.due_utc.astimezone(tz).strftime("%Y-%m-%d %I:%M %p")
            return CommandResponse(
                request_id=request_id,
                reply_text=f"Reminder set [{rec.id}]: '{rec.message}' at {due_local}.",
                handled_locally=True,
            )

        hr_match = _IN_HOURS_RE.search(body)
        if hr_match:
            hrs = int(hr_match.group(1))
            due_utc = now_utc + timedelta(hours=hrs)
            msg = _IN_HOURS_RE.sub("", body).strip(" ,.-") or "Reminder"
            rec = self._reminders.create(msg, due_utc, self._timezone_name)
            due_local = rec.due_utc.astimezone(tz).strftime("%Y-%m-%d %I:%M %p")
            return CommandResponse(
                request_id=request_id,
                reply_text=f"Reminder set [{rec.id}]: '{rec.message}' at {due_local}.",
                handled_locally=True,
            )

        clock_match = _CLOCK_TIME_RE.search(body)
        if clock_match:
            hour = int(clock_match.group(1))
            minute = int(clock_match.group(2) or 0)
            ampm = clock_match.group(3)
            if ampm is None and 1 <= hour <= 12:
                return CommandResponse(
                    request_id=request_id,
                    reply_text=f"{hour}:{minute:02d} AM-aa illa PM-aa? Clarify pannunga.",
                    handled_locally=True,
                    needs_clarification=True,
                )
            if ampm is not None:
                ampm_lower = ampm.lower()
                if ampm_lower == "pm" and hour != 12:
                    hour += 12
                elif ampm_lower == "am" and hour == 12:
                    hour = 0
            target_local = datetime(
                local_now.year,
                local_now.month,
                local_now.day,
                hour,
                minute,
                tzinfo=tz,
            )
            if target_local <= local_now:
                target_local += timedelta(days=1)
            due_utc = target_local.astimezone(ZoneInfo("UTC"))
            msg = _CLOCK_TIME_RE.sub("", body).strip(" ,.-") or "Reminder"
            rec = self._reminders.create(msg, due_utc, self._timezone_name)
            return CommandResponse(
                request_id=request_id,
                reply_text=(
                    f"Reminder set [{rec.id}]: '{rec.message}' at "
                    f"{target_local.strftime('%Y-%m-%d %I:%M %p')}."
                ),
                handled_locally=True,
            )

        return CommandResponse(
            request_id=request_id,
            reply_text="Eppo remind pannanum? Example: 'in 15 minutes' or 'at 5:30 pm'.",
            handled_locally=True,
            needs_clarification=True,
        )
