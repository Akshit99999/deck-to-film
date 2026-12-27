"""Tests for demo target checks, voice sync, QA demo checks, and audio envelope."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from videogen.demo.capture import _candidate_targets
from videogen.demo.sync import (
    action_steps,
    match_cue_time,
    retime_needed,
    retime_segments,
    scene_word_timings,
    target_times,
)
from videogen.planner import DemoFlow, DemoStep, Scene, VideoPlan
from videogen.qa import (
    QAResult,
    _check_demo_cursor,
    _check_demo_pages,
    _check_demo_steps,
)
from videogen.voice import audio_envelope


def _plan() -> VideoPlan:
    return VideoPlan(
        title="T",
        total_target_secs=20,
        accent_color="#6366f1",
        secondary_color="#818cf8",
        font_heading="Inter",
        font_body="Inter",
        voice_id="Rachel",
        scenes=[
            Scene(
                index=1,
                type="live_demo",
                heading="Demo",
                narration="First we open the dashboard. Then we check alerts and export the report.",
                demo_flow="tour",
            )
        ],
        demo_flows=[
            DemoFlow(
                name="tour",
                description="Tour",
                estimated_secs=20,
                steps=[
                    DemoStep(action="goto", target="/dashboard", narration_cue="open the dashboard"),
                    DemoStep(action="click", target="role=button[name='Alerts']", narration_cue="check alerts"),
                    DemoStep(action="click", target="role=button[name='Export']", narration_cue="export the report"),
                ],
            )
        ],
    )


def _timings(text: str) -> list[dict]:
    return [
        {"word": word, "start": i * 0.4, "end": i * 0.4 + 0.3}
        for i, word in enumerate(text.split())
    ]


class TestSync:
    def test_scene_word_timings_resets_clock_per_scene(self):
        plan = _plan()
        timings = _timings("First we open the dashboard. Then we check alerts and export the report.")
        words = scene_word_timings(plan, {1: 8.0}, timings)
        assert words[1][0][0] == "First"
        assert words[1][0][1] == pytest.approx(0.0)
        assert words[1][1][1] == pytest.approx(0.4)

    def test_match_cue_finds_spoken_time(self):
        plan = _plan()
        timings = _timings("First we open the dashboard. Then we check alerts and export the report.")
        words = scene_word_timings(plan, {1: 8.0}, timings)[1]
        assert match_cue_time("check alerts", words) == pytest.approx(2.8)
        assert match_cue_time("completely unrelated words here", words) is None

    def test_target_times_follow_match_and_stay_in_order(self):
        plan = _plan()
        timings = _timings("First we open the dashboard. Then we check alerts and export the report.")
        words = scene_word_timings(plan, {1: 8.0}, timings)[1]
        targets = target_times(plan.demo_flows[0], words, 8.0)
        assert len(targets) == 3
        assert targets == sorted(targets)
        assert targets[1] == pytest.approx(2.8)
        assert targets[-1] < 8.0

    def test_target_times_fallback_when_cues_do_not_match(self):
        plan = _plan()
        flow = DemoFlow(
            name="x",
            description="x",
            estimated_secs=20,
            steps=[
                DemoStep(action="click", target="#a", narration_cue="zzz qqq"),
                DemoStep(action="click", target="#b", narration_cue="xxx yyy"),
            ],
        )
        targets = target_times(flow, [], 6.0)
        assert len(targets) == 2
        assert targets == sorted(targets)
        assert all(0 < t < 6.0 for t in targets)

    def test_action_steps_skip_wait(self):
        steps = [
            DemoStep(action="wait", target="", value="500", narration_cue="pause"),
            DemoStep(action="click", target="#a", narration_cue="click"),
            DemoStep(action="screenshot", target="", narration_cue="shot"),
        ]
        assert [s.action for s in action_steps(type("F", (), {"steps": steps})())] == ["click"]

    def test_retime_segments_cover_whole_clip(self):
        segments = retime_segments([0.5, 2.0, 3.0], [1.0, 3.0, 5.0], 4.0, 6.0)
        assert len(segments) == 4
        assert segments[0][0] == 0.0
        assert segments[-1][1] == 4.0
        assert sum(seg[2] for seg in segments) == pytest.approx(6.0)

    def test_retime_needed_only_on_big_moves(self):
        assert not retime_needed([1.0, 2.0], [1.05, 2.05])
        assert retime_needed([1.0, 2.0], [2.0, 4.0])


class TestTargetFallbacks:
    def test_role_target_gets_text_and_label_fallbacks(self):
        candidates = _candidate_targets("role=button[name='Export CSV']")
        assert candidates[0] == "role=button[name='Export CSV']"
        assert "text=Export CSV" in candidates
        assert "label=Export CSV" in candidates

    def test_css_target_has_no_extra_fallbacks(self):
        assert _candidate_targets("#submit") == ["#submit"]

    def test_empty_target_is_empty_list(self):
        assert _candidate_targets("") == []


class TestDemoQA:
    def _write_sidecar(self, demo_dir: Path, name: str, data: dict) -> Path:
        path = demo_dir / f"{name}_abc123.json"
        path.write_text(json.dumps(data))
        return path

    def test_demo_steps_missing_flow_step_fails(self, tmp_path):
        self._write_sidecar(
            tmp_path,
            "tour",
            {
                "viewport": {"width": 1920, "height": 1080},
                "actions": [
                    {"timestamp_ms": 0, "action": "goto", "cursor_x": 10, "cursor_y": 10},
                ],
            },
        )
        ok, detail = _check_demo_steps(_plan(), tmp_path)
        assert not ok
        assert "1 of 3" in detail

    def test_demo_steps_all_recorded_passes(self, tmp_path):
        actions = [
            {"timestamp_ms": 0, "action": "goto", "cursor_x": 10, "cursor_y": 10,
             "x": 0, "y": 0, "width": 0, "height": 0, "page_text_chars": 100},
            {"timestamp_ms": 1000, "action": "click", "cursor_x": 900, "cursor_y": 500,
             "x": 800, "y": 450, "width": 200, "height": 100, "page_text_chars": 80},
            {"timestamp_ms": 2000, "action": "click", "cursor_x": 1000, "cursor_y": 600,
             "x": 900, "y": 550, "width": 200, "height": 100, "page_text_chars": 90},
        ]
        self._write_sidecar(
            tmp_path,
            "tour",
            {"viewport": {"width": 1920, "height": 1080}, "actions": actions},
        )
        ok, _ = _check_demo_steps(_plan(), tmp_path)
        assert ok
        assert _check_demo_cursor(tmp_path)[0]
        assert _check_demo_pages(tmp_path)[0]

    def test_demo_cursor_off_frame_fails(self, tmp_path):
        self._write_sidecar(
            tmp_path,
            "tour",
            {
                "viewport": {"width": 1920, "height": 1080},
                "actions": [
                    {"timestamp_ms": 0, "action": "click", "cursor_x": 2500, "cursor_y": 10},
                ],
            },
        )
        ok, detail = _check_demo_cursor(tmp_path)
        assert not ok
        assert "cursor off frame" in detail

    def test_demo_empty_page_fails(self, tmp_path):
        self._write_sidecar(
            tmp_path,
            "tour",
            {
                "viewport": {"width": 1920, "height": 1080},
                "actions": [
                    {"timestamp_ms": 0, "action": "goto", "cursor_x": 10, "cursor_y": 10,
                     "page_text_chars": 3},
                ],
            },
        )
        ok, detail = _check_demo_pages(tmp_path)
        assert not ok
        assert "empty page" in detail

    def test_report_written(self, tmp_path):
        report = tmp_path / "qa_report.txt"
        QAResult(passed=False, checks=[("A", True, "ok"), ("B", False, "bad")]).write_report(report)
        text = report.read_text()
        assert "Result: FAIL" in text
        assert "[PASS] A: ok" in text
        assert "[FAIL] B: bad" in text


class TestAudioEnvelope:
    def test_envelope_has_one_value_per_frame(self, tmp_path):
        if not shutil.which("ffmpeg"):
            pytest.skip("ffmpeg not available")
        audio = tmp_path / "a.mp3"
        result = subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:a", "libmp3lame", str(audio),
            ],
            capture_output=True,
        )
        if result.returncode != 0:
            pytest.skip("ffmpeg not available")
        env = audio_envelope(audio, fps=30)
        assert 55 <= len(env) <= 65
        assert max(env) == pytest.approx(1.0)
        assert min(env) > 0.5  # sine wave is steady loudness

    def test_missing_ffmpeg_returns_empty_list(self, tmp_path, monkeypatch):
        def _raise(*args, **kwargs):
            raise FileNotFoundError("ffmpeg")

        monkeypatch.setattr(subprocess, "run", _raise)
        assert audio_envelope(tmp_path / "missing.mp3", fps=30) == []
