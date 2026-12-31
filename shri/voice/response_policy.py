"""Decide what may be spoken independently of the UI transcript."""

import re

from shri.core.response import ResponseKind

_TECHNICAL = re.compile(
    r"(?:[a-z][\w+.-]*://|www\.|\b[\w-]+\.[a-z]{2,}\b|[\\/]|[{}\[\]]|\x60\x60\x60|"
    r"\b(?:pid|process\s+id|traceback|exception|stack trace|error code|api error|"
    r"http(?:s)?\s*\d{3}|request_id|tool_id|tool_name|tool_call|status_code|"
    r"exit code|stderr|stdout|\w+error)\b|"
    r"\w+\s*=\s*\S|\b(?:arguments|evidence|metadata|status|error|code)\s*:|"
    r"\b(?:4\d\d|5\d\d)\s+(?:bad|not found|unauthorized|forbidden|internal))",
    re.I,
)


class VoiceResponsePolicy:
    @staticmethod
    def speech(kind: ResponseKind, text: str) -> str:
        if kind == ResponseKind.CONFIRMATION_REQUIRED:
            return "Shall I go ahead? Please confirm on screen."
        if kind == ResponseKind.CLARIFICATION_REQUIRED:
            question = text.partition("?")[0].strip()
            if not question or len(question) > 90 or _TECHNICAL.search(question) or "?" not in text:
                return "Could you give me a little more detail?"
            return question + "?"
        if kind != ResponseKind.CONVERSATION:
            return ""
        # Keep conversational prose around examples. Never narrate code, structured
        # payloads or the lines following a traceback.
        if text.startswith("Time ippo "):
            text = text.partition(" (")[0]
        prose = re.sub(r"```[\s\S]*?(?:```|$)", "", text)
        prose = re.split(r"(?i)traceback|stack trace", prose, maxsplit=1)[0]
        if prose.lstrip().startswith(("{", "[")):
            return ""
        lines = []
        for line in prose.splitlines():
            clean = line.strip().lstrip("-# ").replace("**", "")
            if not clean or _TECHNICAL.search(clean) or clean.endswith(":"):
                continue
            lines.append(clean)
        return " ".join(lines)
