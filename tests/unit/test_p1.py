"""Unit tests for P1 additions: plan checks, ASS captions, LLM adapter, voice keys."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from videogen.caption_burn import build_ass
from videogen.llm import LLMClient
from videogen.planner import DemoFlow, DemoStep, Scene, VideoPlan, validate_plan
from videogen.voice import _audio_cache_key


def _plan(scenes: list[Scene], flows: list[DemoFlow] | None = None) -> VideoPlan:
    return VideoPlan(
        title="Test",
        total_target_secs=60,
        accent_color="#6366f1",
        secondary_color="#818cf8",
        font_heading="Inter",
        font_body="Inter",
        voice_id="Rachel",
        demo_flows=flows or [],
        scenes=scenes,
    )


def _title(index: int = 1, heading: str = "Hello") -> Scene:
    return Scene(index=index, type="title", heading=heading, narration="Welcome.")


class TestValidatePlan:
    def test_valid_plan(self) -> None:
        assert validate_plan(_plan([_title()])) == []

    def test_missing_demo_flow(self) -> None:
        scene = Scene(
            index=1, type="live_demo", heading="Demo", narration="Demo.", demo_flow="main"
        )
        issues = validate_plan(_plan([scene]))
        assert any("demo_flow 'main'" in issue for issue in issues)

    def test_demo_flow_ok(self) -> None:
        flow = DemoFlow(
            name="main",
            description="Main flow",
            estimated_secs=20,
            steps=[
                DemoStep(
                    action="click",
                    target="role=button[name='Go']",
                    narration_cue="Click go.",
                )
            ],
        )
        scene = Scene(
            index=1, type="live_demo", heading="Demo", narration="Demo.", demo_flow="main"
        )
        assert validate_plan(_plan([scene], [flow])) == []

    def test_duplicate_index(self) -> None:
        issues = validate_plan(_plan([_title(1), _title(1)]))
        assert any("duplicated" in issue for issue in issues)

    def test_stat_needs_value(self) -> None:
        scene = Scene(index=1, type="stat", heading="Stat", narration="Big number.")
        issues = validate_plan(_plan([scene]))
        assert any("stat_value" in issue for issue in issues)


class TestAssCaptions:
    SRT = "1\n00:00:01,000 --> 00:00:03,000\nHello {world} again\n"

    def test_word_highlight_events(self) -> None:
        ass = build_ass(self.SRT, accent_color="#6366f1", demo_ranges=[])
        assert "Style: Caption,Inter,44" in ass
        dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
        # Three words, each gets its own event
        assert len(dialogues) == 3
        assert "&H00F16663&" in dialogues[0]
        assert "(world)" in dialogues[1]  # braces are escaped

    def test_demo_style_in_range(self) -> None:
        ass = build_ass(self.SRT, demo_ranges=[(0.0, 5.0)])
        dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
        assert all(",CaptionDemo," in line for line in dialogues)


class TestLLMAdapter:
    def _cfg(self, provider: str, key: str) -> SimpleNamespace:
        cfg = SimpleNamespace(
            llm=SimpleNamespace(provider=provider, model="gemini-2.5-flash", max_tokens=100, temperature=0.3),
            gemini_api_key=None,
            anthropic_api_key=None,
        )
        if key == "gemini":
            cfg.gemini_api_key = "test"
        elif key == "anthropic":
            cfg.anthropic_api_key = "test"
        return cfg

    def test_auto_prefers_gemini(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        client = LLMClient(self._cfg("auto", "gemini"))  # type: ignore[arg-type]
        assert client.provider == "gemini"
        assert client.model == "gemini-2.5-flash"

    def test_anthropic_provider_picks_claude_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        client = LLMClient(self._cfg("anthropic", "anthropic"))  # type: ignore[arg-type]
        assert client.provider == "anthropic"
        assert client.model.startswith("claude")

    def test_no_key_provider(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        client = LLMClient(self._cfg("auto", "none"))  # type: ignore[arg-type]
        assert client.provider == "none"
        assert "no provider" in client.describe()


class TestVoiceCacheKey:
    def test_provider_and_speed_change_key(self) -> None:
        base = _audio_cache_key("hello", "Rachel", "m", "edge_tts", 1.0)
        assert base != _audio_cache_key("hello", "Rachel", "m", "elevenlabs", 1.0)
        assert base != _audio_cache_key("hello", "Rachel", "m", "edge_tts", 1.2)
        assert base == _audio_cache_key("hello", "Rachel", "m", "edge_tts", 1.0)
