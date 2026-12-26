"""Mix background music under narration with ffmpeg sidechain ducking.

The narration is used as the sidechain key, so the music drops while a voice
is speaking. Falls back to the original video if ffmpeg cannot mix.
"""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


def _video_duration(path: Path) -> float:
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


def mix_background_music(
    video_in: Path,
    video_out: Path,
    music_path: Path,
    *,
    duration: float | None = None,
    volume: float = 0.25,
    fade_in_secs: float = 1.5,
    fade_out_secs: float = 2.5,
    duck_threshold: float = 0.03,
    duck_ratio: float = 8.0,
    attack_ms: int = 5,
    release_ms: int = 350,
) -> bool:
    """Mix `music_path` under the narration of `video_in` into `video_out`.

    Returns True on success. On failure, logs the reason and returns False.
    """
    if not music_path.exists():
        logger.warning("Background music file not found: %s", music_path)
        return False
    dur = duration or _video_duration(video_in)
    if dur <= 0:
        logger.warning("Cannot determine video duration for music mix")
        return False

    fade_in = max(0.0, min(fade_in_secs, dur / 4))
    fade_out = max(0.0, min(fade_out_secs, dur / 4))
    fade_out_start = max(0.0, dur - fade_out)

    filter_complex = (
        "[0:a]asplit=2[voice][sc];"
        f"[1:a]volume={volume:.3f},atrim=0:{dur:.3f},"
        f"afade=t=in:st=0:d={fade_in:.3f},"
        f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}[music];"
        f"[music][sc]sidechaincompress=threshold={duck_threshold:.3f}:"
        f"ratio={duck_ratio:.2f}:attack={attack_ms}:release={release_ms}[ducked];"
        "[voice][ducked]amix=inputs=2:duration=first:dropout_transition=0[a]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_in),
        "-stream_loop",
        "-1",
        "-i",
        str(music_path),
        "-filter_complex",
        filter_complex,
        "-map",
        "0:v",
        "-map",
        "[a]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(video_out),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not video_out.exists():
        logger.warning("Music mix failed: %s", result.stderr[-300:])
        return False
    logger.info("Mixed music into %s", video_out)
    return True
