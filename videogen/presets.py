"""Video type presets.

Each preset gives sensible defaults for length, tone, pacing, caption size,
and planner guidance. Values set explicitly in the config file still win.
"""

from __future__ import annotations

from dataclasses import dataclass

from videogen.config import Settings


@dataclass(frozen=True)
class VideoPreset:
    video_type: str
    target_length_secs: int
    tone: str
    scene_min_secs: int
    scene_max_secs: int
    caption_font_size_px: int
    guidance: str
    scene_mix: str


_DEFAULT_MIX = (
    "Narrative structure (in order):\n"
    "1. Title scene (~15s)\n"
    "2. Hook / Problem (~30s)\n"
    "3. Solution intro + a live product overview (~60s)\n"
    "4. Key features - 2-3 visual scenes (~120s total)\n"
    "5. LIVE DEMO scene(s) — cover each main product surface, ~120-180s total\n"
    "6. How it works — architecture overview, visual only, no code (~45s)\n"
    "7. Impact / traction (only if evidence in deck, else skip)\n"
    "8. Roadmap (only if in deck)\n"
    "9. Call to action / Outro (~20s)"
)

PRESETS: dict[str, VideoPreset] = {
    "explainer": VideoPreset(
        video_type="explainer",
        target_length_secs=480,
        tone="engaging",
        scene_min_secs=8,
        scene_max_secs=45,
        caption_font_size_px=44,
        guidance="Clear product explainer: what it is, who it helps, and how it works.",
        scene_mix=_DEFAULT_MIX,
    ),
    "investor_pitch": VideoPreset(
        video_type="investor_pitch",
        target_length_secs=150,
        tone="authoritative",
        scene_min_secs=6,
        scene_max_secs=35,
        caption_font_size_px=46,
        guidance="Concise pitch: market problem, wedge, product proof, traction, and the ask.",
        scene_mix=(
            "Narrative structure (in order):\n"
            "1. Title (~8s)\n"
            "2. Problem and market (~25s)\n"
            "3. Product and live demo (~50s)\n"
            "4. Traction or key metrics (only if in deck)\n"
            "5. Go-to-market / roadmap (only if in deck)\n"
            "6. Ask / Outro (~15s)"
        ),
    ),
    "hackathon_demo": VideoPreset(
        video_type="hackathon_demo",
        target_length_secs=180,
        tone="exciting",
        scene_min_secs=6,
        scene_max_secs=40,
        caption_font_size_px=44,
        guidance="Fast hackathon demo: problem, working product demo, stack, and impact.",
        scene_mix=(
            "Narrative structure (in order):\n"
            "1. Title (~8s)\n"
            "2. Problem and why it matters (~20s)\n"
            "3. Live demo of the working product — the largest section (~90s)\n"
            "4. Tech stack / architecture (~25s)\n"
            "5. Impact and next steps / Outro (~20s)"
        ),
    ),
    "marketing_trailer": VideoPreset(
        video_type="marketing_trailer",
        target_length_secs=60,
        tone="cinematic",
        scene_min_secs=4,
        scene_max_secs=20,
        caption_font_size_px=52,
        guidance="Short cinematic trailer: hook, one or two key benefits, strong call to action.",
        scene_mix=(
            "Narrative structure (in order):\n"
            "1. Title hook (~6s)\n"
            "2. Problem punch (~8s)\n"
            "3. Key benefit montage (1-2 scenes)\n"
            "4. Call to action / Outro (~8s)"
        ),
    ),
    "technical_walkthrough": VideoPreset(
        video_type="technical_walkthrough",
        target_length_secs=360,
        tone="professional",
        scene_min_secs=10,
        scene_max_secs=50,
        caption_font_size_px=44,
        guidance="Technical walkthrough for engineers: architecture, data flow, and product demo.",
        scene_mix=(
            "Narrative structure (in order):\n"
            "1. Title (~10s)\n"
            "2. Problem and system goals (~30s)\n"
            "3. Architecture overview (~60s)\n"
            "4. Live demo of key product surfaces (~150s)\n"
            "5. Key technical decisions (~60s)\n"
            "6. Impact / Outro (~20s)"
        ),
    ),
}


def get_preset(video_type: str | None) -> VideoPreset:
    """Return the preset for a video type; unknown types use 'explainer'."""
    key = (video_type or "explainer").strip().lower()
    return PRESETS.get(key, PRESETS["explainer"])


def apply_preset(cfg: Settings) -> VideoPreset:
    """Apply preset defaults where the config still has the model default."""
    preset = get_preset(cfg.input.video_type if cfg.input else None)

    if cfg.input is not None:
        if cfg.input.target_length_secs == 480:
            cfg.input.target_length_secs = preset.target_length_secs
        if cfg.input.tone == "engaging":
            cfg.input.tone = preset.tone

    if cfg.pacing.scene_min_secs == 8:
        cfg.pacing.scene_min_secs = preset.scene_min_secs
    if cfg.pacing.scene_max_secs == 45:
        cfg.pacing.scene_max_secs = preset.scene_max_secs

    if cfg.captions.font_size_px == 44:
        cfg.captions.font_size_px = preset.caption_font_size_px

    return preset
