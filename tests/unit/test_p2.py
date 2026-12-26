"""Unit tests for P2 features: presets, brand fonts, voice controls."""

from __future__ import annotations

from types import SimpleNamespace

from videogen.planner import Scene
from videogen.presets import apply_preset, get_preset
from videogen.voice import _audio_cache_key


def _settings(**input_overrides: object) -> SimpleNamespace:
    input_cfg = SimpleNamespace(
        video_type="hackathon_demo",
        target_length_secs=480,
        tone="engaging",
        model_fields_set=set(input_overrides.keys()),
    )
    for key, value in input_overrides.items():
        setattr(input_cfg, key, value)
    return SimpleNamespace(
        input=input_cfg,
        pacing=SimpleNamespace(
            scene_min_secs=8, scene_max_secs=45, total_tolerance_secs=30, model_fields_set=set()
        ),
        captions=SimpleNamespace(font_size_px=44, model_fields_set=set()),
    )


class TestPresets:
    def test_unknown_type_falls_back_to_explainer(self) -> None:
        assert get_preset("something_else").video_type == "explainer"
        assert get_preset(None).video_type == "explainer"

    def test_preset_applies_when_fields_not_set(self) -> None:
        cfg = _settings()
        preset = apply_preset(cfg)  # type: ignore[arg-type]
        assert preset.video_type == "hackathon_demo"
        assert cfg.input.target_length_secs == 180
        assert cfg.input.tone == "exciting"
        assert cfg.pacing.scene_min_secs == 6
        assert cfg.pacing.scene_max_secs == 40

    def test_explicit_values_win(self) -> None:
        cfg = _settings(target_length_secs=300, tone="professional")
        apply_preset(cfg)  # type: ignore[arg-type]
        assert cfg.input.target_length_secs == 300
        assert cfg.input.tone == "professional"

    def test_default_values_are_replaced(self) -> None:
        cfg = _settings()
        cfg.input.target_length_secs = 480
        cfg.input.tone = "engaging"
        apply_preset(cfg)  # type: ignore[arg-type]
        assert cfg.input.target_length_secs == 180
        assert cfg.captions.font_size_px == 44


class TestVoiceSceneControls:
    def test_scene_speed_and_pause_in_cache_key(self) -> None:
        base = _audio_cache_key("hi", "Rachel", "m", "edge_tts", 1.0, 0)
        assert base != _audio_cache_key("hi", "Rachel", "m", "edge_tts", 1.0, 500)
        assert base != _audio_cache_key("hi", "Rachel", "m", "edge_tts", 1.25, 0)

    def test_scene_fields_validate(self) -> None:
        scene = Scene(
            index=1,
            type="title",
            heading="Hi",
            narration="Hello.",
            voice_speed=1.25,
            voice_pause_ms=400,
        )
        assert scene.voice_speed == 1.25
        assert scene.voice_pause_ms == 400
