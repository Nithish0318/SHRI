"""Local deterministic command routing and user request handling."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from shri.application.execute_tool import ToolExecutor
from shri.core.apps import Application, key, launch_query
from shri.core.context import ShortLivedContext
from shri.core.errors import ShriError
from shri.core.models import ActionResult, ActionStatus, RequestOrigin, UserRequest
from shri.core.ports import Clock, NoteRepository, ReminderRepository, SystemClock
from shri.core.response import ResponseKind
from shri.security.access import Access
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
        success = result.status == ActionStatus.VERIFIED
        return cls(
            result.request_id,
            result.summary,
            True,
            kind=ResponseKind.ACTION_SUCCESS
            if success
            else ResponseKind.ACTION_PENDING
            if result.status == ActionStatus.SUBMITTED
            else ResponseKind.ACTION_ERROR,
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
        self.context = ShortLivedContext()
        self._ledger: dict[RequestOrigin, tuple[float, str, dict[str, object]]] = {}

    @property
    def access(self) -> Access:
        return self._tool_executor.permission_manager.access

    def allow_share(
        self,
        request: UserRequest,
        destination: str,
        preview: str,
        approval: ApprovalCallback | None,
    ) -> bool:
        return self._tool_executor.permission_manager.authorize(
            request_id=request.request_id + ":share:" + uuid.uuid4().hex,
            source=request.origin.value,
            tool_id="share_observation",
            arguments={"destination": destination, "preview": preview},
            target=destination,
            cancellation=request.cancellation,
            preview_text=f"Send to {destination}? {preview}",
            approval_callback=approval,
        ).allowed

    def _resolve_folder(self, args: dict[str, object]) -> dict[str, object]:
        if (
            args.get("action") == "open_folder"
            and self.access.configured
            and self.access.has("files")
        ):
            for folder in self.access.roots():
                if folder.name.casefold() == str(args.get("target")).casefold():
                    return {**args, "target": str(folder)}
        return args

    def invoke(
        self,
        request: UserRequest,
        name: str,
        args: dict[str, object],
        approval: ApprovalCallback | None = None,
    ) -> CommandResponse:
        if name == "desktop_control":
            args = self._resolve_folder(args)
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
        if result.status == ActionStatus.VERIFIED:
            if name == "launch_app":
                app_label = str(args.get("app_id", ""))
                if app_label.startswith("app_") and result.summary:
                    cleaned = (
                        result.summary.removeprefix("Opened ").removeprefix("Focused ").rstrip(".")
                    )
                    if cleaned:
                        app_label = cleaned
                self.context.record_app(app_label, app_label)
            elif name == "window_control" and args.get("action") != "list":
                title = str(args.get("title_substring", ""))
                if args.get("action") == "close":
                    if self.context.last_window == title:
                        self.context.last_window = None
                else:
                    self.context.record_window(title)
            elif name == "youtube_play":
                self.context.record_tab(f"youtube:{args.get('query', '')}")
        return CommandResponse.action(result)

    def handle(
        self,
        request: UserRequest,
        *,
        approval_callback: ApprovalCallback | None = None,
        allow_ambiguous_clarification: bool = True,
        defer_desktop: bool = False,
    ) -> CommandResponse:
        if request.origin in (
            RequestOrigin.WEB_CONTENT,
            RequestOrigin.OCR_TEXT,
            RequestOrigin.SCREEN_CONTENT,
        ):
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Untrusted screen/web content cannot trigger actions.",
                kind=ResponseKind.ACTION_ERROR,
                handled_locally=True,
            )

        if request.cancellation.is_cancelled:
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Request cancelled.",
                kind=ResponseKind.ACTION_ERROR,
                handled_locally=True,
            )

        raw = request.text.strip()
        lower = raw.lower()
        if self.access.mode == "Read Only" and lower.startswith(("note ", "remind ")):
            return CommandResponse(
                request.request_id,
                "Read Only mode is enabled.",
                True,
                kind=ResponseKind.ACTION_ERROR,
            )
        lower_clean = lower.strip(" .?!,")
        is_explicit_user = request.origin in (RequestOrigin.TYPED, RequestOrigin.SPOKEN)

        # Non-execution guards: questions ("how do I...") and negations ("... pannadha", "don't
        # ...")
        if re.match(r"^(?:how\s+(?:do|can|to)\s+|what\s+happens\s+if\s+|eppadi\s+)", lower_clean):
            return CommandResponse(
                request_id=request.request_id,
                reply_text=(
                    "That looks like a question rather than an action; no tool was executed."
                ),
                handled_locally=True,
            )
        if re.search(
            r"\b(?:pannadha|pannaadha|vendam|vendaam|don't|do\s+not|never)\b", lower_clean
        ):
            return CommandResponse(
                request_id=request.request_id,
                reply_text="Okay, I won't run that action.",
                handled_locally=True,
            )

        target = self.context.resolve_window_target()
        if (
            self.access.configured
            and not target
            and (
                lower_clean.startswith(
                    ("enter customer name", "ledger details ", "open ledger creation")
                )
                or lower_clean in {"save ledger", "save the ledger"}
            )
        ):
            return CommandResponse(
                request.request_id,
                "Which application should I use?",
                True,
                needs_clarification=True,
            )
        if target and self.access.configured:
            click = re.fullmatch(
                r"(?:click|tap|select tab|open menu|open)\s+(?:on\s+)?(.+)", raw.rstrip(".?!"), re.I
            )
            field = re.fullmatch(r"(?:enter|set|fill)\s+(.+?)\s+(?:as|to)\s+(.+)", raw, re.I)
            scroll = re.fullmatch("scroll (up|down)", lower_clean)
            navigation = click and (
                not lower_clean.startswith("open ")
                or lower_clean.startswith("open menu ")
                or lower_clean in {"open ledger creation", "open settings"}
            )
            if (
                navigation
                or field
                or scroll
                or lower_clean == "save the ledger"
                or lower_clean == "save ledger"
            ):
                if defer_desktop:
                    return CommandResponse(request.request_id, "", False, deferred=True)
                if scroll:
                    return self.invoke(
                        request,
                        "ui_scroll",
                        {"title_substring": target, "direction": scroll[1]},
                        approval_callback,
                    )
                if field or navigation:
                    label = field[1] if field else click[1] if click else ""
                    result = self.invoke(
                        request,
                        "navigate",
                        dict(
                            target=target,
                            label=label,
                            field=bool(field),
                            value=field[2] if field else "",
                        ),
                        approval_callback,
                    )
                    if result.kind == ResponseKind.ACTION_SUCCESS:
                        self.context.record_window(target)
                        if label.lower() == "ledger creation":
                            self._ledger[request.origin] = (time.monotonic(), target, {})
                        if field and label.lower() in {"customer name", "ledger name"}:
                            self._ledger[request.origin] = (
                                time.monotonic(),
                                target,
                                {"ledger_name": field[2]},
                            )
                    return result
                entry = self._ledger.pop(request.origin, None)
                if (
                    entry
                    and entry[1] == target
                    and time.monotonic() - entry[0] < 90
                    and len(entry[2]) >= 5
                ):
                    return self.invoke(request, "tally_submit_ledger", entry[2], approval_callback)
                return CommandResponse(
                    request.request_id,
                    "Provide ledger details as name | company | group | amount | Dr or Cr. "
                    "Nothing saved.",
                    True,
                    needs_clarification=True,
                )
            if lower_clean.startswith("ledger details "):
                self._ledger.pop(request.origin, None)
                if defer_desktop:
                    return CommandResponse(request.request_id, "", False, deferred=True)
                fields = [x.strip() for x in raw[15:].split("|")]
                if len(fields) == 5:
                    ledger: dict[str, object] = dict(
                        zip(
                            (
                                "ledger_name",
                                "company_name",
                                "group_name",
                                "opening_amount",
                                "direction",
                            ),
                            fields,
                            strict=True,
                        )
                    )
                    result = self.invoke(
                        request, "tally_create_ledger_draft", ledger, approval_callback
                    )
                    if result.kind == ResponseKind.ACTION_SUCCESS:
                        self._ledger[request.origin] = (time.monotonic(), target, ledger)
                    return result
                return CommandResponse(
                    request.request_id,
                    "Specify all five ledger details.",
                    True,
                    needs_clarification=True,
                )
        # Compound commands (e.g. "Calculator open pannu and time enna?")
        if (
            not lower_clean.startswith(("note ", "remind "))
            and re.search(r"\s+(?:and|apram|then)\s+", raw, re.I)
            and "youtube" not in lower_clean
        ):
            parts = [
                p.strip()
                for p in re.split(r"\s+(?:and|apram|then)\s+", raw, flags=re.I)
                if p.strip()
            ]
            if len(parts) > 1:
                replies: list[str] = []
                last_kind = ResponseKind.ACTION_SUCCESS
                for idx, part in enumerate(parts):
                    sub_req = UserRequest(
                        request_id=f"{request.request_id}:part{idx}",
                        origin=request.origin,
                        text=part,
                        locale=request.locale,
                        cancellation=request.cancellation,
                    )
                    sub_resp = self.handle(
                        sub_req,
                        approval_callback=approval_callback,
                        allow_ambiguous_clarification=allow_ambiguous_clarification,
                        defer_desktop=defer_desktop,
                    )
                    if sub_resp.deferred:
                        return sub_resp
                    replies.append(sub_resp.reply_text)
                    last_kind = sub_resp.kind
                    if not sub_resp.handled_locally or sub_resp.kind == ResponseKind.ACTION_ERROR:
                        break
                return CommandResponse(
                    request_id=request.request_id,
                    reply_text=" | ".join(replies),
                    handled_locally=True,
                    kind=last_kind,
                )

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

        if lower_clean in {"help", "udavi", "commands", "?"}:
            return CommandResponse(
                request_id=request.request_id,
                reply_text=(
                    "Local commands: 'time', 'date', 'status', 'open chrome', "
                    "'open youtube', 'increase volume', 'play'/'pause', "
                    "'read clipboard', 'note <text>', 'remind <msg> in <N> minutes'."
                ),
                handled_locally=True,
            )

        if lower_clean in {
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

        if lower_clean in {"status", "system status", "check battery", "cpu", "ram"}:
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
        # Normalize common ASR error ("paly" -> "play")
        command = re.sub(r"\bpaly\b", "play", command, flags=re.I)
        command = re.sub(
            r"^(?:youtube|யூடியூப்|யூடியூபில்)(?:ல்|இல்|ல| la)?\s+", "", command, flags=re.I
        )
        command = re.sub(
            r"\s+(?:on |in )?(?:youtube|யூடியூப்)(?:ல்|இல்|ல)?(?=\s|$)", "", command, flags=re.I
        )
        command = re.sub(r"\s+(?:pannu(?:nga)?|செய்|பண்ணு)$", "", command, flags=re.I)
        if command.lower() in {"pause", "resume", "play", "நிறுத்து", "தொடரு"}:
            action = "pause" if command.lower() in {"pause", "நிறுத்து"} else "play"
            return self.invoke(request, "media_control", {"action": action}, approval_callback)
        if command.lower() in {"first video", "first one", "play first video", "play first one"}:
            return self.invoke(
                request,
                "youtube_play",
                {"query": self.context.last_tab or "video", "first": True},
                approval_callback,
            )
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
        clean = lower.strip(" .?!")
        if clean in {
            "increase volume",
            "volume up",
            "turn up volume",
            "louder",
            "volume konjam athigam pannu",
            "volume athigam pannu",
            "volume increase pannu",
        }:
            return {"action": "up"}
        if clean in {
            "decrease volume",
            "volume down",
            "turn down volume",
            "quieter",
            "volume konjam kammi pannu",
            "volume kammi pannu",
            "konjam kammi pannu",
            "volume decrease pannu",
        }:
            return {"action": "down"}
        if clean in {"mute", "mute volume", "volume mute pannu"}:
            return {"action": "mute"}
        if clean in {"unmute", "unmute volume", "volume unmute pannu"}:
            return {"action": "unmute"}
        m = re.match(r"^set\s+volume(?:\s+to)?\s+(\d{1,3})%?$", clean)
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
        clean = raw.strip(" .?!")
        clean_lower = clean.lower()
        if clean_lower in {"list windows", "open windows", "windows list"}:
            return {"title_substring": "", "action": "list"}

        # English prefix form: "minimize calculator", "restore chrome", "close window notepad"
        for action in ("minimize", "maximize", "restore", "focus", "close"):
            m = re.match(rf"^{action}\s+(?:window\s+)?(.+)$", clean, re.I)
            if m:
                target = m.group(1).strip()
                if target:
                    if target.lower() in {"it", "that", "that window", "this window"}:
                        resolved = self.context.resolve_window_target()
                        if resolved:
                            target = resolved
                    return {"title_substring": target, "action": action}

        # Tanglish / suffix form: "Andha window minimize pannu", "adha minimize pannu",
        # "Calculator minimize pannu"
        m_tan = re.match(
            r"^(?P<target>.+?)\s+(?P<action>minimize|maximize|restore|focus|close)"
            r"(?:\s+(?:pannu(?:nga)?|செய்|பண்ணு))?$",
            clean,
            re.I,
        )
        if m_tan:
            target = m_tan.group("target").strip()
            action = m_tan.group("action").lower()
            if target.lower() in {
                "andha window",
                "adha",
                "adhu",
                "andha",
                "indha window",
                "idha",
                "it",
                "that",
            }:
                resolved = self.context.resolve_window_target()
                if resolved:
                    target = resolved
                else:
                    return None
            return {"title_substring": target, "action": action}

        m = re.match(r"^switch\s+to\s+(.+)$", clean, re.I)
        if m:
            return {"title_substring": m.group(1).strip(), "action": "focus"}
        return None

    def _open_app(
        self, request: UserRequest, query: str, approval: ApprovalCallback | None
    ) -> CommandResponse:
        apps: list[Application]
        if not self.access.allows("launch_app", {}):
            return CommandResponse(
                request.request_id,
                "Check application permissions in Settings.",
                True,
                kind=ResponseKind.ACTION_ERROR,
            )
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
