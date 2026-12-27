"""Pipeline orchestrator — runs all stages in order, caches each one.

Stages:
  1. Ingest (PPTX parse + repo clone/analyze)
  2. Plan (LLM → scene plan + demo script)
  3. Demo capture (Playwright)
  4. Voice-over generation
  5. Caption generation
  6. Render (Remotion)
  7. QA
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from rich.console import Console

from videogen.bilingual import (
    apply_translations,
    assemble_dub_audio,
    bilingual_output_paths,
    dub_video,
    embed_srt_language,
    load_or_translate_narration,
    voice_for_language,
    voice_languages,
)
from videogen.captions import CaptionGenerator
from videogen.config import Settings
from videogen.demo.capture import DemoCapture
from videogen.demo.runner import run_site
from videogen.ingest.pptx_parser import ParsedDeck, parse_pptx, render_slides_to_png
from videogen.ingest.repo_analyzer import RepoAnalysis, analyze_repo, clone_repo
from videogen.planner import Planner, VideoPlan, validate_plan
from videogen.qa import run_qa
from videogen.renderer import Renderer
from videogen.voice import SceneAudio, VoiceGenerator

logger = logging.getLogger(__name__)
console = Console()


class Pipeline:
    """Runs the full videogen pipeline."""

    def __init__(self, cfg: Settings, dry_run: bool = False) -> None:
        self.cfg = cfg
        self.dry_run = dry_run

        # Resolve directories
        assert cfg.input is not None, "Input config required"
        self.build_dir = cfg.render.build_dir
        self.output_dir = cfg.render.output_dir
        self.remotion_dir = Path(__file__).parent.parent / "remotion"

        # Apply video-type preset defaults (length, tone, pacing, caption size)
        from videogen.presets import apply_preset

        apply_preset(cfg)

        # Setup logging
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
            datefmt="%H:%M:%S",
        )

    # ------------------------------------------------------------------
    # Stage runners
    # ------------------------------------------------------------------

    def run_all(self) -> None:
        """Run all stages end-to-end."""
        deck, analysis = self._stage_ingest()
        plan = self._stage_plan(deck, analysis)
        demo_videos = self._stage_demo(plan, analysis)
        scene_audios = self._stage_voice(plan)
        srt_paths = self._stage_captions(plan, scene_audios)
        srt_en = srt_paths.get("en")
        video_path = self._stage_render(plan, scene_audios, demo_videos, srt_en)
        self._stage_bilingual(plan, scene_audios)
        self._stage_qa(video_path, plan, srt_en, scene_audios)

        console.print(f"\n[bold green]✓ Done! Output files in {self.output_dir}/[/bold green]")
        self._print_summary(video_path)

    def run_plan(self) -> VideoPlan:
        deck, analysis = self._stage_ingest()
        return self._stage_plan(deck, analysis)

    def run_demo(self) -> dict[str, Path]:
        # Demo capture is commonly rerun after hand-editing build/plan.json.
        # Replanning here would discard those edits and unnecessarily require an
        # LLM/API key, even though the existing plan already defines the flows.
        deck, analysis = self._stage_ingest()
        plan = self._load_plan() if (self.build_dir / "plan.json").exists() else self._stage_plan(deck, analysis)
        return self._stage_demo(plan, analysis)

    def run_voice(self) -> list[SceneAudio]:
        plan = self._load_plan()
        return self._stage_voice(plan)

    def run_captions(self) -> dict[str, Path]:
        plan = self._load_plan()
        scene_audios = self._stage_voice(plan)
        return self._stage_captions(plan, scene_audios)

    def run_render(self) -> Path:
        plan = self._load_plan()
        # Reuse existing voice and captions when they are present and current.
        scene_audios = self._load_cached_voice(plan)
        if scene_audios is None:
            scene_audios = self._stage_voice(plan)
        demo_videos = self._load_demo_videos(plan)
        srt_paths = self._load_cached_captions(plan, scene_audios)
        if srt_paths is None:
            srt_paths = self._stage_captions(plan, scene_audios)
        srt_en = srt_paths.get("en")
        video_path = self._stage_render(plan, scene_audios, demo_videos, srt_en)
        self._stage_bilingual(plan, scene_audios)
        return video_path

    def run_bilingual(self) -> dict[str, Path]:
        """Build the translated voice track and dubbed videos from an existing render."""
        plan = self._load_plan()
        scene_audios = self._load_cached_voice(plan)
        if scene_audios is None:
            scene_audios = self._stage_voice(plan)
        return self._stage_bilingual(plan, scene_audios)

    # ------------------------------------------------------------------
    # Individual stages
    # ------------------------------------------------------------------

    def _stage_ingest(self) -> tuple[ParsedDeck, RepoAnalysis]:
        console.rule("[bold]Stage 1: Ingest[/bold]")
        cfg = self.cfg.input
        assert cfg is not None

        # Parse PPTX
        deck = parse_pptx(cfg.pptx)

        # Render slide PNGs
        slides_dir = self.build_dir / "slides"
        render_slides_to_png(deck, slides_dir)

        # Clone + analyze repo
        repo_path = clone_repo(cfg.repo, self.build_dir / "repo")
        analysis = analyze_repo(repo_path, cfg.repo)

        # Write analysis for debugging
        analysis_path = self.build_dir / "repo_analysis.json"
        self.build_dir.mkdir(parents=True, exist_ok=True)
        analysis_path.write_text(json.dumps(analysis.to_dict(), indent=2))
        logger.info("Repo analysis written to %s", analysis_path)

        return deck, analysis

    def _stage_plan(self, deck: ParsedDeck, analysis: RepoAnalysis) -> VideoPlan:
        console.rule("[bold]Stage 2: Plan[/bold]")
        planner = Planner(self.cfg)
        return planner.plan(deck, analysis, self.build_dir, dry_run=self.dry_run)

    def _stage_demo(self, plan: VideoPlan, analysis: RepoAnalysis) -> dict[str, Path]:
        console.rule("[bold]Stage 3: Demo Capture[/bold]")
        if not plan.demo_flows:
            console.print("[yellow]No demo flows in plan — skipping demo capture.[/yellow]")
            return {}

        cfg_input = self.cfg.input
        assert cfg_input is not None
        demo_dir = self.build_dir / "demo"
        demo_dir.mkdir(parents=True, exist_ok=True)

        capture = DemoCapture(
            output_dir=demo_dir,
            mask_sensitive=self.cfg.demo.mask_sensitive,
            width=self.cfg.demo.capture_width,
            height=self.cfg.demo.capture_height,
        )
        mobile_capture = (
            DemoCapture(
                output_dir=demo_dir,
                mask_sensitive=self.cfg.demo.mask_sensitive,
                mobile=True,
            )
            if plan.has_responsive_mobile
            else None
        )
        demo_videos: dict[str, Path] = {}

        live_url = cfg_input.live_url
        demo_creds = dict(cfg_input.demo_credentials) if cfg_input.demo_credentials else {}

        with run_site(analysis, env_overrides=demo_creds, live_url=live_url) as base_url:
            for flow in plan.demo_flows:
                console.print(f"[cyan]Capturing flow: {flow.name}[/cyan]")
                result = capture.capture_flow_sync(flow, base_url)
                if result.video_path.exists():
                    demo_videos[flow.name] = result.video_path
                    console.print(
                        f"[green]✓ {flow.name}: {result.duration_ms/1000:.1f}s[/green]"
                    )
                else:
                    console.print(f"[red]✗ {flow.name}: capture failed[/red]")
                for warning in result.warnings:
                    console.print(f"  [yellow]warning: {warning}[/yellow]")

                if mobile_capture is not None:
                    console.print(f"[cyan]Capturing mobile flow: {flow.name}[/cyan]")
                    mobile = mobile_capture.capture_flow_sync(flow, base_url)
                    if mobile.video_path.exists():
                        demo_videos[f"{flow.name}_mobile"] = mobile.video_path
                        console.print(
                            f"[green]✓ {flow.name} (mobile): "
                            f"{mobile.duration_ms/1000:.1f}s[/green]"
                        )

        # Write demo script JSON
        demo_script_path = demo_dir / "demo_script.json"
        demo_script_path.write_text(
            json.dumps([f.model_dump() for f in plan.demo_flows], indent=2)
        )
        return demo_videos

    def _stage_voice(self, plan: VideoPlan) -> list[SceneAudio]:
        console.rule("[bold]Stage 4: Voice-Over[/bold]")
        gen = VoiceGenerator(self.cfg, self.output_dir)
        return gen.generate_all(plan, dry_run=self.dry_run)

    def _stage_captions(
        self,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
    ) -> dict[str, Path]:
        console.rule("[bold]Stage 5: Captions[/bold]")

        if not scene_audios:
            console.print("[yellow]No audio — skipping captions.[/yellow]")
            return {}

        # Mix all scene narrations into a single audio file for Whisper.
        # Reuse the mix only when the exact set of scene audio files is unchanged.
        mixed_path = self.build_dir / "mixed_narration.mp3"
        mixed_key_path = self.build_dir / "mixed_narration.key"
        import hashlib

        mix_key = hashlib.sha256(
            "|".join(a.audio_path.name for a in scene_audios).encode()
        ).hexdigest()
        stale = (
            not mixed_path.exists()
            or not mixed_key_path.exists()
            or mixed_key_path.read_text().strip() != mix_key
        )
        if stale and not self.dry_run:
            _mix_audio_files([a.audio_path for a in scene_audios], mixed_path)
            mixed_key_path.write_text(mix_key)

        full_script = "\n ".join(a.text for a in scene_audios)
        total_duration = sum(a.duration_secs for a in scene_audios)

        # Also caption any voice-over languages, so translated captions exist.
        languages = list(self.cfg.captions.languages)
        for lang in voice_languages(self.cfg):
            if lang not in languages:
                languages.append(lang)

        gen = CaptionGenerator(self.cfg, self.build_dir)
        return gen.generate(
            mixed_audio_path=mixed_path,
            script_text=full_script,
            video_duration_secs=total_duration,
            output_dir=self.output_dir,
            dry_run=self.dry_run,
            languages=languages,
        )

    def _stage_render(
        self,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
        demo_videos: dict[str, Path],
        srt_path: Path | None,
    ) -> Path:
        console.rule("[bold]Stage 6: Render[/bold]")
        renderer = Renderer(self.cfg, self.remotion_dir)
        return renderer.render(
            plan=plan,
            scene_audios=scene_audios,
            demo_videos=demo_videos,
            srt_path=srt_path,
            output_dir=self.output_dir,
            build_dir=self.build_dir,
            dry_run=self.dry_run,
        )

    def _stage_bilingual(
        self,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
    ) -> dict[str, Path]:
        """Translate narration and build one dubbed video per language."""
        languages = voice_languages(self.cfg)
        if not languages:
            return {}
        console.rule("[bold]Bilingual voice-over[/bold]")
        if self.dry_run:
            console.print("[yellow]--dry-run: skipping bilingual voice-over[/yellow]")
            return {}

        base_video = self.output_dir / "video_clean.mp4"
        if not base_video.exists():
            console.print(
                f"[yellow]No base video at {base_video} — skipping bilingual voice-over.[/yellow]"
            )
            return {}

        from videogen.caption_burn import burn_captions, has_subtitle_filter
        from videogen.llm import LLMClient

        llm = LLMClient(self.cfg)
        results: dict[str, Path] = {}
        for lang in languages:
            console.print(f"[cyan]Dubbing language: {lang}[/cyan]")
            srt_lang = self.output_dir / f"captions_{lang}.srt"
            if not srt_lang.exists():
                # Build translated captions on demand (reuses English audio timings).
                self._stage_captions(plan, scene_audios)
            if not srt_lang.exists():
                console.print(f"[yellow]No translated captions for {lang}; skipping.[/yellow]")
                continue

            texts = load_or_translate_narration(
                plan, lang, llm, self.build_dir / "translations"
            )
            translated_plan = apply_translations(plan, texts)
            gen = VoiceGenerator(
                self.cfg,
                self.output_dir,
                language=lang,
                voice_override=voice_for_language(self.cfg, lang),
            )
            translated_audios = gen.generate_all(translated_plan)
            if not translated_audios:
                console.print(f"[yellow]No translated audio for {lang}; skipping.[/yellow]")
                continue

            dub_audio = self.build_dir / f"dub_{lang}.mp3"
            assemble_dub_audio(translated_audios, scene_audios, dub_audio)

            paths = bilingual_output_paths(self.output_dir, lang)
            dubbed_base = self.output_dir / f".video_{lang}_clean.mp4"
            if not dub_video(base_video, dub_audio, dubbed_base):
                console.print(f"[red]Could not mux audio for {lang}.[/red]")
                continue

            captioned_ok = False
            if has_subtitle_filter():
                captioned_ok = burn_captions(
                    dubbed_base,
                    srt_lang,
                    paths["captioned"],
                    accent_color=plan.accent_color,
                    font_size_px=int(
                        getattr(getattr(self.cfg, "captions", None), "font_size_px", 44)
                    ),
                    demo_ranges=_demo_ranges(plan, scene_audios),
                    width=self.cfg.render.width,
                    height=self.cfg.render.height,
                    crf=self.cfg.render.crf,
                )
            if not captioned_ok:
                dubbed_base.replace(paths["captioned"])
                dubbed_base = paths["captioned"]
            embed_srt_language(paths["captioned"], srt_lang, paths["subtitled"], lang)
            dubbed_base.unlink(missing_ok=True)
            results[lang] = paths["captioned"]
            console.print(f"[green]✓ {lang}: {paths['captioned'].name}[/green]")
        return results

    def _stage_qa(
        self,
        video_path: Path,
        plan: VideoPlan,
        srt_path: Path | None,
        scene_audios: list[SceneAudio] | None = None,
    ) -> None:
        console.rule("[bold]Stage 7: QA[/bold]")
        if self.dry_run or not video_path.exists():
            console.print("[yellow]Skipping QA (dry-run or video not found)[/yellow]")
            return

        script_text = " ".join(s.narration for s in plan.scenes)
        pacing = self.cfg.pacing
        result = run_qa(
            video_path=video_path,
            target_duration_secs=plan.total_target_secs,
            srt_path=srt_path,
            script_text=script_text,
            scene_durations=[
                (a.scene_index, a.duration_secs) for a in (scene_audios or [])
            ]
            or None,
            min_scene_secs=pacing.scene_min_secs,
            max_scene_secs=pacing.scene_max_secs,
            duration_tolerance_secs=pacing.total_tolerance_secs,
            plan=plan,
            demo_dir=self.build_dir / "demo",
            report_path=self.output_dir / "qa_report.txt",
        )
        if not result.passed:
            console.print(
                "[bold red]QA failed — review the issues above before distributing.[/bold red]"
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _load_plan(self) -> VideoPlan:
        plan_path = self.build_dir / "plan.json"
        if not plan_path.exists():
            raise FileNotFoundError(
                f"build/plan.json not found. Run `videogen plan` first."
            )
        try:
            plan = VideoPlan.model_validate_json(plan_path.read_text())
        except Exception as exc:  # noqa: BLE001 - show a clear error to the user
            console.print(f"[bold red]Invalid plan.json:[/bold red] {exc}")
            raise SystemExit(1) from exc
        issues = validate_plan(plan)
        if issues:
            console.print("[bold red]Plan errors:[/bold red]")
            for issue in issues:
                console.print(f"  [red]•[/red] {issue}")
            raise SystemExit(1)
        return plan

    def _load_cached_voice(self, plan: VideoPlan) -> list[SceneAudio] | None:
        gen = VoiceGenerator(self.cfg, self.output_dir)
        return gen.load_cached(plan)

    def _load_cached_captions(
        self,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
    ) -> dict[str, Path] | None:
        """Return existing caption files if they are newer than the audio."""
        if not scene_audios:
            return None
        en_srt = self.output_dir / "captions_en.srt"
        if not en_srt.exists():
            return None
        newest_audio = max(
            (a.audio_path.stat().st_mtime for a in scene_audios if a.audio_path.exists()),
            default=0.0,
        )
        if en_srt.stat().st_mtime < newest_audio:
            return None
        result: dict[str, Path] = {"en": en_srt}
        for lang in self.cfg.captions.languages:
            if lang == "en":
                continue
            path = self.output_dir / f"captions_{lang}.srt"
            if path.exists():
                result[lang] = path
        return result

    def _load_demo_videos(self, plan: VideoPlan) -> dict[str, Path]:
        demo_dir = self.build_dir / "demo"
        result: dict[str, Path] = {}
        if not demo_dir.exists():
            return result
        for flow in plan.demo_flows:
            desktop = [
                p
                for p in demo_dir.glob(f"{flow.name}_*.webm")
                if "_mobile_" not in p.name
            ]
            if desktop:
                result[flow.name] = max(desktop, key=lambda p: p.stat().st_mtime)
            if plan.has_responsive_mobile:
                mobile = list(demo_dir.glob(f"{flow.name}_mobile_*.webm"))
                if mobile:
                    result[f"{flow.name}_mobile"] = max(
                        mobile, key=lambda p: p.stat().st_mtime
                    )
        return result

    def _print_summary(self, video_path: Path) -> None:
        console.print("\n[bold]Output files:[/bold]")
        for f in sorted(self.output_dir.glob("*")):
            size_mb = f.stat().st_size / 1024 / 1024
            console.print(f"  {f.name:40s} {size_mb:.1f}MB")


def _demo_ranges(
    plan: VideoPlan, scene_audios: list[SceneAudio]
) -> list[tuple[float, float]]:
    """Time ranges (seconds) of live_demo scenes, for caption lift."""
    ranges: list[tuple[float, float]] = []
    offset = 0.0
    for scene in plan.scenes:
        duration = next(
            (a.duration_secs for a in scene_audios if a.scene_index == scene.index), 10.0
        )
        if scene.type == "live_demo":
            ranges.append((offset, offset + duration))
        offset += duration
    return ranges


def _mix_audio_files(paths: list[Path], output: Path) -> None:
    """Concatenate audio files into one using ffmpeg concat."""
    import tempfile

    if not paths:
        return

    list_file = Path(tempfile.mktemp(suffix=".txt"))
    list_file.write_text("\n".join(f"file '{p.resolve()}'" for p in paths if p.exists()))

    import subprocess
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c", "copy",
            str(output),
        ],
        check=True,
        capture_output=True,
    )
    list_file.unlink(missing_ok=True)
