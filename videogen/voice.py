"""Voice-over generation — ElevenLabs primary, Edge TTS fallback.

Features:
  - Per-scene audio generation with retry + exponential backoff
  - Cache by SHA-256(text + voice + model) — only re-generates on change
  - ffprobe-measured real durations
  - Loudness normalization to target LUFS
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import edge_tts
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from tenacity import retry, stop_after_attempt, wait_exponential

from videogen.config import Settings, VoiceConfig
from videogen.planner import Scene, VideoPlan

logger = logging.getLogger(__name__)
console = Console()


@dataclass
class SceneAudio:
    scene_index: int
    audio_path: Path
    duration_secs: float
    text: str


class VoiceGenerator:
    """Generates voice-over audio for each scene."""

    def __init__(
        self,
        cfg: Settings,
        output_dir: Path,
        language: str = "en",
        voice_override: str | None = None,
    ) -> None:
        self.cfg = cfg
        self.voice_cfg: VoiceConfig = cfg.voice
        self.language = language.strip().lower() or "en"
        self.voice_override = voice_override
        base = output_dir / "voice"
        # English stays in out/voice/, other languages in out/voice/<lang>/
        self.output_dir = base if self.language == "en" else base / self.language
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_all(self, plan: VideoPlan, dry_run: bool = False) -> list[SceneAudio]:
        """Generate audio for every scene in the plan."""
        total_chars = sum(len(s.narration) for s in plan.scenes)
        console.print(
            f"[cyan]Voice generation:[/cyan] {len(plan.scenes)} scenes, "
            f"{total_chars:,} chars, provider={self.voice_cfg.provider}"
        )
        if dry_run:
            console.print("[yellow]--dry-run: skipping voice generation[/yellow]")
            return []

        results: list[SceneAudio] = []
        with Progress(SpinnerColumn(), TextColumn("{task.description}"), console=console) as prog:
            task = prog.add_task("Generating voice-over...", total=len(plan.scenes))
            for scene in plan.scenes:
                audio = self._generate_scene(scene)
                results.append(audio)
                prog.advance(task)

        return results

    def _scene_voice_id(self, scene: Scene) -> str:
        """Use the language override, scene cast, or configured voice."""
        if self.voice_override:
            return self.voice_override
        return scene.voice_id or self.voice_cfg.voice_id

    def _scene_speed(self, scene: Scene) -> float:
        base = getattr(self.voice_cfg, "speed", 1.0)
        base = float(base) if isinstance(base, (int, float)) else 1.0
        override = getattr(scene, "voice_speed", None) or 1.0
        return max(0.5, min(2.0, base * float(override)))

    def _scene_pause_ms(self, scene: Scene) -> int:
        pause = getattr(scene, "voice_pause_ms", 0) or 0
        return int(pause) if isinstance(pause, (int, float)) else 0

    def scene_audio_path(self, scene: Scene) -> Path:
        """Cache path for one scene's audio (same for generate and lookup)."""
        cache_key = _audio_cache_key(
            scene.narration,
            self._scene_voice_id(scene),
            self.voice_cfg.model,
            self.voice_cfg.provider,
            self._scene_speed(scene),
            self._scene_pause_ms(scene),
            self.language,
        )
        return self.output_dir / f"scene_{scene.index:03d}_{cache_key}.mp3"

    def load_cached(self, plan: VideoPlan) -> list[SceneAudio] | None:
        """Return cached audio for every scene, or None if any file is missing."""
        results: list[SceneAudio] = []
        for scene in plan.scenes:
            path = self.scene_audio_path(scene)
            if not path.exists():
                return None
            results.append(
                SceneAudio(
                    scene_index=scene.index,
                    audio_path=path,
                    duration_secs=_measure_duration(path),
                    text=scene.narration,
                )
            )
        return results

    def _generate_scene(self, scene: Scene) -> SceneAudio:
        """Generate audio for one scene, with caching."""
        voice_id = self._scene_voice_id(scene)
        out_path = self.scene_audio_path(scene)

        if out_path.exists():
            duration = _measure_duration(out_path)
            logger.debug("Voice cache hit: scene %d (%.1fs)", scene.index, duration)
            return SceneAudio(
                scene_index=scene.index,
                audio_path=out_path,
                duration_secs=duration,
                text=scene.narration,
            )

        logger.info("Generating voice for scene %d using [%s]: %.50s...", scene.index, voice_id, scene.narration)

        if self.voice_cfg.provider == "elevenlabs":
            raw_path = self._generate_elevenlabs(scene.narration, voice_id=voice_id)
        else:
            raw_path = asyncio.run(self._generate_edge_tts(scene.narration, voice_id=voice_id))

        # Apply speed/pause, then normalize loudness via ffmpeg
        _normalize_loudness_ffmpeg(
            raw_path,
            out_path,
            target_lufs=self.cfg.render.audio_target_lufs,
            speed=self._scene_speed(scene),
            pause_ms=self._scene_pause_ms(scene),
        )
        raw_path.unlink(missing_ok=True)

        duration = _measure_duration(out_path)
        return SceneAudio(
            scene_index=scene.index,
            audio_path=out_path,
            duration_secs=duration,
            text=scene.narration,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=30))
    def _generate_elevenlabs(self, text: str, voice_id: str | None = None) -> Path:
        """Generate audio via ElevenLabs API. Returns temp MP3 path."""
        from elevenlabs import generate, set_api_key, Voice, VoiceSettings

        target_voice = voice_id or self.voice_cfg.voice_id
        set_api_key(self.cfg.elevenlabs_api_key or "")
        audio_bytes: bytes = generate(  # type: ignore[assignment]
            text=text,
            voice=Voice(
                voice_id=target_voice,
                settings=VoiceSettings(stability=0.5, similarity_boost=0.75),
            ),
            model=self.voice_cfg.model,
        )
        tmp = Path(tempfile.mktemp(suffix=".mp3"))
        tmp.write_bytes(audio_bytes)
        return tmp

    async def _generate_edge_tts(self, text: str, voice_id: str | None = None) -> Path:
        """Generate audio via Edge TTS (free, no API key needed)."""
        target_voice = voice_id or self.voice_cfg.voice_id
        voice_name = _map_edge_tts_voice(target_voice)
        tmp = Path(tempfile.mktemp(suffix=".mp3"))
        communicate = edge_tts.Communicate(text, voice_name)
        await communicate.save(str(tmp))
        return tmp


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def audio_envelope(path: Path, fps: int = 30) -> list[float]:
    """Return loudness per frame (0..1) for the avatar mouth and waveform.

    Decodes the audio with ffmpeg and measures RMS in each 1/fps window.
    Returns an empty list when the audio cannot be decoded.
    """
    try:
        import numpy as np
    except ImportError:  # pragma: no cover - numpy is an install requirement
        return []
    sample_rate = 16000
    try:
        result = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-i", str(path),
                "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "-",
            ],
            capture_output=True,
        )
    except OSError:
        return []
    if result.returncode != 0 or not result.stdout:
        return []
    samples = np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    window = max(1, int(sample_rate / max(1, fps)))
    count = int(np.ceil(len(samples) / window))
    values: list[float] = []
    for i in range(count):
        chunk = samples[i * window : (i + 1) * window]
        if chunk.size == 0:
            break
        values.append(float(np.sqrt(np.mean(chunk * chunk))))
    if not values:
        return []
    peak = float(np.percentile(values, 95)) or float(max(values)) or 1.0
    return [round(min(1.0, v / peak), 3) for v in values]


