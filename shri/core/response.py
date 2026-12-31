"""Response semantics shared by local commands, providers and speech adapters."""

from enum import StrEnum, auto


class ResponseKind(StrEnum):
    ACTION_SUCCESS = auto()
    ACTION_PENDING = auto()
    CONFIRMATION_REQUIRED = auto()
    CONVERSATION = auto()
    ACTION_ERROR = auto()
    CLARIFICATION_REQUIRED = auto()
