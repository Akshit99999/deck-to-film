"""Story planner — uses an LLM to generate the scene plan and demo script.

Produces build/plan.json, which is the single source of truth for all
downstream stages. The plan can be hand-edited and re-rendered without
re-running this stage (idempotent by hash of inputs).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from rich.console import Console

from videogen.config import Settings
from videogen.llm import LLMClient
from videogen.ingest.pptx_parser import ParsedDeck
from videogen.ingest.repo_analyzer import RepoAnalysis

logger = logging.getLogger(__name__)
console = Console()

# ---------------------------------------------------------------------------
# Plan schema
# ---------------------------------------------------------------------------

SceneType = Literal[
    "title", "bullets", "stat", "slide_showcase", "live_demo",
    "architecture", "outro", "custom"
]

TransitionType = Literal["crossfade", "wipe", "camera_push", "dissolve"]


class DemoStep(BaseModel):
    """A single step in the live demo recording script."""

    action: Literal["goto", "click", "type", "scroll", "hover", "wait", "press", "screenshot"]
    target: str | None = Field(default=None, description="Accessible selector: role/text/label or CSS")
    value: str | None = None
    narration_cue: str = Field(..., description="The narration sentence this step accompanies")
    wait_after_ms: int = 500

    @field_validator("target", mode="before")
    @classmethod
    def coerce_target(cls, v: object) -> str:
        # LLMs (e.g. Gemini) sometimes return null for target; coerce to empty string
        if v is None:
            return ""
        return str(v)

    @model_validator(mode="after")
    def target_required_for_action(self) -> "DemoStep":
        if self.action in {"click", "type", "hover", "press"} and not (self.target or "").strip():
            raise ValueError(f"target is required for action '{self.action}'")
        return self


class DemoFlow(BaseModel):
    """A 30-60s user flow in the live demo."""

    name: str
    description: str
    steps: list[DemoStep]
    estimated_secs: int = Field(ge=20, le=120)
    start_url: str = "/"


class Scene(BaseModel):
    """One scene in the video."""

    index: int
    type: SceneType
    heading: str = Field(..., max_length=60)
    bullets: list[str] = Field(default_factory=list, max_length=4)
    narration: str = Field(..., description="Full narration text for this scene")
    assets: list[str] = Field(default_factory=list, description="Slide PNG paths or other assets")
    motif_3d: str = Field(default="floating_panels", description="Three.js motif identifier")
    accent_color: str = Field(default="#6366f1", description="Hex accent for this scene")
    transition_in: TransitionType = "crossfade"
    demo_flow: str | None = None  # name of DemoFlow to play (live_demo scenes only)
    stat_value: str | None = None  # for stat scenes
    stat_label: str | None = None
    speaker_name: str | None = Field(default=None, description="Optional speaker label for multi-voice scenes")
    voice_id: str | None = Field(default=None, description="Optional voice name; must be an available voice")
    voice_speed: float | None = Field(
        default=None, ge=0.5, le=2.0, description="Optional narration speed multiplier for this scene"
    )
    voice_pause_ms: int = Field(
        default=0, ge=0, le=5000, description="Optional silence after this scene's narration"
    )

    @field_validator("bullets", mode="before")
    @classmethod
    def trim_bullets(cls, v: list[str]) -> list[str]:
        return [b[:80] for b in v[:4]]

    @field_validator("narration")
    @classmethod
    def narration_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("narration must not be empty")
        return v


class VideoPlan(BaseModel):
    """The complete video plan — serialized to build/plan.json."""

    version: str = "1.0"
    title: str
    total_target_secs: int
    accent_color: str
    secondary_color: str
    font_heading: str
    font_body: str
    scenes: list[Scene]
    demo_flows: list[DemoFlow]
    narration_wpm: int = 150
    voice_id: str
    has_responsive_mobile: bool = False

    @field_validator("scenes")
    @classmethod
    def at_least_one_scene(cls, v: list[Scene]) -> list[Scene]:
        if not v:
            raise ValueError("Plan must have at least one scene")
        return v


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_PLAN_PROMPT_VERSION = "3"

_SYSTEM = """You are an expert product video director and scriptwriter.
You receive a parsed PowerPoint deck and a repository analysis.
Your job is to produce a structured JSON scene plan for a product video.

