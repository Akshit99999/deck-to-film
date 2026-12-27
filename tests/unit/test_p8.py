"""Tests for output scaling (4K), scaled captions, capture size, and word timings."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from videogen.caption_burn import build_ass
from videogen.config import DemoConfig, RenderConfig
from videogen.demo.capture import _capture_geometry, _flow_cache_key
from videogen.planner import DemoFlow, DemoStep, Scene, VideoPlan
from videogen.renderer import Renderer
from videogen.voice import SceneAudio


def _renderer(output_scale: float = 1.0, low_res: bool = False) -> Renderer:
    cfg = SimpleNamespace(
        input=SimpleNamespace(logo=None),
        brand=SimpleNamespace(logo=None, watermark=None, watermark_opacity=0.35),
        avatar=SimpleNamespace(enabled=False),
        render=SimpleNamespace(
            width=1920,
            height=1080,
            fps=30,
            output_scale=output_scale,
            low_res_preview=low_res,
            crf=18,
            concurrency=4,
            parallel_scenes=1,
            gl=None,
        ),
        captions=SimpleNamespace(burn_in=True, font_size_px=44),
        music=SimpleNamespace(path=None),
    )
    return Renderer(cfg, remotion_dir=Path("remotion"))  # type: ignore[arg-type]


class TestOutputScaleConfig:
    def test_default_is_1080p(self) -> None:
        assert RenderConfig().output_scale == 1.0
        assert RenderConfig(output_scale=2).output_scale == 2.0

    def test_bounds(self) -> None:
        with pytest.raises(ValidationError):
            RenderConfig(output_scale=0.5)
        with pytest.raises(ValidationError):
            RenderConfig(output_scale=3)

    def test_demo_capture_defaults(self) -> None:
        cfg = DemoConfig()
        assert (cfg.capture_width, cfg.capture_height) == (1920, 1080)
        assert DemoConfig(capture_width=2560, capture_height=1440).capture_width == 2560


class TestScaledRender:
    def test_output_size_uses_scale(self) -> None:
        r = _renderer(output_scale=2.0)
        assert r._output_scale() == 2.0
        assert r._output_size(1920, 1080) == (3840, 2160)
        assert _renderer()._output_size(1920, 1080) == (1920, 1080)
        assert _renderer(output_scale=2.0, low_res=True)._output_scale() == 0.5

    def test_run_remotion_passes_scale(self, tmp_path, monkeypatch) -> None:
        calls: list[list[str]] = []

        class _Done:
            returncode = 0

        def _fake_run(cmd, **kwargs):
            calls.append(cmd)
            return _Done()

        monkeypatch.setattr("videogen.renderer.subprocess.run", _fake_run)
        props = tmp_path / "props.json"
        props.write_text("{}")
        out = tmp_path / "out.mp4"
        _renderer(output_scale=2.0)._run_remotion(props, out, "VideoClean")
        assert "--scale" in calls[0]
        assert calls[0][calls[0].index("--scale") + 1] == "2.0"

        calls.clear()
        _renderer(output_scale=1.0)._run_remotion(props, out, "VideoClean")
        assert "--scale" not in calls[0]

    def test_cache_key_changes_with_scale(self, tmp_path) -> None:
        scene = {"index": 1, "assets": [], "audio_path": ""}
        plan = {"accent_color": "#000000"}
        base = _renderer(output_scale=1.0)._scene_cache_key(
            scene, plan, 1920, 1080, 30, tmp_path, tmp_path, "clean"
        )
        scaled = _renderer(output_scale=2.0)._scene_cache_key(
            scene, plan, 1920, 1080, 30, tmp_path, tmp_path, "clean"
        )
        assert base != scaled


class TestScaledCaptions:
    def test_build_ass_scales_for_4k(self) -> None:
        srt = "1\n00:00:00,000 --> 00:00:02,000\nhello world\n"
        hd = build_ass(srt, font_size_px=44, width=1920, height=1080)
        uhd = build_ass(srt, font_size_px=44, width=3840, height=2160)
        assert "PlayResX: 3840" in uhd and "PlayResY: 2160" in uhd
        assert ",88," in uhd  # 44 * 2
        assert "3,28,0,2,160,160,160,1" in uhd  # outline + margins scaled
        assert "3,14,0,2,80,80,80,1" in hd


class TestCaptureSize:
    def test_capture_geometry_override(self) -> None:
        vp, rec = _capture_geometry(False, 2560, 1440)
        assert vp == {"width": 2560, "height": 1440}
        assert rec == {"width": 2560, "height": 1440}
        assert _capture_geometry(True, 2560, 1440)[0] == {"width": 390, "height": 844}
        assert _capture_geometry(False)[0] == {"width": 1920, "height": 1080}

    def test_cache_key_includes_size(self) -> None:
        flow = DemoFlow(
            name="f",
            description="flow",
            start_url="/",
            estimated_secs=30,
            steps=[DemoStep(action="goto", target="/", narration_cue="open page")],
        )
        a = _flow_cache_key(flow, "http://x", width=1920, height=1080)
        b = _flow_cache_key(flow, "http://x", width=2560, height=1440)
        assert a != b


class TestWordTimingProps:
    def test_word_timings_added_to_scene(self, tmp_path) -> None:
        plan = VideoPlan(
            title="T",
            total_target_secs=20,
            accent_color="#6366f1",
            secondary_color="#818cf8",
            font_heading="Inter",
            font_body="Inter",
            voice_id="Rachel",
            scenes=[
                Scene(index=1, type="title", heading="Hi", narration="hello world"),
            ],
            demo_flows=[],
        )
        timings = [
            {"word": "hello", "start": 0.1, "end": 0.4},
            {"word": "world", "start": 0.5, "end": 0.8},
        ]
        renderer = _renderer()
        audio = [
            SceneAudio(
                scene_index=1,
                audio_path=tmp_path / "voice" / "s1.mp3",
                duration_secs=10.0,
                text="hello world",
            )
        ]
        props = renderer._build_props(
            plan, audio, {}, None, tmp_path, tmp_path, timings
        )
        assert props["scenes"][0]["word_timings"] == [
            ["hello", 0.1, 0.4],
            ["world", 0.5, 0.8],
        ]
