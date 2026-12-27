"""Renderer — orchestrates Remotion to produce the final video.

- Renders each scene once (VideoClean) as a cached chunk. Only changed
  scenes render again.
- Concatenates chunks into `video_clean.mp4`.
- Burns captions for `video_captioned.mp4` with ffmpeg when available,
  otherwise renders captioned scene chunks as a fallback.
- Embeds the SRT as a soft track for `video_subtitled.mp4`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from rich.console import Console

from videogen.audio_mix import mix_background_music
from videogen.caption_burn import burn_captions, has_subtitle_filter
from videogen.config import RenderConfig, Settings
from videogen.demo.sync import (
    retime_clip,
    retime_needed,
    scene_word_timings,
    target_times,
)
from videogen.planner import VideoPlan
from videogen.social import make_social_cutdowns
from videogen.voice import SceneAudio, audio_envelope

logger = logging.getLogger(__name__)
console = Console()

_CACHE_VERSION = 3


class Renderer:
    """Drives Remotion to render the final video."""

    def __init__(self, cfg: Settings, remotion_dir: Path) -> None:
        self.cfg = cfg
        self.render_cfg: RenderConfig = cfg.render
        self.remotion_dir = remotion_dir
        self._bundle_dir: Path | None = None

    def _output_scale(self) -> float:
        """Return the render scale factor (1 = layout size, 2 = double)."""
        value = float(getattr(self.render_cfg, "output_scale", 1.0) or 1.0)
        if self.render_cfg.low_res_preview:
            return 0.5
        return max(1.0, min(2.0, value))

    def _output_size(self, width: int, height: int) -> tuple[int, int]:
        """Return the final pixel size after output scaling."""
        scale = self._output_scale()
        return round(width * scale), round(height * scale)

    def render(
        self,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
        demo_videos: dict[str, Path],
        srt_path: Path | None,
        output_dir: Path,
        build_dir: Path,
        dry_run: bool = False,
    ) -> Path:
        """Render the final video(s). Returns the captioned MP4 path."""
        output_dir.mkdir(parents=True, exist_ok=True)
        build_dir.mkdir(parents=True, exist_ok=True)
        scene_cache = build_dir / "scene_cache"
        scene_cache.mkdir(parents=True, exist_ok=True)

        word_timings = self._load_word_timings(build_dir, scene_audios)
        props = self._build_props(
            plan, scene_audios, demo_videos, srt_path, output_dir, build_dir, word_timings
        )
        props_path = build_dir / "remotion_props.json"
        props_path.write_text(json.dumps(props, indent=2, default=str))
        logger.info("Remotion props written to %s", props_path)

        if dry_run:
            console.print("[yellow]--dry-run: skipping Remotion render[/yellow]")
            return output_dir / "video_captioned.mp4"

        self._ensure_remotion_deps(build_dir, output_dir)
        self._bundle_dir = self._ensure_bundle(build_dir)

        plan_props = props["plan"]
        scenes = props["scenes"]
        width = props["width"]
        height = props["height"]
        fps = props["fps"]

        # 1. Render clean scene chunks (cached per scene)
        console.print("[cyan]Rendering scenes...[/cyan]")
        clean_chunks: list[Path] = []
        pending_clean: list[tuple[dict, Path]] = []
        for scene in scenes:
            key = self._scene_cache_key(
                scene, plan_props, width, height, fps, build_dir, output_dir, variant="clean"
            )
            chunk = scene_cache / f"scene_{scene['index']:03d}_clean_{key}.mp4"
            if chunk.exists():
                console.print(f"  [dim]scene {scene['index']}: cache hit[/dim]")
            else:
                pending_clean.append((scene, chunk))
            clean_chunks.append(chunk)
        self._render_many(
            pending=pending_clean,
            plan_props=plan_props,
            width=width,
            height=height,
            fps=fps,
            build_dir=build_dir,
            composition="VideoClean",
            variant="clean",
            offsets=None,
            srt_path=None,
        )

        clean_out = output_dir / "video_clean.mp4"
        self._concat(clean_chunks, clean_out)
        self._maybe_mix_music(clean_out, output_dir, plan, scene_audios)

        # 2. Captioned output: burn with ffmpeg when possible, else Remotion
        captioned_out = output_dir / "video_captioned.mp4"
        burn_in = bool(getattr(getattr(self.cfg, "captions", None), "burn_in", True))
        burned = False
        if srt_path and srt_path.exists() and burn_in:
            if has_subtitle_filter():
                demo_ranges = _demo_scene_ranges(plan, scene_audios)
                out_w, out_h = self._output_size(width, height)
                burned = burn_captions(
                    clean_out,
                    srt_path,
                    captioned_out,
                    accent_color=plan.accent_color,
                    font_size_px=int(
                        getattr(getattr(self.cfg, "captions", None), "font_size_px", 44)
                    ),
                    demo_ranges=demo_ranges,
                    width=out_w,
                    height=out_h,
                    crf=self.render_cfg.crf,
                )
            else:
                logger.info("ffmpeg has no subtitles filter; using Remotion captions")

        if not burned:
            has_captions = bool(srt_path and srt_path.exists() and burn_in)
            if has_captions:
                console.print("[cyan]Rendering captioned scenes...[/cyan]")
                cap_chunks: list[Path] = []
                pending_cap: list[tuple[dict, Path]] = []
                offsets: dict[int, float] = {}
                offset = 0.0
                for scene in scenes:
                    offsets[scene["index"]] = offset
                    key = self._scene_cache_key(
                        scene,
                        plan_props,
                        width,
                        height,
                        fps,
                        build_dir,
                        output_dir,
                        variant="captioned",
                        offset_secs=offset,
                    )
                    chunk = scene_cache / f"scene_{scene['index']:03d}_captioned_{key}.mp4"
                    if not chunk.exists():
                        pending_cap.append((scene, chunk))
                    cap_chunks.append(chunk)
                    offset += float(scene.get("duration_secs") or 10.0)
                self._render_many(
                    pending=pending_cap,
                    plan_props=plan_props,
                    width=width,
                    height=height,
                    fps=fps,
                    build_dir=build_dir,
                    composition="VideoCaptioned",
                    variant="captioned",
                    offsets=offsets,
                    srt_path=srt_path,
                )
                self._concat(cap_chunks, captioned_out)
                self._maybe_mix_music(captioned_out, output_dir, plan, scene_audios)
            else:
                shutil.copy2(clean_out, captioned_out)

        # 3. Soft-subtitle version + contact sheet
        if srt_path and srt_path.exists():
            self._embed_srt(captioned_out, srt_path, output_dir / "video_subtitled.mp4")

        self._make_contact_sheet(captioned_out, output_dir / "contact_sheet.jpg")

        # 4. Poster/thumbnails and social cut-downs
        if getattr(self.render_cfg, "export_thumbnails", True):
            self._export_thumbnails(captioned_out, output_dir, plan, scene_audios)
        cutdowns = getattr(self.render_cfg, "social_cutdowns", []) or []
        if cutdowns:
            make_social_cutdowns(
                captioned_out, plan, scene_audios, output_dir, list(cutdowns)
            )

        return captioned_out

    # ------------------------------------------------------------------
    # Props
    # ------------------------------------------------------------------

    def _build_props(
        self,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
        demo_videos: dict[str, Path],
        srt_path: Path | None,
        output_dir: Path,
        build_dir: Path | None = None,
        word_timings: list[dict] | None = None,
    ) -> dict:
        """Build the props object passed to Remotion."""
        audio_map = {
            a.scene_index: f"out/voice/{Path(a.audio_path).name}" for a in scene_audios
        }
        audio_paths = {a.scene_index: Path(a.audio_path) for a in scene_audios}
        durations = {a.scene_index: a.duration_secs for a in scene_audios}
        scene_words = (
            scene_word_timings(plan, durations, word_timings or [])
            if word_timings
            else {}
        )
        flows = {f.name: f for f in plan.demo_flows}
        scenes_data = []

        for scene in plan.scenes:
            s = scene.model_dump()
            s["audio_path"] = audio_map.get(scene.index, "")
            s["duration_secs"] = durations.get(scene.index, 10.0)
            scene_timings = scene_words.get(scene.index, [])
            if scene_timings:
                s["word_timings"] = [
                    [word, round(start, 3), round(end, 3)]
                    for word, start, end in scene_timings
                ]
            audio_file = audio_paths.get(scene.index)
            s["audio_envelope"] = (
                audio_envelope(audio_file, self.render_cfg.fps)
                if audio_file and audio_file.exists()
                else []
            )
            if scene.demo_flow and scene.demo_flow in demo_videos:
                mobile_key = f"{scene.demo_flow}_mobile"
                use_mobile = plan.has_responsive_mobile and mobile_key in demo_videos
                demo_path = demo_videos[mobile_key] if use_mobile else demo_videos[scene.demo_flow]
                s["demo_video_path"] = f"build/demo/{Path(demo_path).name}"
                if use_mobile:
                    s["device_type"] = "phone"
                # Use the capture sidecar to make intentional camera moves around
                # real interactions, without runtime filesystem reads in Remotion.
                s["demo_duration_secs"] = _probe_duration(demo_path)
                viewport = {"width": 1920, "height": 1080}
                sidecar = demo_path.with_suffix(".json")
                if sidecar.exists():
                    try:
                        data = json.loads(sidecar.read_text())
                        s["demo_actions"] = data.get("actions", [])
                        if isinstance(data.get("viewport"), dict):
                            viewport = data["viewport"]
                    except (OSError, json.JSONDecodeError):
                        logger.warning("Could not read demo actions sidecar: %s", sidecar)
                s["demo_viewport_width"] = int(viewport.get("width") or 1920)
                s["demo_viewport_height"] = int(viewport.get("height") or 1080)
                if build_dir is not None:
                    self._sync_demo_scene(
                        s=s,
                        flow=flows.get(scene.demo_flow),
                        demo_path=demo_path,
                        words=scene_words.get(scene.index, []),
                        build_dir=build_dir,
                    )
            scenes_data.append(s)

        srt_content = ""
        if srt_path and srt_path.exists():
            try:
                srt_content = srt_path.read_text(encoding="utf-8")
            except OSError:
                logger.warning("Could not read caption file: %s", srt_path)

        logo_src = self._brand_logo()
        logo_path = f"logo{logo_src.suffix.lower()}" if logo_src else ""
        watermark_src = self._brand_watermark()
        watermark_path = f"watermark{watermark_src.suffix.lower()}" if watermark_src else ""
        brand = getattr(self.cfg, "brand", None)
        watermark_opacity = getattr(brand, "watermark_opacity", 0.35)
        avatar_cfg = getattr(self.cfg, "avatar", None)

        return {
            "plan": {
                "title": plan.title,
                "accent_color": plan.accent_color,
                "secondary_color": plan.secondary_color,
                "font_heading": plan.font_heading,
                "font_body": plan.font_body,
                "has_responsive_mobile": plan.has_responsive_mobile,
                "srt_content": srt_content,
                "logo_path": logo_path,
                "watermark_path": watermark_path,
                "watermark_opacity": watermark_opacity,
                "avatar": {
                    "enabled": bool(getattr(avatar_cfg, "enabled", False)),
                    "style": str(getattr(avatar_cfg, "style", "presenter")),
                    "position": str(getattr(avatar_cfg, "position", "bottom-right")),
                    "name": str(getattr(avatar_cfg, "name", "AI Presenter")),
                    "show_in_demo": bool(getattr(avatar_cfg, "show_in_demo", True)),
                    "size": int(getattr(avatar_cfg, "size", 230)),
                },
            },
            "scenes": scenes_data,
            "srt_path": str(srt_path) if srt_path else "",
            "width": self.render_cfg.width,
            "height": self.render_cfg.height,
            "fps": self.render_cfg.fps,
        }

    def _sync_demo_scene(
        self,
        *,
        s: dict,
        flow,
        demo_path: Path,
        words: list[tuple[str, float, float]],
        build_dir: Path,
    ) -> None:
        """Retime the demo clip so actions land when the narration says the cue."""
        actions = s.get("demo_actions") or []
        clip_secs = float(s.get("demo_duration_secs") or 0.0)
        scene_secs = float(s.get("duration_secs") or 0.0)
        if flow is None or not actions or not words or clip_secs <= 0 or scene_secs <= 0:
            return
        ratio = scene_secs / clip_secs
        if ratio < 0.4 or ratio > 2.5:
            logger.info(
                "scene %s: skipping demo sync (clip %.1fs vs scene %.1fs)",
                s.get("index"), clip_secs, scene_secs,
            )
            return
        targets = target_times(flow, words, scene_secs)
        sources = [float(a.get("timestamp_ms", 0.0)) / 1000.0 for a in actions]
        if len(targets) != len(sources) or not retime_needed(sources, targets):
            return
        key = hashlib.sha256(
            (
                json.dumps([round(t, 3) for t in targets])
                + str(demo_path.stat().st_mtime)
            ).encode()
        ).hexdigest()[:10]
        synced = build_dir / "demo" / f"{demo_path.stem}_synced_{key}.mp4"
        ok = synced.exists() or retime_clip(
            demo_path, synced, sources, targets, clip_secs, scene_secs
        )
        if not ok:
            return
        s["demo_video_path"] = f"build/demo/{synced.name}"
        s["demo_duration_secs"] = scene_secs
        for action, target in zip(actions, targets):
            action["timestamp_ms"] = round(target * 1000)
        s["demo_actions"] = actions
        logger.info(
            "scene %s: demo actions synced to voice (%d actions)",
            s.get("index"), len(actions),
        )

    def _load_word_timings(
        self, build_dir: Path, scene_audios: list[SceneAudio]
    ) -> list[dict]:
        """Load caption word timings when they are newer than the narration audio."""
        path = build_dir / "word_timings.json"
        if not path.exists():
            return []
        newest_audio = max(
            (a.audio_path.stat().st_mtime for a in scene_audios if Path(a.audio_path).exists()),
            default=0.0,
        )
        if path.stat().st_mtime < newest_audio:
            logger.info("Word timings are older than the audio; demo sync will be skipped")
            return []
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            return []
        return data if isinstance(data, list) else []

    # ------------------------------------------------------------------
    # Brand, music, thumbnails
    # ------------------------------------------------------------------

    def _brand_logo(self) -> Path | None:
        brand = getattr(self.cfg, "brand", None)
        logo = getattr(brand, "logo", None) if brand else None
        if not logo:
            logo = self.cfg.input.logo if self.cfg.input else None
        return Path(logo) if logo and Path(logo).exists() else None

    def _brand_watermark(self) -> Path | None:
        brand = getattr(self.cfg, "brand", None)
        watermark = getattr(brand, "watermark", None) if brand else None
        return Path(watermark) if watermark and Path(watermark).exists() else None

    def _maybe_mix_music(
        self,
        clean_out: Path,
        output_dir: Path,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
    ) -> None:
        music = getattr(self.cfg, "music", None)
        music_path = getattr(music, "path", None) if music else None
        if not music_path or not Path(music_path).exists():
            return
        duration = sum(a.duration_secs for a in scene_audios) or None
        temp_out = output_dir / ".video_clean_music.mp4"
        ok = mix_background_music(
            clean_out,
            temp_out,
            Path(music_path),
            duration=duration,
            volume=float(getattr(music, "volume", 0.25)),
            fade_in_secs=float(getattr(music, "fade_in_secs", 1.5)),
            fade_out_secs=float(getattr(music, "fade_out_secs", 2.5)),
            duck_threshold=float(getattr(music, "duck_threshold", 0.03)),
            duck_ratio=float(getattr(music, "duck_ratio", 8.0)),
            attack_ms=int(getattr(music, "attack_ms", 5)),
            release_ms=int(getattr(music, "release_ms", 350)),
        )
        if ok:
            temp_out.replace(clean_out)
        else:
            temp_out.unlink(missing_ok=True)

    def _export_thumbnails(
        self,
        video_path: Path,
        output_dir: Path,
        plan: VideoPlan,
        scene_audios: list[SceneAudio],
    ) -> None:
        duration = _get_video_duration(video_path)
        if duration <= 0:
            return
        thumbs_dir = output_dir / "thumbnails"
        thumbs_dir.mkdir(parents=True, exist_ok=True)

        poster_time: float | None = None
        offset = 0.0
        for scene in plan.scenes:
            dur = next(
                (a.duration_secs for a in scene_audios if a.scene_index == scene.index),
                10.0,
            )
            if scene.type == "title":
                poster_time = offset + dur * 0.65
                break
            offset += dur
        if poster_time is None or poster_time >= duration:
            poster_time = duration * 0.2
        self._grab_frame(video_path, poster_time, output_dir / "poster.png")

        for i, fraction in enumerate((0.2, 0.4, 0.6, 0.8), start=1):
            self._grab_frame(
                video_path, duration * fraction, thumbs_dir / f"thumb_{i:02d}.png"
            )

    def _grab_frame(self, video_path: Path, secs: float, output_path: Path) -> None:
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{max(0.0, secs):.2f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                str(output_path),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            logger.warning("Frame export failed (%s): %s", output_path, result.stderr[-150:])

    # ------------------------------------------------------------------
    # Assets
    # ------------------------------------------------------------------

    def _ensure_remotion_deps(self, build_dir: Path, output_dir: Path) -> None:
        """Install node_modules if needed and copy runtime assets to public."""
        nm = self.remotion_dir / "node_modules"
        if not nm.exists():
            console.print("[cyan]Installing Remotion dependencies...[/cyan]")
            subprocess.run(
                ["npm", "install"],
                cwd=self.remotion_dir,
                check=True,
                capture_output=True,
            )

        public_dir = self.remotion_dir / "public"
        public_dir.mkdir(parents=True, exist_ok=True)

        slides_dir = (build_dir / "slides").resolve()
        if slides_dir.exists():
            (public_dir / "build" / "slides").mkdir(parents=True, exist_ok=True)
            for p in slides_dir.glob("*.png"):
                shutil.copy2(p, public_dir / p.name)
                shutil.copy2(p, public_dir / "build" / "slides" / p.name)

        voice_dir = (output_dir / "voice").resolve()
        if voice_dir.exists():
            (public_dir / "out" / "voice").mkdir(parents=True, exist_ok=True)
            for p in voice_dir.glob("*.mp3"):
                shutil.copy2(p, public_dir / "out" / "voice" / p.name)

        demo_dir = (build_dir / "demo").resolve()
        if demo_dir.exists():
            (public_dir / "build" / "demo").mkdir(parents=True, exist_ok=True)
            for pattern in ("*.webm", "*.mp4"):
                for p in demo_dir.glob(pattern):
                    shutil.copy2(p, public_dir / "build" / "demo" / p.name)

        logo = self._brand_logo()
        if logo:
            shutil.copy2(logo, public_dir / f"logo{logo.suffix.lower()}")
        watermark = self._brand_watermark()
        if watermark:
            shutil.copy2(watermark, public_dir / f"watermark{watermark.suffix.lower()}")

    # ------------------------------------------------------------------
    # Scene-level cache and rendering
    # ------------------------------------------------------------------

    def _scene_cache_key(
        self,
        scene: dict,
        plan_props: dict,
        width: int,
        height: int,
        fps: int,
        build_dir: Path,
        output_dir: Path,
        variant: str,
        offset_secs: float | None = None,
    ) -> str:
        plan_for_key = {k: v for k, v in plan_props.items() if k != "srt_content"}
        payload: dict = {
            "v": _CACHE_VERSION,
            "variant": variant,
            "scene": scene,
            "plan": plan_for_key,
            "width": width,
            "height": height,
            "fps": fps,
            "low_res": bool(self.render_cfg.low_res_preview),
            "scale": self._output_scale(),
        }
        if variant == "captioned":
            payload["srt_content"] = plan_props.get("srt_content", "")
            payload["offset_secs"] = round(float(offset_secs or 0.0), 3)

        # Referenced slide files
        assets_info = []
        for asset in scene.get("assets") or []:
            p = build_dir / "slides" / Path(asset).name
            if p.exists():
                st = p.stat()
                assets_info.append([asset, st.st_size, int(st.st_mtime)])
        payload["assets"] = assets_info

        # Audio and demo file identity
        audio_name = Path(str(scene.get("audio_path") or "")).name
        if audio_name:
            p = output_dir / "voice" / audio_name
            if p.exists():
                st = p.stat()
                payload["audio"] = [audio_name, st.st_size, int(st.st_mtime)]
        demo_name = Path(str(scene.get("demo_video_path") or "")).name
        if demo_name:
            p = build_dir / "demo" / demo_name
            if p.exists():
                st = p.stat()
                payload["demo"] = [demo_name, st.st_size, int(st.st_mtime)]

        encoded = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(encoded.encode()).hexdigest()[:16]

    def _ensure_bundle(self, build_dir: Path) -> Path | None:
        """Create one Remotion bundle for this render run."""
        bundle_dir = build_dir / "remotion_bundle"
        if bundle_dir.exists():
            shutil.rmtree(bundle_dir, ignore_errors=True)
        console.print("[cyan]Bundling Remotion project once...[/cyan]")
        result = subprocess.run(
            [
                "npx", "remotion", "bundle", "src/index.ts",
                "--out-dir", str(bundle_dir.resolve()),
            ],
            cwd=self.remotion_dir,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not bundle_dir.exists():
            logger.warning(
                "Remotion bundle failed (%s); rendering from source instead.",
                (result.stderr or "")[-300:],
            )
            return None
        logger.info("Remotion bundle: %s", bundle_dir)
        return bundle_dir

    def _render_many(
        self,
        *,
        pending: list[tuple[dict, Path]],
        plan_props: dict,
        width: int,
        height: int,
        fps: int,
        build_dir: Path,
        composition: str,
        variant: str,
        offsets: dict[int, float] | None,
        srt_path: Path | None,
    ) -> None:
        """Render uncached scene chunks, several at a time when allowed."""
        if not pending:
            return
        for scene, _ in pending:
            console.print(f"  [cyan]scene {scene['index']}: rendering[/cyan]")
        workers = max(
            1,
            min(
                int(getattr(self.render_cfg, "parallel_scenes", 1) or 1),
                len(pending),
                os.cpu_count() or 1,
            ),
        )
        concurrency = max(1, int(self.render_cfg.concurrency) // workers)

        def run(item: tuple[dict, Path]) -> None:
            scene, chunk = item
            self._render_scene_chunk(
                chunk_path=chunk,
                plan_props=plan_props,
                scene=scene,
                width=width,
                height=height,
                fps=fps,
                composition=composition,
                offset_secs=float((offsets or {}).get(scene["index"], 0.0)),
                srt_path=srt_path,
                build_dir=build_dir,
                variant=variant,
                concurrency=concurrency,
            )

        if workers == 1:
            for item in pending:
                run(item)
            return
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run, item) for item in pending]
            for future in as_completed(futures):
                future.result()

    def _render_scene_chunk(
        self,
        *,
        chunk_path: Path,
        plan_props: dict,
        scene: dict,
        width: int,
        height: int,
        fps: int,
        composition: str,
        offset_secs: float,
        srt_path: Path | None,
        build_dir: Path,
        variant: str,
        concurrency: int | None = None,
    ) -> None:
        scene_props = {
            "plan": plan_props,
            "scenes": [scene],
            "srt_path": str(srt_path) if srt_path else "",
            "width": width,
            "height": height,
            "fps": fps,
            "timeline_offset_secs": offset_secs if variant == "captioned" else 0.0,
        }
        props_path = build_dir / "scene_cache" / f"props_{variant}_{scene['index']:03d}.json"
        props_path.write_text(json.dumps(scene_props, indent=2, default=str))

        self._run_remotion(
            props_path=props_path,
            output_path=chunk_path,
            composition=composition,
            concurrency=concurrency,
        )

        # Drop stale chunks for this scene and variant
        for old in chunk_path.parent.glob(f"scene_{scene['index']:03d}_{variant}_*.mp4"):
            if old != chunk_path:
                old.unlink(missing_ok=True)

    def _run_remotion(
        self,
        props_path: Path,
        output_path: Path,
        composition: str,
        concurrency: int | None = None,
    ) -> None:
        """Call `npx remotion render` for one composition."""
        entry = str(self._bundle_dir.resolve()) if self._bundle_dir else "src/index.ts"
        cmd = [
            "npx",
            "remotion",
            "render",
            entry,
            composition,
            str(output_path.resolve()),
            "--props",
            str(props_path.resolve()),
            "--concurrency",
            str(concurrency or self.render_cfg.concurrency),
        ]
        if self.render_cfg.gl:
            cmd.append(f"--gl={self.render_cfg.gl}")
        if self.render_cfg.low_res_preview:
            cmd += ["--scale", "0.5"]
        elif self._output_scale() != 1.0:
            cmd += ["--scale", str(self._output_scale())]

        logger.debug("Running: %s", " ".join(cmd))
        result = subprocess.run(cmd, cwd=self.remotion_dir)
        if result.returncode != 0:
            raise RuntimeError(
                f"Remotion render failed for composition '{composition}'. "
                f"Exit code: {result.returncode}"
            )
        logger.info("Rendered: %s", output_path)

    def _concat(self, chunks: list[Path], output_path: Path) -> None:
        """Join scene chunks into one video, stream-copying when possible."""
        if not chunks:
            raise RuntimeError("No scene chunks to concatenate")
        list_path = output_path.with_suffix(".concat.txt")
        list_path.write_text(
            "\n".join(f"file '{p.resolve()}'" for p in chunks) + "\n",
            encoding="utf-8",
        )
        base = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_path)]
        result = subprocess.run(
            [*base, "-c", "copy", str(output_path)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not output_path.exists():
            logger.warning(
                "Stream-copy concat failed (%s); re-encoding.", result.stderr[-200:]
            )
            result = subprocess.run(
                [
                    *base,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "medium",
                    "-crf",
                    str(self.render_cfg.crf),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    str(output_path),
                ],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                raise RuntimeError(f"ffmpeg concat failed: {result.stderr[-300:]}")
        list_path.unlink(missing_ok=True)
        logger.info("Concatenated %d chunks -> %s", len(chunks), output_path)

    # ------------------------------------------------------------------
    # Post-processing
    # ------------------------------------------------------------------

    def _embed_srt(self, video_path: Path, srt_path: Path, output_path: Path) -> None:
        """Embed SRT as a soft subtitle track using ffmpeg."""
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(srt_path),
            "-c",
            "copy",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=eng",
            str(output_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.warning("SRT embedding failed: %s", result.stderr[:200])
        else:
            logger.info("SRT embedded: %s", output_path)

    def _make_contact_sheet(self, video_path: Path, output_path: Path) -> None:
        """Generate a contact sheet (one frame per 30 seconds)."""
        try:
            duration = _get_video_duration(video_path)
            n_frames = max(1, int(duration / 30))
            interval = duration / n_frames

            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-vf",
                f"select='not(mod(t,{interval:.1f}))',scale=320:-1,tile={n_frames}x1",
                "-frames:v",
                "1",
                str(output_path),
            ]
            subprocess.run(cmd, capture_output=True, check=True)
            logger.info("Contact sheet: %s", output_path)
        except Exception as e:
            logger.warning("Contact sheet generation failed: %s", e)


def _demo_scene_ranges(plan: VideoPlan, scene_audios: list[SceneAudio]) -> list[tuple[float, float]]:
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


def _probe_duration(path: Path) -> float:
    """Return media duration in seconds, or 0.0 when ffprobe fails."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-show_entries",
            "format=duration",
            "-print_format",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(json.loads(result.stdout)["format"]["duration"])
    except Exception:
        return 0.0


def _get_video_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-show_entries",
            "format=duration",
            "-print_format",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(json.loads(result.stdout)["format"]["duration"])
    except Exception:
        return 480.0
