"""Unit tests for the animated AI presenter config and renderer props."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from videogen.config import AvatarConfig
from videogen.planner import Scene, VideoPlan
from videogen.renderer import Renderer


class TestAvatarConfig:
    def test_defaults(self) -> None:
        cfg = AvatarConfig()
        assert cfg.enabled is False
        assert cfg.style == "presenter"
        assert cfg.position == "bottom-right"
        assert cfg.name == "AI Presenter"
        assert cfg.show_in_demo is True
        assert cfg.size == 230

    def test_blank_name_falls_back(self) -> None:
        assert AvatarConfig(name="   ").name == "AI Presenter"

    def test_bad_style_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AvatarConfig(style="photo")  # type: ignore[arg-type]

    def test_bad_position_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AvatarConfig(position="center")  # type: ignore[arg-type]

    def test_size_bounds(self) -> None:
        with pytest.raises(ValidationError):
            AvatarConfig(size=50)
        with pytest.raises(ValidationError):
            AvatarConfig(size=999)


class TestAvatarProps:
    def _renderer(self, avatar: AvatarConfig) -> Renderer:
        cfg = SimpleNamespace(
            input=SimpleNamespace(logo=None),
            brand=SimpleNamespace(logo=None, watermark=None, watermark_opacity=0.35),
            avatar=avatar,
            render=SimpleNamespace(
                width=1920,
                height=1080,
                fps=30,
                low_res_preview=False,
                crf=18,
            ),
            captions=SimpleNamespace(burn_in=True, font_size_px=44),
            music=SimpleNamespace(path=None),
        )
        return Renderer(cfg, remotion_dir=Path("remotion"))  # type: ignore[arg-type]

    def test_avatar_block_in_props(self, tmp_path: Path) -> None:
        plan = VideoPlan(
            title="Test",
            total_target_secs=60,
            accent_color="#6366f1",
            secondary_color="#818cf8",
            font_heading="Inter",
            font_body="Inter",
            voice_id="Rachel",
            scenes=[
                Scene(index=1, type="title", heading="Hi", narration="Welcome."),
            ],
            demo_flows=[],
        )
        avatar = AvatarConfig(enabled=True, style="bot", position="bottom-left", name="Ada", size=200)
        renderer = self._renderer(avatar)
        props = renderer._build_props(plan, [], {}, None, tmp_path)
        assert props["plan"]["avatar"] == {
            "enabled": True,
            "style": "bot",
            "position": "bottom-left",
            "name": "Ada",
            "show_in_demo": True,
            "size": 200,
        }

    def test_avatar_disabled_by_default(self, tmp_path: Path) -> None:
        plan = VideoPlan(
            title="Test",
            total_target_secs=60,
            accent_color="#6366f1",
            secondary_color="#818cf8",
            font_heading="Inter",
            font_body="Inter",
            voice_id="Rachel",
            scenes=[
                Scene(index=1, type="title", heading="Hi", narration="Welcome."),
            ],
            demo_flows=[],
        )
        renderer = self._renderer(AvatarConfig())
        props = renderer._build_props(plan, [], {}, None, tmp_path)
        assert props["plan"]["avatar"]["enabled"] is False
