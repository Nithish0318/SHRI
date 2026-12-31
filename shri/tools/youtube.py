"""A dedicated Playwright session owned by the foreground executor."""

import re
import time
from typing import Any
from urllib.parse import quote_plus

from pydantic import Field

from shri.core.cancellation import checkpoint
from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec
from shri.tools.windows import default_win32_media_control, default_win32_volume_control


class VideoArgs(StrictToolArgs):
    """Search and play one YouTube video by artist, title or keywords."""

    first: bool = False
    query: str = Field(min_length=1, max_length=400)


def select_video(query: str, results: list[dict[str, str]]) -> tuple[str, str]:
    terms = set(re.findall(r"\w+", query.casefold())) - {
        "a",
        "the",
        "from",
        "song",
        "video",
        "on",
        "youtube",
        "by",
        "of",
        "in",
        "paly",
        "play",
    }
    matches = []
    for item in results:
        href = item.get("href", "")
        if item.get("is_ad") or "googleads" in href or "/aclk" in href:
            continue
        match = re.match(r"^/watch\?v=([\w-]{11})(?:&|$)", href, re.ASCII)
        title = item.get("title", "")
        channel = item.get("channel", "")
        haystack = f"{title} {channel}".casefold()
        score = sum(word in haystack for word in terms)
        if match and (not terms or (score and score * 2 >= len(terms))):
            matches.append((score, match[1], title))
    if not matches:
        raise ValueError("No matching video")
    _, video, title = max(matches, key=lambda row: row[0])
    return video, title


class YouTube:
    driver: Any = None
    browser: Any = None
    page: Any = None
    video_id = ""
    base_url: str = "https://www.youtube.com"

    def close(self) -> None:
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.driver:
                self.driver.stop()
            self.driver = self.browser = self.page = None

    def spec(self) -> ToolSpec:
        return ToolSpec(
            "youtube_play",
            "Play matching YouTube video",
            VideoArgs,
            RiskLevel.LOW_RISK,
            "media_audio",
            85,
            lambda args: f"Search and play on YouTube: {args.model_dump()['query']}",
            self.execute,
        )

    def execute(self, args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, VideoArgs)
        try:
            from playwright.sync_api import sync_playwright

            if not self.page or self.page.is_closed():
                self.close()
                self.driver = sync_playwright().start()
                engine = self.driver.chromium
                try:
                    self.browser = engine.launch(channel="msedge", headless=False, timeout=8000)
                except Exception:
                    self.browser = engine.launch(headless=False, timeout=5000)
                self.page = self.browser.new_page(accept_downloads=False)
                self.page.set_default_timeout(5000)
            page = self.page
            self.video_id = ""
            base = self.base_url.rstrip("/")
            checkpoint()
            page.goto(
                f"{base}/results?search_query=" + quote_plus(args.query),
                wait_until="domcontentloaded",
            )
            if not page.url.startswith(f"{base}/results?"):
                raise ValueError
            links = page.locator("ytd-video-renderer a#video-title")
            links.first.wait_for()
            results = links.evaluate_all(
                "els=>els.slice(0,12).map(a=>({href:a.getAttribute('href')||'',title:a.innerText}))"
            )
            video, title = select_video(args.query, results[:1] if args.first else results)
            # Use a user gesture on the matching result so normal autoplay policy applies.
            checkpoint()
            page.locator(
                f'ytd-video-renderer a#video-title[href^="/watch?v={video}"]'
            ).first.click()
            page.wait_for_url(f"{base}/watch?v={video}*", wait_until="commit")
            self.video_id = video
            if not self.active():
                raise ValueError
            page.wait_for_selector("#movie_player video.html5-main-video", state="attached")
            # Only use the normal Skip button when YouTube offers it.
            deadline = time.monotonic() + 35
            while page.locator("#movie_player.ad-showing").count():
                if time.monotonic() >= deadline or not self.active():
                    raise TimeoutError
                skip = page.locator(
                    "#movie_player .ytp-skip-ad-button:visible, "
                    "#movie_player .ytp-ad-skip-button:visible"
                ).first
                if skip.is_visible():
                    checkpoint()
                    skip.click(timeout=1500)
                page.wait_for_timeout(500)
            button = page.locator(".ytp-play-button")
            if (
                page.evaluate(
                    "()=>document.querySelector('#movie_player video.html5-main-video').paused"
                )
                and button.is_visible()
            ):
                checkpoint()
                button.click(timeout=1500)
            if self.active() and self._control("play", 15000)[0]:
                return ActionStatus.VERIFIED, video, "Playing on YouTube: " + title
        except Exception:
            pass
        return (
            ActionStatus.FAILED,
            "unverified",
            "YouTube playback unverified. Check results, consent or browser.",
        )

    def active(self) -> bool:
        base = self.base_url.rstrip("/")
        return bool(
            self.page
            and not self.page.is_closed()
            and self.video_id
            and self.page.url.split("&")[0] == f"{base}/watch?v=" + self.video_id
        )

    def media(self, action: str) -> tuple[bool, str]:
        if not self.active() or action not in ("pause", "play"):
            return default_win32_media_control(action)
        return self._control(action, 4000)

    def _control(self, action: str, timeout: int) -> tuple[bool, str]:
        try:
            self.page.wait_for_function(
                "()=>document.querySelector('#movie_player video.html5-main-video')",
                timeout=2000,
            )
            checkpoint()
            start = self.page.evaluate(
                """pause=>{const v=document.querySelector('#movie_player video.html5-main-video');
                if(pause)v.pause();else v.play().catch(()=>{});return v.currentTime}""",
                action == "pause",
            )
            self.page.wait_for_function(
                """([pause,start])=>{
                const v=document.querySelector('#movie_player video.html5-main-video');
                return v && (pause?v.paused: !document.querySelector('.ad-showing') &&
                !v.paused && !v.ended && v.readyState>=3 && v.currentTime>start+0.35)}""",
                arg=[action == "pause", start],
                timeout=timeout,
            )
            return self.active(), "video state"
        except Exception:
            return False, "unverified"

    def volume(self, action: str, level: int | None) -> tuple[bool, str]:
        if not self.active():
            return default_win32_volume_control(action, level)
        if action == "set" and level is None:
            return False, "missing level"
        checkpoint()
        ok = self.page.evaluate(
            """([a,n])=>{const v=document.querySelector('#movie_player video.html5-main-video');
            if(a==='mute'||a==='unmute'){v.muted=a==='mute';return v.muted===(a==='mute')}
            const target=a==='set'?n/100:Math.min(1,Math.max(0,v.volume+(a==='up'?0.1:-0.1)));
            v.volume=target;return Math.abs(v.volume-target)<0.001}""",
            [action, level],
        )
        return bool(ok), "video volume"
