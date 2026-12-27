"""Unit tests for P4: demo capture timing, metadata, and cursor sidecar."""

from __future__ import annotations

import json
from pathlib import Path

from videogen.demo.capture import (
    ActionEvent,
    FlowCapture,
    _capture_geometry,
    _flow_cache_key,
    step_hold_secs,
)
from videogen.planner import DemoFlow, DemoStep


def _step(action: str = "click", cue: str = "Open the dashboard", wait_ms: int = 500) -> DemoStep:
    target = "role=button[name='Open']" if action in {"click", "hover", "type"} else ""
    return DemoStep(
        action=action,  # type: ignore[arg-type]
        target=target,
        narration_cue=cue,
        wait_after_ms=wait_ms,
    )


class TestStepHold:
    def test_hold_follows_narration_cue_length(self) -> None:
        # 7 words * 0.38 = 2.66s, longer than the 0.5s wait
        hold = step_hold_secs(_step(cue="This sentence explains what happens next here"))
        assert 2.6 <= hold <= 2.7

    def test_click_has_minimum_dwell(self) -> None:
        hold = step_hold_secs(_step(cue="Go", wait_ms=0))
        assert hold == 1.1

    def test_goto_has_shorter_minimum(self) -> None:
        hold = step_hold_secs(_step("goto", cue="", wait_ms=0))
        assert hold == 0.9

    def test_wait_step_has_no_minimum(self) -> None:
        hold = step_hold_secs(_step("wait", cue="", wait_ms=200))
        assert hold == 0.2

    def test_hold_is_capped(self) -> None:
        hold = step_hold_secs(_step(cue=" ".join(["word"] * 100)))
        assert hold == 9.0


class TestCaptureMetadata:
    def test_geometry(self) -> None:
        desktop_vp, desktop_rec = _capture_geometry(False)
        mobile_vp, mobile_rec = _capture_geometry(True)
        assert desktop_vp == {"width": 1920, "height": 1080}
        assert desktop_rec == {"width": 1920, "height": 1080}
        assert mobile_vp == {"width": 390, "height": 844}
        assert mobile_rec == {"width": 780, "height": 1688}

    def test_sidecar_has_viewport_and_cursor(self, tmp_path: Path) -> None:
        capture = FlowCapture(
            flow_name="main",
            video_path=tmp_path / "main.webm",
            viewport_width=1920,
            viewport_height=1080,
            record_width=1920,
            record_height=1080,
            mobile=False,
            actions=[
                ActionEvent(
                    timestamp_ms=1200,
                    action="click",
                    x=100,
                    y=200,
                    width=300,
                    height=60,
                    narration_cue="Open the dashboard",
                    cursor_x=250,
                    cursor_y=230,
                )
            ],
        )
        capture.write_sidecar()
        data = json.loads((tmp_path / "main.json").read_text())
        assert data["viewport"] == {"width": 1920, "height": 1080}
        assert data["record_size"] == {"width": 1920, "height": 1080}
        assert data["mobile"] is False
        assert data["actions"][0]["cursor_x"] == 250
        assert data["actions"][0]["cursor_y"] == 230

    def test_flow_cache_key_changes_with_mode(self) -> None:
        flow = DemoFlow(
            name="main",
            description="Main flow",
            estimated_secs=20,
            steps=[_step()],
        )
        desktop = _flow_cache_key(flow, "http://localhost:3000")
        mobile = _flow_cache_key(flow, "http://localhost:3000", mobile=True)
        assert desktop != mobile
        assert desktop == _flow_cache_key(flow, "http://localhost:3000")
