"""Unit tests for P3: bilingual voice-over helpers."""

from __future__ import annotations

from types import SimpleNamespace

from videogen.bilingual import (
    apply_translations,
    bilingual_output_paths,
    build_dub_filter,
    fit_tempo,
    iso_639_2,
    translate_narration,
    voice_for_language,
    voice_languages,
)
from videogen.config import VoiceConfig
from videogen.planner import Scene, VideoPlan
from videogen.voice import _audio_cache_key


def _plan() -> VideoPlan:
    return VideoPlan(
        title="Test",
        total_target_secs=60,
        accent_color="#6366f1",
        secondary_color="#818cf8",
        font_heading="Inter",
        font_body="Inter",
        voice_id="Rachel",
        scenes=[
            Scene(index=1, type="title", heading="Hi", narration="Welcome."),
            Scene(index=2, type="outro", heading="Bye", narration="Thanks for watching."),
        ],
        demo_flows=[],
    )


class TestVoiceConfigLanguages:
    def test_languages_normalized_and_deduped(self) -> None:
        cfg = VoiceConfig(  # type: ignore[arg-type]
            languages=["HI", " es", "hi", ""], voices={"HI": "Swara"}
        )
        assert cfg.languages == ["hi", "es"]
        assert cfg.voices == {"hi": "Swara"}

    def test_string_language_is_accepted(self) -> None:
        cfg = VoiceConfig(languages="hi")  # type: ignore[arg-type]
        assert cfg.languages == ["hi"]


class TestLanguageHelpers:
    def test_voice_languages_skips_english(self) -> None:
        cfg = SimpleNamespace(voice=SimpleNamespace(languages=["en", "hi", "HI", "es"]))
        assert voice_languages(cfg) == ["hi", "es"]

    def test_voice_for_language_explicit_map_wins(self) -> None:
        cfg = SimpleNamespace(
            voice=SimpleNamespace(
                languages=["hi"], voices={"hi": "Swara"}, provider="edge_tts", voice_id="Rachel"
            )
        )
        assert voice_for_language(cfg, "hi") == "Swara"

    def test_voice_for_language_uses_language_default(self) -> None:
        cfg = SimpleNamespace(
            voice=SimpleNamespace(
                languages=["hi"], voices={}, provider="edge_tts", voice_id="Rachel"
            )
        )
        assert voice_for_language(cfg, "hi") == "hi-IN-SwaraNeural"

    def test_voice_for_language_elevenlabs_keeps_configured(self) -> None:
        cfg = SimpleNamespace(
            voice=SimpleNamespace(
                languages=["hi"], voices={}, provider="elevenlabs", voice_id="Rachel"
            )
        )
        assert voice_for_language(cfg, "hi") == "Rachel"

    def test_iso_639_2(self) -> None:
        assert iso_639_2("hi") == "hin"
        assert iso_639_2("es") == "spa"


class TestTranslation:
    def test_apply_translations_replaces_narration(self) -> None:
        translated = apply_translations(_plan(), {1: "Bienvenido.", 2: "Gracias."})
        assert translated.scenes[0].narration == "Bienvenido."
        assert translated.scenes[1].narration == "Gracias."
        assert _plan().scenes[0].narration == "Welcome."  # original untouched

    def test_translate_narration_splits_on_separator(self) -> None:
        class FakeLLM:
            def complete(self, **_: object) -> str:
                return "Bienvenido.\n---\nGracias por ver."

        texts = translate_narration(_plan(), "es", FakeLLM())
        assert texts == {1: "Bienvenido.", 2: "Gracias por ver."}

    def test_translate_narration_short_response_keeps_extra_english(self) -> None:
        class FakeLLM:
            def complete(self, **_: object) -> str:
                return "Bienvenido."

        texts = translate_narration(_plan(), "es", FakeLLM())
        assert texts == {1: "Bienvenido."}
        translated = apply_translations(_plan(), texts)
        assert translated.scenes[1].narration == "Thanks for watching."


class TestAudioTiming:
    def test_fit_tempo_speeds_up_long_translation(self) -> None:
        assert fit_tempo(12.0, 10.0) == 1.2

    def test_fit_tempo_slows_down_short_translation(self) -> None:
        assert fit_tempo(8.0, 10.0) == 0.8

    def test_fit_tempo_clamped(self) -> None:
        assert fit_tempo(100.0, 10.0) == 1.35
        assert fit_tempo(1.0, 10.0) == 0.75
        assert fit_tempo(0.0, 10.0) == 1.0

    def test_build_dub_filter_pads_and_trims_each_scene(self) -> None:
        flt = build_dub_filter([(10.0, 1.0), (15.0, 1.2)])
        assert "apad=whole_dur=10.000,atrim=start=0:duration=10.000" in flt
        assert "atempo=1.200" in flt
        assert "concat=n=2:v=0:a=1[aout]" in flt

    def test_build_dub_filter_single_scene(self) -> None:
        flt = build_dub_filter([(5.0, 1.0)])
        assert flt.endswith("[a0]anull[aout]")


class TestVoiceCacheAndPaths:
    def test_language_changes_voice_cache_key(self) -> None:
        base = _audio_cache_key("hi", "Rachel", "m", "edge_tts", 1.0, 0)
        assert base != _audio_cache_key("hi", "Rachel", "m", "edge_tts", 1.0, 0, "es")

    def test_bilingual_output_paths(self, tmp_path) -> None:
        paths = bilingual_output_paths(tmp_path, "hi")
        assert paths["captioned"].name == "video_hi_captioned.mp4"
        assert paths["subtitled"].name == "video_hi_subtitled.mp4"