def _audio_cache_key(
    text: str,
    voice_id: str,
    model: str,
    provider: str = "auto",
    speed: float = 1.0,
    pause_ms: int = 0,
    language: str = "en",
) -> str:
    data = f"{text}|{voice_id}|{model}|{provider}|{speed}|{pause_ms}|{language}"
    return hashlib.sha256(data.encode()).hexdigest()[:12]


def _measure_duration(path: Path) -> float:
    """Return audio duration in seconds using ffprobe."""
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        return 0.0
    data = json.loads(result.stdout)
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "audio":
            return float(stream.get("duration", 0))
    return 0.0


def _normalize_loudness_ffmpeg(
    src: Path,
    dst: Path,
    target_lufs: float = -16.0,
    speed: float = 1.0,
    pause_ms: int = 0,
) -> None:
    """Apply speed and pause, then normalize loudness using ffmpeg."""
    filters: list[str] = []
    if abs(speed - 1.0) > 0.001:
        filters.append(f"atempo={speed:.3f}")
    if pause_ms > 0:
        filters.append(f"apad=pad_dur={pause_ms / 1000:.3f}")
    filters.append(f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11")
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(src),
            "-af", ",".join(filters),
            "-ar", "44100", "-ac", "2",
            str(dst),
        ],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        logger.warning("Loudness normalization failed, copying as-is: %s", result.stderr[:200])
        import shutil
        shutil.copy2(src, dst)


def _map_edge_tts_voice(voice_id: str) -> str:
    """Map a friendly voice name to an Edge TTS voice string."""
    mapping = {
        "Rachel": "en-US-AriaNeural",          # Female (Expressive, clear)
        "Bella": "en-US-JennyNeural",          # Female
        "Josh": "en-US-GuyNeural",             # Male 1 (Energetic, crisp)
        "Sam": "en-US-JasonNeural",            # Male
        "Adam": "en-US-ChristopherNeural",     # Male 2 (Deep, authoritative)
        "Antoni": "en-US-TonyNeural",          # Male
        "en-US-AriaNeural": "en-US-AriaNeural",
        "en-US-GuyNeural": "en-US-GuyNeural",
        "en-US-ChristopherNeural": "en-US-ChristopherNeural",
    }
    if voice_id in mapping:
        return mapping[voice_id]
    # Raw Edge TTS names (e.g. hi-IN-SwaraNeural) pass through unchanged.
    if "Neural" in voice_id and "-" in voice_id:
        return voice_id
    return "en-US-AriaNeural"
