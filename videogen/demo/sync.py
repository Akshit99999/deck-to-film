"""Sync demo actions to the voice-over.

Recorded demo clips have actions at fixed timestamps. The narration says the
cue for each action at a different time. This module retimes the clip so each
action lands when its cue is spoken, using the word timings from the caption
aligner. When the narration is unknown, cues fall back to an even spread.

All times in the pure helpers are seconds in the scene timeline.
"""

from __future__ import annotations

import logging
import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Actions that create an entry in the capture sidecar.
_ACTIONABLE = {"goto", "click", "type", "scroll", "hover", "press"}


def norm_words(text: str) -> list[str]:
    """Lowercase word tokens without punctuation."""
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def scene_word_timings(
    plan: Any,
    scene_durations: dict[int, float],
    global_timings: list[dict[str, Any]],
) -> dict[int, list[tuple[str, float, float]]]:
    """Split global word timings into per-scene local word timings.

    Global timings come from the caption aligner and cover the concatenated
    narration in plan order.
    """
    result: dict[int, list[tuple[str, float, float]]] = {}
    offset = 0.0
    for scene in plan.scenes:
        duration = float(scene_durations.get(scene.index, 0.0))
        local: list[tuple[str, float, float]] = []
        for item in global_timings:
            try:
                start = float(item["start"])
                end = float(item["end"])
                word = str(item["word"])
            except (KeyError, TypeError, ValueError):
                continue
            if start >= offset - 0.05 and start < offset + duration + 0.05:
                local.append((word, max(0.0, start - offset), max(0.0, end - offset)))
        result[scene.index] = local
        offset += duration
    return result


def match_cue_time(cue: str, words: list[tuple[str, float, float]]) -> float | None:
    """Return the start time of the narration words that match a cue.

    Tries windows around the cue length and picks the best text match.
    Returns None when no window matches well enough.
    """
    cue_tokens = norm_words(cue)
    if not cue_tokens or not words:
        return None

    word_tokens = [norm_words(w[0])[0] if norm_words(w[0]) else "" for w in words]
    best_ratio = 0.0
    best_index: int | None = None
    lengths = {max(1, len(cue_tokens) - 2), len(cue_tokens), len(cue_tokens) + 2}
    for width in lengths:
        if width > len(word_tokens):
            continue
        for start in range(0, len(word_tokens) - width + 1):
            window = [t for t in word_tokens[start : start + width] if t]
            if not window:
                continue
            ratio = SequenceMatcher(None, cue_tokens, window).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_index = start
    if best_index is None or best_ratio < 0.5:
        return None
    return float(words[best_index][1])


def action_steps(flow: Any) -> list[Any]:
    """Return the flow steps that produce a recorded action."""
    return [s for s in flow.steps if s.action in _ACTIONABLE]


def target_times(
    flow: Any,
    words: list[tuple[str, float, float]],
    scene_secs: float,
) -> list[float]:
    """Target time in the scene (seconds) for each recorded action."""
    steps = action_steps(flow)
    count = len(steps)
    if count == 0 or scene_secs <= 0:
        return []

    raw: list[float] = []
    for index, step in enumerate(steps):
        matched = match_cue_time(getattr(step, "narration_cue", ""), words)
        if matched is None:
            # Even spread fallback so unmatched cues still move in order.
            matched = scene_secs * (index + 1) / (count + 1)
        raw.append(matched)

    targets: list[float] = []
    previous = 0.0
    for index, value in enumerate(raw):
        latest = scene_secs - 0.35 - (count - 1 - index) * 0.35
        value = max(0.15, min(max(0.15, latest), value))
        value = max(value, previous + 0.35 if index else value)
        targets.append(value)
        previous = value
    return targets


def retime_segments(
    source_action_secs: list[float],
    target_action_secs: list[float],
    clip_secs: float,
    scene_secs: float,
) -> list[tuple[float, float, float]]:
    """Return (source_start, source_end, new_duration) segments for ffmpeg."""
    src_bounds = [0.0] + sorted(source_action_secs) + [clip_secs]
    dst_bounds = [0.0] + target_action_secs + [scene_secs]
    if len(src_bounds) != len(dst_bounds) or len(src_bounds) < 2:
        return []
    segments: list[tuple[float, float, float]] = []
    for i in range(len(src_bounds) - 1):
        src_start, src_end = src_bounds[i], src_bounds[i + 1]
        dst_dur = dst_bounds[i + 1] - dst_bounds[i]
        if src_end - src_start <= 0.02 or dst_dur <= 0.02:
            return []
        segments.append((src_start, src_end, dst_dur))
    return segments


def retime_clip(
    src: Path,
    dst: Path,
    source_action_secs: list[float],
    target_action_secs: list[float],
    clip_secs: float,
    scene_secs: float,
) -> bool:
    """Write a retimed copy of the demo clip with `ffmpeg`."""
    segments = retime_segments(source_action_secs, target_action_secs, clip_secs, scene_secs)
    if not segments:
        return False

    parts: list[str] = []
    labels: list[str] = []
    for i, (src_start, src_end, dst_dur) in enumerate(segments):
        scale = dst_dur / (src_end - src_start)
        parts.append(
            f"[0:v]trim=start={src_start:.3f}:end={src_end:.3f},"
            f"setpts=(PTS-STARTPTS)*{scale:.5f}[v{i}]"
        )
        labels.append(f"[v{i}]")
    parts.append(
        "".join(labels) + f"concat=n={len(segments)}:v=1:a=0,fps=30[v]"
    )
    filter_complex = ";".join(parts)

    cmd = [
        "ffmpeg", "-y", "-i", str(src.resolve()),
        "-filter_complex", filter_complex,
        "-map", "[v]", "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(dst.resolve()),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
    except OSError as exc:
        logger.warning("Demo clip retime skipped: %s", exc)
        return False
    if result.returncode != 0 or not dst.exists():
        logger.warning("Demo clip retime failed: %s", result.stderr[-300:])
        return False
    logger.info("Synced demo clip: %s", dst.name)
    return True


def retime_needed(
    source_action_secs: list[float], target_action_secs: list[float]
) -> bool:
    """True when actions move by more than 0.25 s on average."""
    if len(source_action_secs) != len(target_action_secs) or not source_action_secs:
        return False
    drift = sum(abs(a - b) for a, b in zip(source_action_secs, target_action_secs))
    return drift / len(source_action_secs) > 0.25
