"""Safe YAML personality loader."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

import yaml


@dataclass(frozen=True, slots=True)
class PersonalityProfile:
    assistant_name: str = "Shri"
    owner_name: str = "Nithish"
    default_language: str = "Tanglish"
    tone: str = "friendly_concise"
    preserve_technical_terms: bool = True
    ask_when_uncertain: bool = True
    report_verified_only: bool = True
    response_length: str = "concise"
    humor: str = "subtle"


def load_personality() -> PersonalityProfile:
    """Load personality.yaml using yaml.safe_load."""
    raw_text = (
        resources.files("shri.config").joinpath("personality.yaml").read_text(encoding="utf-8")
    )
    data = yaml.safe_load(raw_text)
    if not isinstance(data, dict):
        return PersonalityProfile()
    return PersonalityProfile(
        assistant_name=str(data.get("assistant_name", "Shri")),
        owner_name=str(data.get("owner_name", "Nithish")),
        default_language=str(data.get("default_language", "Tanglish")),
        tone=str(data.get("tone", "friendly_concise")),
        preserve_technical_terms=bool(data.get("preserve_technical_terms", True)),
        ask_when_uncertain=bool(data.get("ask_when_uncertain", True)),
        report_verified_only=bool(data.get("report_verified_only", True)),
        response_length=str(data.get("response_length", "concise")),
        humor=str(data.get("humor", "subtle")),
    )
