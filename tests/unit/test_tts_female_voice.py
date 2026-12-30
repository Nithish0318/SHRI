"""Tests for female TTS voice selection, modular registry, pitch, Gemini Live, and persistence."""

from __future__ import annotations

from pathlib import Path

from shri.bootstrap import create_app_context
from shri.config.settings import SettingsStore
from shri.core.models import ProviderCapability
from shri.providers.gemini_live import GeminiLiveSession
from shri.ui.studio.presenter import StudioPresenter
from shri.voice.speech_output import SpeechOutputQueue
from shri.voice.tts_registry import (
    MISSING_FEMALE_VOICE_MESSAGE,
    TtsEngineDescriptor,
    TtsEngineRegistry,
    TtsVoiceInfo,
    select_female_voice,
)
from shri.voice.win32_tts import WindowsSapiTts


def test_metadata_female_voice_selection_never_blindly_picks_male() -> None:
    # Male voice at index 0, female voice at index 1
    voices = [
        TtsVoiceInfo(
            id="TTS_DAVID",
            name="Microsoft David Desktop",
            description="Microsoft David Desktop - English (United States)",
            gender="male",
            language_code="en-US",
            language_name="English",
            source="sapi",
        ),
        TtsVoiceInfo(
            id="TTS_ZIRA",
            name="Microsoft Zira Desktop",
            description="Microsoft Zira Desktop - English (United States)",
            gender="female",
            language_code="en-US",
            language_name="English",
            source="sapi",
        ),
        TtsVoiceInfo(
            id="TTS_VALLUVAR",
            name="Microsoft Valluvar",
            description="Microsoft Valluvar - Tamil (India)",
            gender="male",
            language_code="ta-IN",
            language_name="Tamil",
            source="onecore",
        ),
    ]

    # Auto-select picks female Zira, never David[0]
    selected, err = select_female_voice(voices, preferred_language="Tanglish")
    assert err is None
    assert selected is not None
    assert selected.name == "Microsoft Zira Desktop"
    assert selected.is_female is True

    # Even for Tamil when only a male Tamil voice exists, female_only picks female Zira (not male Valluvar)
    selected_ta, err_ta = select_female_voice(voices, preferred_language="Tamil")
    assert err_ta is None
    assert selected_ta is not None
    assert selected_ta.is_female is True

    # If a female Tamil voice IS installed, Tamil preference picks it
    voices_with_ta_female = [
        *voices,
        TtsVoiceInfo(
            id="TTS_TAMIL_F",
            name="Microsoft Ananya",
            description="Microsoft Ananya - Tamil (India)",
            gender="female",
            language_code="ta-IN",
            language_name="Tamil",
            source="sapi",
        ),
    ]
    selected_ta_f, err_ta_f = select_female_voice(
        voices_with_ta_female, preferred_language="Tamil"
    )
    assert err_ta_f is None
    assert selected_ta_f is not None
    assert selected_ta_f.name == "Microsoft Ananya"


def test_missing_female_voice_returns_clear_setup_message() -> None:
    male_only = [
        TtsVoiceInfo(
            id="TTS_DAVID",
            name="Microsoft David Desktop",
            description="Microsoft David Desktop - English (United States)",
            gender="male",
            language_code="en-US",
            language_name="English",
        )
    ]
    selected, err = select_female_voice(male_only, preferred_language="English", female_only=True)
    assert selected is None
    assert err == MISSING_FEMALE_VOICE_MESSAGE


def test_win32_tts_pitch_formatting_and_registry() -> None:
    tts = WindowsSapiTts(pitch=3)
    payload, flags = tts._format_utterance("Hello <SHRI> & world")
    assert flags == 8  # SVSFIsXML
    assert payload == '<pitch absmiddle="3">Hello &lt;SHRI&gt; &amp; world</pitch>'

    tts_flat = WindowsSapiTts(pitch=0)
    payload0, flags0 = tts_flat._format_utterance("Hello")
    assert flags0 == 0
    assert payload0 == "Hello"

    reg = TtsEngineRegistry()
    reg.register(
        TtsEngineDescriptor(
            engine_id="win32_sapi",
            display_name="Windows SAPI",
            supports_pitch=True,
            available=True,
            description="Local SAPI",
            factory=lambda **kw: WindowsSapiTts(**kw),
        )
    )
    engine = reg.create("win32_sapi", pitch=2)
    assert isinstance(engine, WindowsSapiTts)


def test_gemini_live_uses_supported_feminine_voice() -> None:
    live = GeminiLiveSession(enabled=True)
    assert live.voice_name == "Aoede"
    assert live.set_voice("Kore") == "Kore"
    assert live.set_voice("InvalidMaleVoice") == "Aoede"


def test_voice_settings_persist_across_restarts(tmp_runtime_dir: Path) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        settings_box = [ctx.settings]
        presenter = StudioPresenter(
            controller=ctx.controller,
            request_handler=ctx.request_handler,
            settings_store=ctx.settings_store,
            get_settings=lambda: settings_box[0],
            update_settings=lambda s: settings_box.__setitem__(0, s),
            notes=ctx.notes,
            reminders=ctx.reminders,
            usage_tracker=ctx.usage_tracker,
            provider_capabilities=[
                ProviderCapability(
                    provider_id="local_commands",
                    text=True,
                    offline=True,
                    billing_type="free_local",
                )
            ],
            provider_models={},
            selected_models={},
            voice_service=ctx.voice_service,
        )

        updated = presenter.update_voice_settings(
            {
                "ttsVoice": "Microsoft Zira Desktop - English (United States)",
                "ttsPitch": 4,
                "ttsSpeed": 1.1,
                "ttsVolume": 0.85,
                "ttsFemaleOnly": True,
                "geminiLiveVoice": "Kore",
                "language": "English",
            }
        )
        assert updated["ttsVoice"] == "Microsoft Zira Desktop - English (United States)"
        assert updated["ttsPitch"] == 4
        assert updated["geminiLiveVoice"] == "Kore"

        # Simulate restart by loading from disk
        reloaded = SettingsStore(tmp_runtime_dir / "settings.json").load()
        assert reloaded.tts_voice == "Microsoft Zira Desktop - English (United States)"
        assert reloaded.tts_pitch == 4
        assert reloaded.tts_speed == 1.1
        assert reloaded.tts_volume == 0.85
        assert reloaded.tts_female_only is True
        assert reloaded.gemini_live_voice == "Kore"
        assert reloaded.language == "English"
    finally:
        ctx.shutdown()


def test_speech_output_interrupt_and_engine_swap() -> None:
    class FakeTts:
        def __init__(self) -> None:
            self.stopped = False
            self.spoken: list[str] = []

        def list_voices(self) -> list[str]:
            return ["Fake Female Voice"]

        def speak(self, text: str, *, language: str = "English") -> bool:
            self.spoken.append(f"{language}:{text}")
            return True

        def stop(self) -> None:
            self.stopped = True

    e1 = FakeTts()
    q = SpeechOutputQueue(e1)
    assert q.enqueue("Vanakkam", language="Tanglish") is True
    assert e1.spoken == ["Tanglish:Vanakkam"]

    e2 = FakeTts()
    q.set_engine(e2)
    assert e1.stopped is True
    assert q.list_voices() == ["Fake Female Voice"]
