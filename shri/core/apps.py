"""Platform-independent application identities and conservative name matching."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Protocol


def key(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    text = text.replace("++", " plus plus ").replace("#", " sharp ")
    return "".join(c for c in text if c.isalnum() or unicodedata.category(c).startswith("M"))


@dataclass(frozen=True, slots=True)
class Application:
    name: str
    target: str
    source: str
    shortcut: str = ""
    publisher: str = ""
    aliases: tuple[str, ...] = ()
    trusted: bool = False
    packaged: bool = False
    custom: bool = False

    @property
    def id(self) -> str:
        return "app_" + hashlib.sha256(self.target.casefold().encode()).hexdigest()[:24]


def match_apps(query: str, apps: list[Application]) -> list[Application]:
    needle = key(query)
    if not needle or len(needle) > 120:
        return []
    scores = []
    for app in apps:
        score = 0.0
        for label in (app.name, *app.aliases):
            candidate = key(label)
            if not candidate:
                continue
            if candidate == needle:
                score = 1.0
                break
            if len(needle) >= 3 and needle in candidate:
                score = max(score, 0.92)
            elif len(needle) >= 4 and len(candidate) >= 4:
                ratio = SequenceMatcher(None, needle, candidate).ratio()
                if (
                    ratio >= 0.84
                    and min(len(needle), len(candidate)) >= max(len(needle), len(candidate)) * 0.8
                ):
                    score = max(score, min(0.89, ratio))
        if score:
            scores.append((score, app))
    best = max((score for score, _ in scores), default=0)
    return [
        a
        for score, a in sorted(scores, key=lambda row: (-row[0], row[1].name.casefold()))
        if score >= best - (0 if best == 1 else 0.045)
    ]


def launch_query(text: str) -> str | None:
    m = re.fullmatch(
        r"(?:(?:can|could|would) you |please |தயவுசெய்து )?"
        r"(?:(?:open|launch|start|run)\s+(.+?)|"
        r"(.+?)\s+(?:open|launch|start|திற|திறக்கவும்)(?:\s+(?:pannu(?:nga)?|செய்|பண்ணு))?)[.?!]*",
        text.strip(),
        re.I,
    )
    if not m:
        return None
    return (m[1] or m[2]).strip()


class ApplicationCatalog(Protocol):
    """Read local inventory and edit user preferences from the desktop UI."""

    apps: dict[str, Application]
    folders: list[str]
    aliases: dict[str, list[str]]
    updated: float
    error: str

    @property
    def busy(self) -> bool: ...
    def refresh(self) -> None: ...
    def change(self, action: str, value: str, aliases: str = "") -> None: ...
