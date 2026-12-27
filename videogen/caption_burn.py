"""Burn SRT captions into a video with ffmpeg when libass is available.

This turns the clean Remotion render into the captioned output without a
second Remotion pass. When ffmpeg lacks the `subtitles` filter, callers fall
back to rendering the captioned Remotion composition.

Word highlighting matches CaptionOverlay: words are spread evenly across each
caption, and the active word switches to the accent color and bold weight.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

_SRT_ENTRY_RE = re.compile(
    r"(\d+)\n(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})\n(.+?)(?=\n\n|\Z)",
    re.DOTALL,
)


@dataclass
class _Entry:
    index: int
    start: float
    end: float
    lines: list[str]


def has_subtitle_filter() -> bool:
    """Return True when this ffmpeg build can burn ASS/SRT subtitles."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return re.search(r"^\s*\S+\s+subtitles\s", result.stdout, re.MULTILINE) is not None


def _parse_srt_time(value: str) -> float:
    hms, ms = value.replace(",", ".").split(".")
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s) + float(f"0.{ms}")


def _ass_time(secs: float) -> str:
    secs = max(0.0, secs)
    cs_total = int(round(secs * 100))
    h = cs_total // 360000
    m = (cs_total % 360000) // 6000
    s = (cs_total % 6000) // 100
    cs = cs_total % 100
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _hex_to_ass_bgr(hex_color: str, alpha: str = "00") -> str:
    color = hex_color.strip().lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    if len(color) != 6:
        color = "6366f1"
    r, g, b = color[0:2], color[2:4], color[4:6]
    return f"&H{alpha}{b.upper()}{g.upper()}{r.upper()}"


def _escape_ass_text(text: str) -> str:
    return text.replace("{", "(").replace("}", ")").replace("\\", "/")


def _parse_srt(text: str) -> list[_Entry]:
    entries: list[_Entry] = []
    for idx, start_s, end_s, body in _SRT_ENTRY_RE.findall(text):
        lines = [line.strip() for line in body.strip().splitlines() if line.strip()]
        if not lines:
            continue
        entries.append(
            _Entry(
                index=int(idx),
                start=_parse_srt_time(start_s),
                end=_parse_srt_time(end_s),
                lines=lines,
            )
        )
    return entries


def build_ass(
    srt_text: str,
    *,
    accent_color: str = "#6366f1",
    font_size_px: int = 44,
    demo_ranges: list[tuple[float, float]] | None = None,
    width: int = 1920,
    height: int = 1080,
) -> str:
    """Build an ASS subtitle script with per-word accent highlighting."""
    entries = _parse_srt(srt_text)
    accent = _hex_to_ass_bgr(accent_color)
    text_color = "&H00FFF0F0"  # matches CaptionOverlay #f0f0ff in BGR form
    box_color = "&H47000000"  # black at ~72% opacity
    demo_ranges = demo_ranges or []

    def _is_demo(start: float) -> bool:
        return any(lo <= start <= hi for lo, hi in demo_ranges)

    # Scale type, outline and margins with the output height so a 4K burn
    # keeps the same look as 1080p.
    s = float(height) / 1080.0
    font = round(font_size_px * s)
    outline = max(1, round(14 * s))
    margin_h = round(80 * s)
    margin_v = round(80 * s)
    margin_v_demo = round(200 * s)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Inter,{font},{text_color},&H00FFFFFF,{box_color},{box_color},-1,0,0,0,100,100,0,0,3,{outline},0,2,{margin_h},{margin_h},{margin_v},1
Style: CaptionDemo,Inter,{font},{text_color},&H00FFFFFF,{box_color},{box_color},-1,0,0,0,100,100,0,0,3,{outline},0,2,{margin_h},{margin_h},{margin_v_demo},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: list[str] = []
    for entry in entries:
        words_per_line = [line.split() for line in entry.lines]
        total_words = sum(len(line) for line in words_per_line)
        if total_words == 0 or entry.end <= entry.start:
            continue
        word_dur = (entry.end - entry.start) / total_words
        style = "CaptionDemo" if _is_demo(entry.start) else "Caption"

        for active in range(total_words):
            start = entry.start + active * word_dur
            end = entry.start + (active + 1) * word_dur
            if end - start < 0.01:
                continue

            rendered_lines: list[str] = []
            cursor = 0
            for line_words in words_per_line:
                parts = []
                for w in line_words:
                    safe = _escape_ass_text(w)
                    if cursor == active:
                        parts.append(
                            rf"{{\c{accent}&\b1}}{safe}{{\c{text_color}&\b0}}"
                        )
                    else:
                        parts.append(safe)
                    cursor += 1
                rendered_lines.append(" ".join(parts))
            text = r"\N".join(rendered_lines)
            prefix = r"{\fad(180,0)}" if active == 0 else ""
            events.append(
                f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},{style},,0,0,0,,{prefix}{text}"
            )

    return header + "\n".join(events) + "\n"


def burn_captions(
    video_in: Path,
    srt_path: Path,
    video_out: Path,
    *,
    accent_color: str = "#6366f1",
    font_size_px: int = 44,
    demo_ranges: list[tuple[float, float]] | None = None,
    width: int = 1920,
    height: int = 1080,
    crf: int = 18,
    preset: str = "fast",
) -> bool:
    """Burn captions from `srt_path` into `video_in`, writing `video_out`.

    Returns True on success. On failure, logs the reason and returns False.
    """
    if not srt_path.exists():
        return False
    ass_path = srt_path.with_suffix(".ass")
    ass_path.write_text(
        build_ass(
            srt_path.read_text(encoding="utf-8"),
            accent_color=accent_color,
            font_size_px=font_size_px,
            demo_ranges=demo_ranges,
            width=width,
            height=height,
        ),
        encoding="utf-8",
    )

    # Run from the ASS directory so the filter path needs no complex escaping.
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_in.resolve()),
        "-vf",
        f"ass={ass_path.name}",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-c:a",
        "copy",
        str(video_out.resolve()),
    ]
    result = subprocess.run(cmd, cwd=ass_path.parent, capture_output=True, text=True)
    if result.returncode != 0 or not video_out.exists():
        logger.warning("ffmpeg caption burn failed: %s", result.stderr[-300:])
        return False
    logger.info("Burned captions into %s", video_out)
    return True
