"""Voice pipeline coordinator handling push-to-talk, partial safety, and barge-in."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from shri.application.execute_tool import ApprovalCallback
from shri.application.handle_request import CommandResponse, RequestHandler
from shri.core.models import RequestOrigin, UserRequest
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
        on_route_spoken: Callable[[UserRequest], str] | None = None,
        approval_callback: ApprovalCallback | None = None,
    ) -> None:
        self._controller = controller
        self._handler = handler
        self._audio_queue = audio_queue
        self._speech_output = speech_output
        self._on_route_spoken = on_route_spoken
        self._approval_callback = approval_callback

    def handle_transcript(self, event: TranscriptEvent) -> CommandResponse | None:
        """Never execute partial transcripts; handle 'Shri, stop' immediately."""
        if not event.is_executable:
            return None
        cleaned = event.text.strip()
        if not cleaned:
            return None

        normalized = cleaned.lower().rstrip(".!?")
        if normalized in {"shri, stop", "shri stop", "stop"}:
            self.interrupt("voice_stop")
            return CommandResponse(
                request_id="voice-stop",
                reply_text="Stopped.",
                handled_locally=True,
            )

        token = self._controller.new_request_token()
        req = UserRequest(
            request_id=uuid.uuid4().hex[:12],
            origin=RequestOrigin.SPOKEN,
            text=cleaned,
            locale=event.language,
            cancellation=token,
        )
        local_resp = self._handler.handle(
            req,
            approval_callback=self._approval_callback,
        )
        ambiguous_open = local_resp.needs_clarification and cleaned.lower().startswith("open ")
        if self._on_route_spoken is None or (local_resp.handled_locally and not ambiguous_open):
            return local_resp
        reply_text = self._on_route_spoken(req)
        return CommandResponse(
            request_id=req.request_id,
            reply_text=reply_text,
            handled_locally=False,
        )

    def interrupt(self, reason: str = "barge_in") -> None:
        """Immediately clear audio/TTS queues and stop active tasks."""
        self._audio_queue.clear()
        self._speech_output.interrupt()
        self._controller.stop_all(reason)