STRICT RULES:
1. Never invent facts not present in the deck or repo. No made-up metrics, customers, features.
2. If a fact is missing (e.g. user count), omit it entirely.
3. Narration is conversational, ~150 words/minute. Write numbers as words when spoken.
4. No technical jargon unless the audience is clearly technical.
5. Demo flows cover only features that EXIST in the repo code.
6. Respond ONLY with a single JSON object matching the VideoPlan schema.
7. Each bullet is ≤9 words. Heading is ≤8 words.
8. Demo coverage is MANDATORY. Treat repository routes and ui_hints as the source of truth for the product tour. Every static user-facing route in the repo must appear in a live demo flow: dashboards, maps, feeds, alerts, analytics, management/admin, scheduling, logistics, settings, login and every other distinct product area. Do not reduce a multi-page application to one or two generic page visits. Group related features into flows and add more live_demo scenes when needed.
9. Every demoed feature must be shown in action and explained with a concrete example. Use the real button, link, field and placeholder labels from ui_hints. Prefer goto, click, type, scroll, hover and press steps that actually exercise the feature (for example: open the alerts page, type a plate number into its real search field, open the matching alert, and dispatch it). Do not use wait-only flows. Every step's narration_cue must name the feature and give one concrete example grounded in the repo or deck. Sample input is allowed only when it clearly reads as an example.
10. Each live_demo scene's narration must explain, in step order, every feature shown in that scene and give a concrete example for each. Match the narration length to its flow. Do not describe features the flow does not show.
11. Dynamic routes (with :param, e.g. /guard-duty/:guardId) must be reached by clicking a real item in a list, never by goto.
12. Every non-demo scene must have a visual job: use supplied deck assets for claims, architecture for systems, and focused editorial cards only for concise comparisons. Avoid repeating the same four bullets over a long narration.
13. Live-demo scenes need a real flow that lasts approximately as long as their narration. Include short holds after each page change so viewers can read the actual interface.
14. Voice casting: use only the voice names given in the configuration. If the user asks for multiple speakers, assign one consistent voice to each speaker. If no multi-voice casting is requested, set voice_id to null for every scene so the default voice is used.
15. Keep all content specific to the supplied deck and repository. Do not use names, roles, or product areas from outside those sources.
16. Keep each scene inside the scene length bounds given in Configuration. Keep the total narration close to the target length. If the target is short, make the demo the largest section and keep non-demo scenes brief instead of dropping features.
17. Set has_responsive_mobile to true only when the repository has responsive CSS (media queries, mobile navigation, or a mobile UI framework).
"""

_USER_TEMPLATE = """
## Deck Content
{deck_text}

## Repository Analysis
{repo_json}

## Configuration
- Target length: {target_secs} seconds ({target_mins:.1f} minutes)
- Scene length bounds: {scene_min}-{scene_max} seconds each (total tolerance ±{total_tolerance}s)
- Demo flows: at most {max_flows} flows, {flow_min}-{flow_max} seconds each
- Voice: {voice_id}
- Brand colors: {brand_colors}
- Brand fonts: {brand_fonts}
- Available demo credentials: {demo_creds}

## Demo requirements (mandatory)
- Cover EVERY static user-facing route in repo.routes with real demo steps. Use ui_hints for the real button, field, link and placeholder labels on each route.
- If features do not fit in the current flows, group related routes into one flow or add another flow and its live_demo scene. Do not drop a feature because the target length is short.
- Explain every feature with an example in its narration_cue and in the live_demo scene narration, e.g. "For example, I search the plate DL-3C-AB-1234 and the matching alert opens."
- Open dynamic routes only by clicking a real list item. Never goto a route that contains :param.

## User Directives & Video Style
- Video Style: {video_type}
- Style Guidance: {style_guidance}
- Narration Tone: {tone}
- Custom User Directives: {custom_prompt}

## Required output format (JSON)
Return a JSON object matching this schema:

