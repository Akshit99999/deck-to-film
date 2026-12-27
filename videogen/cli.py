"""videogen CLI — entry point for all pipeline stages.

Usage:
  videogen build       # full pipeline
  videogen plan        # ingest + story planning only  → build/plan.json
  videogen demo        # demo capture only
  videogen voice       # voice-over generation only
  videogen captions    # caption generation only
  videogen render      # rendering only (needs plan.json)
  videogen preview     # low-res render for quick review
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.panel import Panel

from videogen.config import load_config
from videogen.pipeline import Pipeline

console = Console()

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}


def _banner() -> None:
    console.print(
        Panel.fit(
            "[bold cyan]videogen[/bold cyan] — PPTX + repo → polished explainer video",
            border_style="cyan",
        )
    )


@click.group(context_settings=CONTEXT_SETTINGS)
@click.option(
    "--config",
    "-c",
    "config_path",
    type=click.Path(exists=False, path_type=Path),
    default=Path("videogen.yaml"),
    show_default=True,
    help="Path to YAML config file.",
)
@click.option("--dry-run", is_flag=True, default=False, help="Print cost estimate, do not run.")
@click.pass_context
def app(ctx: click.Context, config_path: Path, dry_run: bool) -> None:
    """Turn a PowerPoint deck + website repo into a narrated explainer video."""
    _banner()
    ctx.ensure_object(dict)
    resolved = config_path if config_path.exists() else None
    if ctx.invoked_subcommand == "doctor":
        # Doctor must still run when the config file is broken.
        try:
            cfg = load_config(resolved)
        except Exception as exc:  # noqa: BLE001 - report any config error
            ctx.obj["config_error"] = str(exc)
            from videogen.config import Settings

            cfg = Settings()
    else:
        cfg = load_config(resolved)
    ctx.obj["cfg"] = cfg
    ctx.obj["dry_run"] = dry_run


@app.command()
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """Check that required tools, API keys, and project assets are ready."""
    from videogen.doctor import run_doctor

    ok = run_doctor(ctx.obj["cfg"], config_error=ctx.obj.get("config_error"))
    if not ok:
        raise SystemExit(1)


@app.command()
@click.option("-p", "--prompt", "prompt", type=str, default=None, help="Custom instructions / directions for what sort of video you want.")
@click.option("--video-type", "video_type", type=str, default=None, help="Video style (e.g. explainer, investor_pitch, hackathon_demo, marketing_trailer).")
@click.pass_context
def build(ctx: click.Context, prompt: str | None, video_type: str | None) -> None:
    """Run the full pipeline end-to-end."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    if prompt and cfg.input:
        cfg.input.prompt = prompt
    if video_type and cfg.input:
        cfg.input.video_type = video_type
    cfg.validate_for_build()
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_all()


@app.command()
@click.option("-p", "--prompt", "prompt", type=str, default=None, help="Custom instructions / directions for what sort of video you want.")
@click.option("--video-type", "video_type", type=str, default=None, help="Video style (e.g. explainer, investor_pitch, hackathon_demo, marketing_trailer).")
@click.pass_context
def plan(ctx: click.Context, prompt: str | None, video_type: str | None) -> None:
    """Ingest PPTX + repo and generate the scene plan (build/plan.json)."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    if prompt and cfg.input:
        cfg.input.prompt = prompt
    if video_type and cfg.input:
        cfg.input.video_type = video_type
    cfg.validate_for_build()
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_plan()


@app.command()
@click.pass_context
def demo(ctx: click.Context) -> None:
    """Capture the live website demo footage."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    cfg.validate_for_build()
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_demo()


@app.command()
@click.pass_context
def voice(ctx: click.Context) -> None:
    """Generate voice-over audio for each scene."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    cfg.validate_for_build()
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_voice()


@app.command()
@click.pass_context
def captions(ctx: click.Context) -> None:
    """Generate and align captions (SRT/VTT)."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    cfg.validate_for_build()
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_captions()


@app.command()
@click.pass_context
def bilingual(ctx: click.Context) -> None:
    """Build translated voice tracks and dubbed videos for voice.languages."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    cfg.validate_for_build()
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_bilingual()


@app.command()
@click.pass_context
def render(ctx: click.Context) -> None:
    """Render the final video from plan.json and all assets."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    cfg.validate_for_build()
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_render()


@app.command()
@click.pass_context
def preview(ctx: click.Context) -> None:
    """Render a low-resolution preview (1280×720) for quick review."""
    cfg = ctx.obj["cfg"]
    dry_run = ctx.obj["dry_run"]
    cfg.validate_for_build()
    # Force low-res for preview
    cfg.render.low_res_preview = True
    cfg.render.width = 1280
    cfg.render.height = 720
    pipeline = Pipeline(cfg, dry_run=dry_run)
    pipeline.run_render()


if __name__ == "__main__":
    app()
