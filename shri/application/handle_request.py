"""Local deterministic command routing and user request handling."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from shri.application.execute_tool import ToolExecutor
from shri.core.apps import Application, key, launch_query
from shri.core.errors import ShriError
from shri.core.models import ActionResult, ActionStatus, RequestOrigin, UserRequest
from shri.core.ports import Clock, NoteRepository, ReminderRepository, SystemClock
from shri.core.response import ResponseKind
from shri.security.permission_manager import ApprovalCallback

_IN_MINUTES_RE = re.compile(r"\bin\s+(\d+)\s*(?:min|mins|minute|minutes)\b", re.IGNORECASE)
_IN_HOURS_RE = re.compile(r"\bin\s+(\d+)\s*(?:hr|hrs|hour|hours)\b", re.IGNORECASE)
_CLOCK_TIME_RE = re.compile(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", re.IGNORECASE)
_HTTP_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_SITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "you tube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
}
_DOMAIN_RE = re.compile(
    r"\b([a-z0-9-]+\.(?:[a-z0-9-]+\.)*[a-z]{2,63}\b)(?:/[^\s]*)?", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class CommandResponse:
    """Result of handling a UserRequest."""

    request_id: str
    reply_text: str
    handled_locally: bool
    needs_clarification: bool = False
    deferred: bool = False
    kind: ResponseKind = ResponseKind.CONVERSATION

    @classmethod
    def action(cls, result: ActionResult) -> CommandResponse:
        success = result.status in (ActionStatus.VERIFIED, ActionStatus.SUBMITTED)
        return cls(
            result.request_id,
            result.summary,
            True,
            kind=ResponseKind.ACTION_SUCCESS if success else ResponseKind.ACTION_ERROR,
        )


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
        app_lookup: Callable[[str], list[Application]] | None = None,
    ) -> None:
        self._tool_executor = tool_executor
        self._notes = notes
        self._reminders = reminders
        self._timezone_name = timezone_name
        self._clock = clock or SystemClock()
        self._app_lookup = app_lookup
        self._choices: dict[RequestOrigin, tuple[float, list[Application]]] = {}

    def invoke(
        self,
        request: UserRequest,
        name: str,
        args: dict[str, object],
        approval: ApprovalCallback | None = None,
    ) -> CommandResponse:
        if (
            name == "launch_app"
            and set(args) == {"app_id"}
            and isinstance(args["app_id"], str)
            and not re.fullmatch(r"app_[a-f0-9]{24}", args["app_id"])
            and self._app_lookup
        ):
            return self._open_app(request, args["app_id"], approval)
        try:
            result = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name=name,
                raw_args=args,
                cancellation=request.cancellation,
                approval_callback=approval,
                explicit_user_request=request.origin in (RequestOrigin.TYPED, RequestOrigin.SPOKEN),
            )
        except ShriError:
            return CommandResponse(
                request.request_id,
                "Invalid action arguments. Please clarify.",
                True,
                needs_clarification=True,
            )
        return CommandResponse.action(result)

    def handle(
        self,
        request: UserRequest,
        *,
        approval_callback: ApprovalCallback | None = None,
        allow_ambiguous_clarification: bool = True,
        defer_desktop: bool = False,
    ) -> CommandResponse:
        if request.cancellation.is_cancelled:
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Request cancelled.",
                kind=ResponseKind.ACTION_ERROR,
                handled_locally=True,
            )

        raw = request.text.strip()
        lower = raw.lower()
        is_explicit_user = request.origin in (RequestOrigin.TYPED, RequestOrigin.SPOKEN)

        # The UIA provider may itself need the Qt event loop to service a request.
        if defer_desktop and (
            self._match_window_control(raw, lower)
            or lower
            in {
                "show desktop",
                "show the desktop",
                "desktop kaatu",
                "active window",
                "current window",
                "what is the active window",
            }
            or (
                request.origin in self._choices
                and re.fullmatch(r"[1-5]|one|two|three|four|five", lower)
            )
            or re.match(
                r"^open (?:folder |[a-z]:|[a-z] drive|drive |documents|"
                r"pictures|music|desktop|downloads)",
                lower,
            )
        ):
            return CommandResponse(request.request_id, "", False, deferred=True)
        selection = self._choices.pop(request.origin, None)
        if selection and selection[0] > time.monotonic():
            choices = selection[1]
            words = ["one", "two", "three", "four", "five"]
            number = (
                words.index(lower) + 1
                if lower in words
                else int(lower)
                if re.fullmatch("[1-5]", lower)
                else 0
            )
            if 0 < number <= len(choices):
                return self.invoke(
                    request, "launch_app", {"app_id": choices[number - 1].id}, approval_callback
                )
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
                    "Local commands: 'time', 'date', 'status', 'open chrome', "
                    "'open youtube', 'increase volume', 'play'/'pause', "
                    "'read clipboard', 'note <text>', 'remind <msg> in <N> minutes'."
                ),
                handled_locally=True,
            )

        if lower in {
            "time",
            "neram",
            "what time is it",
            "time enna",
            "date",
            "what is the date",
            "today's date",
        }:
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

        if lower in {"status", "system status", "check battery", "cpu", "ram"}:
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="system_status",
                raw_args={},
                cancellation=request.cancellation,
                approval_callback=approval_callback,
                explicit_user_request=is_explicit_user,
            )
            return CommandResponse.action(res)

        command = re.sub(
            r"^(?:(?:could|can|would) you |please |தயவுசெய்து )+", "", raw.strip(" .?!"), flags=re.I
        )
        command = re.sub(
            r"^(?:youtube|யூடியூப்|யூடியூபில்)(?:ல்|இல்|ல| la)?\s+", "", command, flags=re.I
        )
        command = re.sub(r"\s+(?:on |in )?(?:youtube|யூடியூப்)(?:ல்|இல்|ல)?$", "", command, flags=re.I)
        command = re.sub(r"\s+(?:pannu(?:nga)?|செய்|பண்ணு)$", "", command, flags=re.I)
        if command.lower() in {"pause", "resume", "play", "நிறுத்து", "தொடரு"}:
            action = "pause" if command.lower() in {"pause", "நிறுத்து"} else "play"
            return self.invoke(request, "media_control", {"action": action}, approval_callback)
        match = re.fullmatch(r"play (.+)|(.+?) (?:play|போடு|இயக்கு|ப்ளே)", command, re.I)
        if match and command.lower() != "play music":
            if defer_desktop:
                return CommandResponse(request.request_id, "", False, deferred=True)
            query = (match[1] or match[2]).strip()
            return self.invoke(request, "youtube_play", {"query": query}, approval_callback)
        level = re.fullmatch(r"(?:volume|ஒலி|ஒலியளவு) (\d{1,3})%?(?: (?:set|வை))?", command, re.I)
        if level:
            return self.invoke(
                request,
                "volume_control",
                {"action": "set", "level": int(level[1])},
                approval_callback,
            )

        # Volume control (Level 1)
        vol_args = self._match_volume_control(lower)
        if vol_args is not None:
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="volume_control",
                raw_args=vol_args,
                cancellation=request.cancellation,
                approval_callback=approval_callback,
                explicit_user_request=is_explicit_user,
            )
            return CommandResponse.action(res)

        # Media control (Level 1)
        media_action = self._match_media_control(lower)
        if media_action is not None:
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="media_control",
                raw_args={"action": media_action},
                cancellation=request.cancellation,
                approval_callback=approval_callback,
                explicit_user_request=is_explicit_user,
            )
            return CommandResponse.action(res)

        # Clipboard read (Level 2)
        if lower in {"read clipboard", "read my clipboard", "what is on my clipboard", "clipboard"}:
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="read_clipboard",
                raw_args={},
                cancellation=request.cancellation,
                approval_callback=approval_callback,
                explicit_user_request=is_explicit_user,
            )
            return CommandResponse.action(res)

        # File search in approved directories (Level 1)
        search_file_q = self._match_search_files(raw, lower)
        if search_file_q is not None:
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="search_files",
                raw_args={"query": search_file_q},
                cancellation=request.cancellation,
                approval_callback=approval_callback,
                explicit_user_request=is_explicit_user,
            )
            return CommandResponse.action(res)

        control = re.fullmatch(r"focus (?:control|field) (.+?) (?:in|on) (.+)", raw, re.I)
        if control:
            return self.invoke(
                request,
                "desktop_control",
                {"action": "focus_control", "target": control[2], "control": control[1]},
                approval_callback,
            )
        # Window control (Level 1 for minimize/maximize/focus, Level 2 for close)
        win_args = self._match_window_control(raw, lower)
        if win_args is not None:
            res = self._tool_executor.execute_request(
                request_id=request.request_id,
                source=request.origin.value,
                tool_name="window_control",
                raw_args=win_args,
                cancellation=request.cancellation,
                approval_callback=approval_callback,
                explicit_user_request=is_explicit_user,
            )
            return CommandResponse.action(res)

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
                kind=ResponseKind.ACTION_SUCCESS,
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

        if lower in {
            "show desktop",
            "show the desktop",
            "desktop kaatu",
            "active window",
            "what is the active window",
            "current window",
        }:
            action = "show_desktop" if "desktop" in lower else "active_window"
            return self.invoke(request, "desktop_control", {"action": action}, approval_callback)
        folder = launch_query(raw)
        if folder:
            drive = re.fullmatch(r"(?:drive\s+)?([a-z])(?:\s+drive|:)?", folder, re.I)
            if drive and len(folder) > 1:
                folder = drive[1].upper() + ":\\"
            if re.match(
                r"^(?:folder |[a-z]:[\\/]|(?:desktop|documents|downloads|pictures|music)$)",
                folder,
                re.I,
            ):
                return self.invoke(
                    request,
                    "desktop_control",
                    {"action": "open_folder", "target": re.sub("^folder ", "", folder, flags=re.I)},
                    approval_callback,
                )

        # Browser URL / site launch / Google & YouTube search (English + Tanglish)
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
                explicit_user_request=is_explicit_user,
            )
            return CommandResponse.action(res)

        query = launch_query(raw)
        if query or lower in {
            "calculator",
            "notepad",
            "chrome",
            "explorer",
            "calc",
            "edge",
            "vscode",
            "vs code",
            "settings",
        }:
            if defer_desktop and self._app_lookup:
                return CommandResponse(request.request_id, "", False, deferred=True)
            result = self._open_app(request, query or lower, approval_callback)
            if (
                result.kind == ResponseKind.ACTION_ERROR
                and result.needs_clarification
                and not allow_ambiguous_clarification
                and lower.startswith(("open my ", "open the ", "open our "))
            ):
                return CommandResponse(
                    request.request_id, result.reply_text, False, kind=result.kind
                )
            return result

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
        browser = "chrome" if "chrome" in lower else ("edge" if "edge" in lower else "default")

        # Search Google / YouTube
        google_q = re.match(r"^(?:search\s+google(?:\s+for)?|google\s+search)\s+(.+)$", raw, re.I)
        if google_q:
            q = quote_plus(google_q.group(1).strip())
            return f"https://www.google.com/search?q={q}", browser
        yt_q = re.match(r"^(?:search\s+youtube(?:\s+for)?|youtube\s+search)\s+(.+)$", raw, re.I)
        if yt_q:
            q = quote_plus(yt_q.group(1).strip())
            return f"https://www.youtube.com/results?search_query={q}", browser

        has_open_intent = (
            lower.startswith(("open ", "go to ", "visit ", "launch "))
            or lower.endswith((" திற", " திறக்கவும்", " open"))
            or " open " in lower
            or "open pannu" in lower
            or " in chrome" in lower
            or " on chrome" in lower
            or " in edge" in lower
            or " on edge" in lower
            or "chrome la " in lower
            or "edge la " in lower
        )
        if not has_open_intent:
            return None
        url_m = _HTTP_URL_RE.search(raw)
        if url_m:
            return url_m.group(0).rstrip(".,)"), browser
        if re.search(r"\.(?:exe|cmd|bat|ps1|lnk|msi|com\s+/c)\b", raw, re.I):
            return None
        domain_m = _DOMAIN_RE.search(raw)
        if domain_m:
            return f"https://{domain_m.group(0).rstrip('.,)')}", browser
        app_name = launch_query(lower)
        if (
            app_name
            and app_name not in _SITE_SHORTCUTS
            and not re.search(r"\b(?:in|on|la)\b", app_name)
        ):
            return None
        for keyword, target_url in _SITE_SHORTCUTS.items():
            if re.search(rf"\b{re.escape(keyword)}\b", lower):
                return target_url, browser
        return None

    def _match_volume_control(self, lower: str) -> dict[str, object] | None:
        if lower in {"increase volume", "volume up", "turn up volume", "louder"}:
            return {"action": "up"}
        if lower in {"decrease volume", "volume down", "turn down volume", "quieter"}:
            return {"action": "down"}
        if lower in {"mute", "mute volume"}:
            return {"action": "mute"}
        if lower in {"unmute", "unmute volume"}:
            return {"action": "unmute"}
        m = re.match(r"^set\s+volume(?:\s+to)?\s+(\d{1,3})%?$", lower)
        if m:
            lvl = max(0, min(100, int(m.group(1))))
            return {"action": "set", "level": lvl}
        return None

    def _match_media_control(self, lower: str) -> str | None:
        if lower in {"play", "play music", "resume", "resume music"}:
            return "play"
        if lower in {"pause", "pause music", "pause media"}:
            return "pause"
        if lower in {"next", "next track", "next song", "skip"}:
            return "next"
        if lower in {"previous", "previous track", "previous song", "prev"}:
            return "previous"
        if lower in {"stop media", "stop music"}:
            return "stop"
        return None

    def _match_search_files(self, raw: str, lower: str) -> str | None:
        m = re.match(
            r"^(?:search\s+files?(?:\s+for)?|find\s+files?(?:\s+named)?)\s+(.+)$", raw, re.I
        )
        if m:
            return m.group(1).strip()
        return None

    def _match_window_control(self, raw: str, lower: str) -> dict[str, object] | None:
        for action in ("minimize", "maximize", "focus", "close"):
            m = re.match(rf"^{action}\s+(?:window\s+)?(.+)$", raw, re.I)
            if m:
                target = m.group(1).strip()
                if target:
                    return {"title_substring": target, "action": action}
        m = re.match(r"^switch\s+to\s+(.+)$", raw, re.I)
        if m:
            return {"title_substring": m.group(1).strip(), "action": "focus"}
        return None

    def _open_app(
        self, request: UserRequest, query: str, approval: ApprovalCallback | None
    ) -> CommandResponse:
        apps: list[Application]
        if not self._app_lookup:
            # Compatibility with injected launchers in headless builds.
            name = {"calc": "calculator"}.get(key(query), key(query))
            if name in {
                "calculator",
                "chrome",
                "notepad",
                "edge",
                "explorer",
                "vscode",
                "settings",
            }:
                return self.invoke(request, "launch_app", {"app_id": name}, approval)
            apps = []
        elif re.search(r"[\\/:;|&<>`$]|(?:^|\s)--?|\.(?:exe|cmd|bat|ps1)\b", query, re.I):
            apps = []
        else:
            apps = self._app_lookup(query)
        if len(apps) == 1:
            return self.invoke(request, "launch_app", {"app_id": apps[0].id}, approval)
        if apps:
            choices = apps[:5]
            self._choices[request.origin] = (time.monotonic() + 60, choices)
            labels = ", ".join(f"{i}. {a.name}" for i, a in enumerate(choices, 1))
            if len({a.name for a in choices}) != len(choices):
                labels = ", ".join(
                    f"{i}. {a.name} ({a.publisher or a.source}, {a.source})"
                    for i, a in enumerate(choices, 1)
                )
            return CommandResponse(
                request.request_id,
                f"Which app should I open, {labels}? Reply with its number.",
                True,
                needs_clarification=True,
            )
        return CommandResponse(
            request.request_id,
            "Endha app open pannanum? App not found. "
            "Use Settings > Application Manager > Add application.",
            True,
            needs_clarification=True,
            kind=ResponseKind.ACTION_ERROR,
        )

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
                kind=ResponseKind.ACTION_SUCCESS,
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
                kind=ResponseKind.ACTION_SUCCESS,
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
                kind=ResponseKind.ACTION_SUCCESS,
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