{{
  "version": "1.0",
  "title": "string",
  "total_target_secs": {target_secs},
  "accent_color": "#hex",
  "secondary_color": "#hex",
  "font_heading": "string (Google Fonts name)",
  "font_body": "string (Google Fonts name)",
  "narration_wpm": 150,
  "voice_id": "{voice_id}",
  "has_responsive_mobile": true|false,
  "scenes": [
    {{
      "index": 1,
      "type": "title|bullets|stat|slide_showcase|live_demo|architecture|outro",
      "heading": "≤8 words",
      "bullets": ["≤9 words each", "max 4"],
      "narration": "Full spoken text for this scene",
      "assets": ["slide_001.png"],
      "motif_3d": "floating_panels|orbit_sphere|data_flow|device_frame|graph_nodes|counter_ring",
      "accent_color": "#hex",
      "transition_in": "crossfade|wipe|camera_push|dissolve",
      "demo_flow": "flow name or null",
      "stat_value": "42%" or null,
      "stat_label": "Conversion Rate" or null,
      "speaker_name": "string or null",
      "voice_id": "configured voice name or null",
      "voice_speed": "number 0.5-2.0 or null",
      "voice_pause_ms": 0
    }}
  ],
  "demo_flows": [
    {{
      "name": "short-slug",
      "description": "What this flow shows",
      "estimated_secs": 45,
      "start_url": "/",
      "steps": [
        {{
          "action": "goto|click|type|scroll|hover|wait|press",
          "target": "role=button[name='Sign in'] or #element-id",
          "value": "text to type or null",
          "narration_cue": "The sentence being spoken during this step",
          "wait_after_ms": 500
        }}
      ]
    }}
  ]
}}

{scene_mix}

