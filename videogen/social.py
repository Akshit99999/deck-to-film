"""Create short social cut-downs from the captioned video.

Picks the highest-value scenes that fit the target length, keeps their order,
and re-encodes the selected segments into one MP4. Captions are already
burned into the source, so cut-downs keep them.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from videogen.planner import VideoPlan
from videogen.voice import SceneAudio

logger = logging.getLogger(__name__)

_SCENE_SCORES = {
    "bullets": 5,
    "stat": 5,
    "live_demo": 4,
    "slide_showcase": 4,
    "outro": 4,
    "title": 3,
    "architecture": 2,
    "custom": 2,
}


def make_social_cutdowns(
    video_path: Path,
    plan: VideoPlan,
    scene_audios: list[SceneAudio],
    output_dir: Path,
    targets: list[int],
) -> list[Path]:
    """Write one MP4 per target length. Returns the files that were made."""
    if not targets or not video_path.exists():
        return []

    intervals: list[tuple[int, str, float, float]] = []
    offset = 0.0
    for scene in plan.scenes:
        duration = next(
            (a.duration_secs for a in scene_audios if a.scene_index == scene.index), 10.0
        )
        intervals.append((scene.index, scene.type, offset, offset + duration))
        offset += duration
    total = offset
    if total <= 0:
        return []

    results: list[Path] = []
    for target in targets:
        if target <= 0 or target >= total - 1.0:
            logger.info("Skip social cut-down %ss (video is %.1fs)", target, total)
            continue
        remaining = float(target)
        picked: dict[int, tuple[float, float]] = {}
        ranked = sorted(
            intervals, key=lambda item: (-_SCENE_SCORES.get(item[1], 2), item[0])
        )
        for index, _stype, start, end in ranked:
            if remaining < 2.0:
                break
            alloc = min(end - start, remaining)
            if alloc < 1.0:
                continue
            picked[index] = (start, start + alloc)
            remaining -= alloc
        if not picked:
            continue
        segments = [picked[i] for i in sorted(picked)]
        out_path = output_dir / f"social_{target}s.mp4"
        if _cut_segments(video_path, segments, out_path):
            results.append(out_path)
    return results


def _cut_segments(
    video_in: Path, segments: list[tuple[float, float]], output_path: Path
) -> bool:
    parts: list[str] = []
    labels: list[str] = []
    for i, (start, end) in enumerate(segments):
        parts.append(
            f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{i}]"
        )
        parts.append(
            f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{i}]"
        )
        labels.append(f"[v{i}][a{i}]")
    filter_complex = (
        ";".join(parts)
        + ";"
        + "".join(labels)
        + f"concat=n={len(segments)}:v=1:a=1[v][a]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_in),
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not output_path.exists():
        logger.warning("Social cut-down failed for %s: %s", output_path, result.stderr[-200:])
        return False
    logger.info("Wrote social cut-down: %s", output_path)
    return True
