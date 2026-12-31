"""Voice pipeline coordinator handling push-to-talk, partial safety, and barge-in."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable

from shri.application.execute_tool import ApprovalCallback
from shri.application.handle_request import CommandResponse, RequestHandler
from shri.application.routing import RoutedReply
from shri.core.cancellation import CancellationToken
from shri.core.models import RequestOrigin, UserRequest
from shri.core.response import ResponseKind
from shri.services.lifecycle import AssistantController
from shri.voice.audio import BoundedAudioQueue
from shri.voice.speech_output import SpeechOutputQueue
from shri.voice.tinyasr import TranscriptEvent


class VoicePipeline:
    """Coordinates audio queues, ASR transcripts, and immediate interruption."""

    def __init__(
        self,
        *,
        controller: AssistantController,
        handler: RequestHandler,
        audio_queue: BoundedAudioQueue,
        speech_output: SpeechOutputQueue,
        on_route_spoken: Callable[[UserRequest], str | RoutedReply] | None = None,
        approval_callback: ApprovalCallback | None = None,
    ) -> None:
        self._controller = controller
        self._handler = handler
        self._audio_queue = audio_queue
        self._speech_output = speech_output
        self._on_route_spoken = on_route_spoken
        self._approval_callback = approval_callback
        self.last_search = ""
        self._active_token: CancellationToken | None = None

    def handle_transcript(
        self, event: TranscriptEvent, *, local_only: bool = False
    ) -> CommandResponse | None:
        """Never execute partial transcripts; handle 'Shri, stop' immediately."""
        if not event.is_executable:
            return None
        cleaned = event.text.strip()
        if not cleaned:
            return None

        normalized = cleaned.lower().rstrip(".!?")
        if normalized in {"shri, stop", "shri stop", "stop", "end conversation", "mute microphone"}:
            self.interrupt("voice_stop")
            return CommandResponse(
                request_id="voice-stop",
                reply_text="Stopped.",
                kind=ResponseKind.ACTION_SUCCESS,
                handled_locally=True,
            )

        cleaned = cleaned.rstrip(" .!?")
        # TinyASR can join an imperative to a title-cased app name.
        cleaned = re.sub(r"^((?i:open|launch|start))(?=[A-Z][a-z])", r"\1 ", cleaned)
        search = re.fullmatch(
            r"(?:search(?: on)?(?: youtube)? for|search youtube) (.+)", cleaned, re.I
        )
        if search:
            cleaned = "search youtube for " + search[1]
        if normalized in {"pause the video", "pause video", "pause music"}:
            cleaned = "pause"
        if normalized in {"resume the video", "resume video"}:
            cleaned = "resume"
        token = self._controller.new_request_token()
        req = UserRequest(
            request_id=uuid.uuid4().hex[:12],
            origin=RequestOrigin.SPOKEN,
            text=cleaned,
            locale=event.language,
            cancellation=token,
        )
        self._active_token = token
        try:
            return self._route_turn(req, normalized, search, local_only)
        finally:
            self._active_token = None
            self._controller.finish_request(token)

    def cancel_turn(self) -> None:
        token = self._active_token
        if token:
            token.cancel()

    def _route_turn(
        self, req: UserRequest, normalized: str, search: re.Match[str] | None, local_only: bool
    ) -> CommandResponse:
        if normalized in {"play the first video", "play first video", "play the first result"}:
            if not self.last_search:
                return CommandResponse(
                    req.request_id, "What should I search for?", True, needs_clarification=True
                )
            return self._handler.invoke(
                req,
                "youtube_play",
                {"query": self.last_search, "first": True},
                self._approval_callback,
            )
        local_resp = self._handler.handle(
            req,
            approval_callback=self._approval_callback,
        )
        if search:
            self.last_search = (
                search[1]
                if local_resp.kind in {ResponseKind.ACTION_SUCCESS, ResponseKind.ACTION_PENDING}
                else ""
            )
        if local_only or self._on_route_spoken is None or local_resp.handled_locally:
            return local_resp
        reply_text = self._on_route_spoken(req)
        if isinstance(reply_text, RoutedReply):
            return CommandResponse(
                req.request_id,
                reply_text.reply_text,
                reply_text.handled_locally,
                kind=reply_text.kind,
            )
        return CommandResponse(
            request_id=req.request_id,
            reply_text=reply_text,
            handled_locally=False,
        )

    def interrupt(self, reason: str = "barge_in") -> None:
        """Immediately clear audio/TTS queues and stop active tasks."""
        self._audio_queue.clear()
        self._speech_output.interrupt()
        if reason != "barge_in":
            self._controller.stop_all(reason)