Return ONLY the JSON. No markdown, no explanation.
"""

_CRITIC_SYSTEM = """You are a video script quality reviewer.
You receive a scene plan JSON and the original sources.
Check for:
1. Factual drift — any claim not supported by deck or repo
2. Pacing — any scene outside the given scene length bounds
3. Repetition — same point made in multiple scenes
4. Demo feasibility — steps targeting elements unlikely to exist
5. Total duration vs target (outside the given tolerance)
6. Demo coverage — every static user-facing route in the repository routes must be visited by a demo flow (start_url, goto, or a target that references it). Add steps, flows and live_demo scenes for missing features instead of dropping them.
7. Demo explanation — every demoed feature must be shown in action using real labels from ui_hints and explained with a concrete example in its narration_cue and live_demo scene narration. Replace generic or wait-only steps.
Return the CORRECTED JSON (same schema). Fix issues, don't just flag them.
Return ONLY the corrected JSON.
"""

_COVERAGE_SYSTEM = """You are a product video director fixing demo coverage.
You receive a scene plan, repository routes with UI hints, and the list of features
that no demo flow covers yet.
Update the plan so every missing feature is covered:
- Prefer extending existing demo flows with real steps using labels from ui_hints.
- Add a new flow plus its live_demo scene only when the missing features need it.
- Explain each added feature with one concrete example in its narration_cue and in
the live_demo scene narration. Keep narration length close to the flow length.
- Never goto a dynamic route with :param; click a real item instead.
Keep the existing plan structure, keep scene indexes unique, keep all existing
valid scenes, and return ONLY the corrected plan JSON.
"""

# ---------------------------------------------------------------------------
# Main planner
# ---------------------------------------------------------------------------


class Planner:
    """Generates the video plan using the configured LLM."""

    def __init__(self, cfg: Settings) -> None:
        self.cfg = cfg
        self.llm_client = LLMClient(cfg)

    def cache_key(self, deck: ParsedDeck, analysis: RepoAnalysis) -> str:
        """Cache key for a plan: input text, repo analysis, and user directives."""
        inp = self.cfg.input

        def _str(value: object) -> str:
            return value if isinstance(value, str) else ""

        demo_cfg = getattr(self.cfg, "demo", None)
        user_directives = (
            f"prompt:{_str(getattr(inp, 'prompt', None))}|"
            f"style:{_str(getattr(inp, 'video_type', None))}|"
            f"tone:{_str(getattr(inp, 'tone', None))}|"
            f"demo_max_flows:{getattr(demo_cfg, 'max_flows', 5)}|"
            f"plan_prompt:{_PLAN_PROMPT_VERSION}"
            if inp
            else ""
        )
        return _hash_inputs(deck.full_text, json.dumps(analysis.to_dict()), user_directives)

    def plan(
        self,
        deck: ParsedDeck,
        analysis: RepoAnalysis,
        output_dir: Path,
        dry_run: bool = False,
    ) -> VideoPlan:
        """Generate the scene plan. Caches by input hash.

        Args:
            deck: Parsed PPTX content.
            analysis: Repo analysis.
            output_dir: Where to write plan.json.
            dry_run: If True, show cost estimate but do not call the API.

        Returns:
            VideoPlan instance.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        plan_path = output_dir / "plan.json"

        cache_key = self.cache_key(deck, analysis)
        cache_meta_path = output_dir / "plan_meta.json"

        if plan_path.exists() and cache_meta_path.exists():
            meta = json.loads(cache_meta_path.read_text())
            if meta.get("cache_key") == cache_key:
                logger.info("Plan cache hit — loading %s", plan_path)
                return VideoPlan.model_validate_json(plan_path.read_text())

        target_secs = self.cfg.input.target_length_secs if self.cfg.input else 480
        brand_colors = _brand_colors(self.cfg)
        brand_heading, brand_body = _brand_fonts(self.cfg)
        brand_fonts_label = ", ".join(f for f in (brand_heading, brand_body) if f) or "chosen by planner"
        from videogen.presets import get_preset

        preset = get_preset(self.cfg.input.video_type if self.cfg.input else None)
        demo_creds = (
            list(self.cfg.input.demo_credentials.keys()) if self.cfg.input else []
        )
        prompt_value = self.cfg.input.prompt if self.cfg.input else None
        video_type_value = self.cfg.input.video_type if self.cfg.input else None
        tone_value = self.cfg.input.tone if self.cfg.input else None
        custom_prompt = (
            prompt_value if isinstance(prompt_value, str) and prompt_value else "None specified. Follow default narrative."
        )
        video_type = (
            video_type_value if isinstance(video_type_value, str) and video_type_value else "explainer"
        )
        tone = (
            tone_value if isinstance(tone_value, str) and tone_value else "engaging"
        )

        scene_min, scene_max, total_tolerance = _pacing(self.cfg)
        demo_cfg = getattr(self.cfg, "demo", None)
        max_flows = int(getattr(demo_cfg, "max_flows", 5) or 5)
        flow_min = int(getattr(demo_cfg, "flow_min_secs", 30) or 30)
        flow_max = int(getattr(demo_cfg, "flow_max_secs", 60) or 60)
        user_prompt = _USER_TEMPLATE.format(
            deck_text=deck.full_text[:12000],
            repo_json=json.dumps(analysis.to_dict(), indent=2),
            target_secs=target_secs,
            target_mins=target_secs / 60,
            scene_min=scene_min,
            scene_max=scene_max,
            total_tolerance=total_tolerance,
            max_flows=max_flows,
            flow_min=flow_min,
            flow_max=flow_max,
            voice_id=self.cfg.voice.voice_id,
            brand_colors=", ".join(brand_colors),
            brand_fonts=brand_fonts_label,
            demo_creds=", ".join(demo_creds) if demo_creds else "none provided",
            custom_prompt=custom_prompt,
            video_type=video_type,
            style_guidance=preset.guidance,
            tone=tone,
            scene_mix=preset.scene_mix,
        )

        # Cost estimate
        input_tokens = _estimate_tokens(user_prompt)
        estimated_cost = (
            input_tokens / 1_000_000
        ) * self.llm_client.input_cost_per_million
        console.print(
            f"[cyan]Plan generation estimate:[/cyan] ~{input_tokens:,} tokens, "
            f"~${estimated_cost:.3f} ({self.llm_client.describe()}, two passes)"
        )

        if dry_run:
            console.print("[yellow]--dry-run set, skipping API call[/yellow]")
            return _dummy_plan(target_secs, self.cfg.voice.voice_id)

        # First pass
        console.print("[cyan]Generating scene plan (pass 1/2)...[/cyan]")
        raw_json = self.llm_client.complete(
            system=_SYSTEM,
            user=user_prompt,
            max_tokens=self.llm_client.max_tokens,
        )
        plan = _parse_plan_json(raw_json)
        plan.total_target_secs = target_secs
        _apply_brand_fonts(plan, brand_heading, brand_body)

        # Critic pass
        console.print("[cyan]Running critic pass (pass 2/2)...[/cyan]")
        try:
            critic_prompt = (
                f"PACING: each scene must be {scene_min}-{scene_max} seconds; "
                f"total target is {target_secs} seconds (±{total_tolerance}s).\n"
                f"DEMO LIMITS: at most {max_flows} flows, {flow_min}-{flow_max} seconds each.\n\n"
                f"ORIGINAL SOURCES:\n{deck.full_text[:6000]}\n\n"
                f"REPOSITORY ROUTES:\n{json.dumps(analysis.routes)}\n\n"
                f"UI HINTS BY ROUTE:\n{json.dumps(analysis.ui_hints)}\n\n"
                f"PLAN:\n{json.dumps(plan.model_dump(), indent=2)}"
            )
            raw_json2 = self.llm_client.complete(
                system=_CRITIC_SYSTEM,
                user=critic_prompt,
                max_tokens=self.llm_client.max_tokens,
            )
            plan = _parse_plan_json(raw_json2)
            plan.total_target_secs = target_secs
            _apply_brand_fonts(plan, brand_heading, brand_body)
        except Exception as err:
            logger.warning("Critic pass failed or truncated (%s); keeping initial plan.", err)
            console.print(f"[yellow]Critic pass failed ({err}); proceeding with pass 1 plan.[/yellow]")

        # Coverage repair: add demo steps for any repo route left out.
        missing = uncovered_routes(plan, analysis)
        if missing:
            console.print(
                f"[yellow]Demo coverage missing {len(missing)} route(s); "
                "running coverage repair pass...[/yellow]"
            )
            try:
                repair_prompt = (
                    "ALL REPOSITORY ROUTES:\n"
                    f"{json.dumps(analysis.routes)}\n\n"
                    "UI HINTS BY ROUTE:\n"
                    f"{json.dumps({r: analysis.ui_hints.get(r, []) for r in analysis.routes})}\n\n"
                    "MISSING FEATURES (not covered by any demo flow):\n"
                    f"{json.dumps(missing)}\n\n"
                    "DEMO LIMITS: at most "
                    f"{max_flows} flows, {flow_min}-{flow_max} seconds each.\n\n"
                    f"CURRENT PLAN:\n{json.dumps(plan.model_dump())}"
                )
                raw_json3 = self.llm_client.complete(
                    system=_COVERAGE_SYSTEM,
                    user=repair_prompt,
                    max_tokens=self.llm_client.max_tokens,
                )
                repaired = _parse_plan_json(raw_json3)
                repaired.total_target_secs = target_secs
                _apply_brand_fonts(repaired, brand_heading, brand_body)
                if not validate_plan(repaired):
                    plan = repaired
                else:
                    logger.warning("Coverage repair produced an invalid plan; keeping previous plan.")
            except Exception as err:
                logger.warning("Coverage repair pass failed (%s); keeping previous plan.", err)
                console.print(f"[yellow]Coverage repair failed ({err}); keeping previous plan.[/yellow]")
            missing = uncovered_routes(plan, analysis)
        for route in missing:
            msg = f"Demo coverage: route '{route}' is not covered by any demo flow"
            logger.warning(msg)
            console.print(f"[yellow]• {msg}[/yellow]")

        # Validate references before saving
        issues = validate_plan(plan)
        for issue in issues:
            logger.warning("Plan check: %s", issue)

        # Write plan
        plan_path.write_text(plan.model_dump_json(indent=2))
        cache_meta_path.write_text(json.dumps({"cache_key": cache_key}))
        logger.info("Plan written to %s (%d scenes)", plan_path, len(plan.scenes))
        return plan


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_plan_json(raw: str) -> VideoPlan:
    """Extract and parse JSON from LLM response."""
    # Strip markdown code fences if present
    clean = re.sub(r"```(?:json)?\n?([\s\S]*?)\n?```", r"\1", raw).strip()
    if not clean.startswith("{"):
        # Find first { ... }
        m = re.search(r"\{[\s\S]+\}", clean)
        if not m:
            raise ValueError(f"No JSON found in LLM response: {clean[:200]}")
        clean = m.group(0)
    data: dict[str, Any] = json.loads(clean)
    return VideoPlan.model_validate(data)


def _hash_inputs(*parts: str) -> str:
    combined = "\n".join(parts)
    return hashlib.sha256(combined.encode()).hexdigest()[:16]


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 chars per token."""
    return len(text) // 4


def _brand_colors(cfg: Settings) -> list[str]:
    brand = getattr(cfg, "brand", None)
    colors = getattr(brand, "colors", None)
    if isinstance(colors, list) and colors:
        return [str(c) for c in colors]
    inp = getattr(cfg, "input", None)
    input_colors = getattr(inp, "brand_colors", None) if inp else None
    if isinstance(input_colors, list) and input_colors:
        return [str(c) for c in input_colors]
    return ["#6366f1"]


def _brand_fonts(cfg: Settings) -> tuple[str | None, str | None]:
    brand = getattr(cfg, "brand", None)
    heading = getattr(brand, "font_heading", None)
    body = getattr(brand, "font_body", None)
    return (
        heading if isinstance(heading, str) and heading else None,
        body if isinstance(body, str) and body else None,
    )


def _apply_brand_fonts(plan: VideoPlan, heading: str | None, body: str | None) -> None:
    if heading:
        plan.font_heading = heading
    if body:
        plan.font_body = body


def _pacing(cfg: Settings) -> tuple[int, int, int]:
    """Return (scene_min_secs, scene_max_secs, total_tolerance_secs)."""
    pacing = getattr(cfg, "pacing", None)
    values = []
    for field, default in (
        ("scene_min_secs", 8),
        ("scene_max_secs", 45),
        ("total_tolerance_secs", 30),
    ):
        value = getattr(pacing, field, None)
        values.append(int(value) if isinstance(value, int) else default)
    return values[0], values[1], values[2]


def uncovered_routes(plan: VideoPlan, analysis: RepoAnalysis) -> list[str]:
    """Return static repo routes that no demo flow visits."""
    routes = [r for r in (analysis.routes or []) if ":" not in r]
    if not routes:
        return []
    targets: set[str] = set()
    blobs: list[str] = []
    for flow in plan.demo_flows:
        targets.add(_norm_path(flow.start_url or "/"))
        for step in flow.steps:
            value = step.target or ""
            if step.action == "goto":
                targets.add(_norm_path(value))
            blobs.append(f"{value} {step.value or ''}")
    missing: list[str] = []
    for route in routes:
        norm = _norm_path(route)
        if norm in targets:
            continue
        if any(norm in blob for blob in blobs if norm != "/"):
            continue
        missing.append(route)
    return missing


def _norm_path(value: str) -> str:
    path = (value or "/").strip().split("?", 1)[0].split("#", 1)[0]
    if not path.startswith("/"):
        path = "/" + path
    if len(path) > 1:
        path = path.rstrip("/")
    return path


def validate_plan(plan: VideoPlan) -> list[str]:
    """Check cross-references that the schema alone cannot catch.

    Returns a list of readable problems. An empty list means the plan is sound.
    """
    issues: list[str] = []
    seen_indices: set[int] = set()
    flow_names = {flow.name for flow in plan.demo_flows}

    for scene in plan.scenes:
        if scene.index in seen_indices:
            issues.append(f"Scene index {scene.index} is duplicated")
        seen_indices.add(scene.index)
        if not scene.heading.strip():
            issues.append(f"Scene {scene.index} has an empty heading")
        if scene.type == "live_demo":
            if not scene.demo_flow:
                issues.append(f"Scene {scene.index} is a live_demo scene but has no demo_flow")
            elif scene.demo_flow not in flow_names:
                issues.append(
                    f"Scene {scene.index} uses demo_flow '{scene.demo_flow}' "
                    "which is not in demo_flows"
                )
        if scene.type == "stat" and not (scene.stat_value or "").strip():
            issues.append(f"Scene {scene.index} is a stat scene but has no stat_value")
    return issues


def _dummy_plan(target_secs: int, voice_id: str) -> VideoPlan:
    """Return a minimal stub plan for --dry-run."""
    return VideoPlan(
        title="DRY RUN PLAN",
        total_target_secs=target_secs,
        accent_color="#6366f1",
        secondary_color="#818cf8",
        font_heading="Inter",
        font_body="Inter",
        voice_id=voice_id,
        scenes=[
            Scene(
                index=1,
                type="title",
                heading="DRY RUN — no API call",
                narration="This is a dry run. No API call was made.",
                motif_3d="floating_panels",
                accent_color="#6366f1",
                transition_in="crossfade",
            )
        ],
        demo_flows=[],
    )
