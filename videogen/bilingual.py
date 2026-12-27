"""Bilingual voice-over — translated narration and dubbed video per language.

For each language in `voice.languages` (other than English):
  1. Translate each scene's narration with the configured LLM (cached).
  2. Generate scene audio with a per-language voice (cached).
  3. Fit each scene's audio to its original scene duration and join the scenes.
  4. Replace the video audio track and burn the translated captions.

English stays the primary output (`video_captioned.mp4`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
from pathlib import Path

from videogen.planner import VideoPlan
from videogen.voice import SceneAudio

logger = logging.getLogger(__name__)

# Default Edge TTS voice for a language prefix. Used when the user did not
# set `voice.voices[lang]`. ElevenLabs keeps the configured voice id.
_LANGUAGE_EDGE_VOICES: dict[str, str] = {
    "hi": "hi-IN-SwaraNeural",
    "es": "es-ES-ElviraNeural",
    "fr": "fr-FR-DeniseNeural",
    "de": "de-DE-KatjaNeural",
    "it": "it-IT-ElsaNeural",
    "pt": "pt-BR-FranciscaNeural",
    "ru": "ru-RU-SvetlanaNeural",
    "ja": "ja-JP-NanamiNeural",
    "ko": "ko-KR-SunHiNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
    "ar": "ar-SA-ZariyahNeural",
}

# ISO 639-2 codes for the soft-subtitle track language tag.
_ISO_639_2: dict[str, str] = {
    "en": "eng",
    "hi": "hin",
    "pa": "pan",
    "es": "spa",
    "fr": "fra",
    "de": "deu",
    "it": "ita",
    "pt": "por",
    "ru": "rus",
    "ja": "jpn",
    "ko": "kor",
    "zh": "zho",
    "ar": "ara",
}

# Keep dubbed speech natural: do not stretch or squeeze more than this.
_MIN_TEMPO = 0.75
_MAX_TEMPO = 1.35


def voice_languages(cfg: object) -> list[str]:
    """Return the non-English languages that need a voice track."""
    voice = getattr(cfg, "voice", None)
    languages = getattr(voice, "languages", None) or []
    result: list[str] = []
    for lang in languages:
        code = str(lang).strip().lower()
        if code and code != "en" and code not in result:
            result.append(code)
    return result


def voice_for_language(cfg: object, lang: str) -> str:
    """Pick the voice id for `lang`: explicit map, then language default."""
    code = lang.strip().lower()
    voice = getattr(cfg, "voice", None)
    voices = getattr(voice, "voices", None) or {}
    if isinstance(voices, dict) and code in voices:
        return str(voices[code])
    provider = str(getattr(voice, "provider", "edge_tts"))
    configured = str(getattr(voice, "voice_id", "Rachel"))
    if provider == "elevenlabs":
        return configured
    prefix = code.split("-")[0]
    return _LANGUAGE_EDGE_VOICES.get(prefix, configured)


def iso_639_2(lang: str) -> str:
    """Return the 3-letter language tag used by ffmpeg subtitle metadata."""
    code = lang.strip().lower()
    return _ISO_639_2.get(code, code[:3] or "und")


# ---------------------------------------------------------------------------
# Translation
# ---------------------------------------------------------------------------


def translation_cache_path(cache_dir: Path, plan: VideoPlan, lang: str) -> Path:
    return cache_dir / f"narration_{lang}.json"


def _translation_key(plan: VideoPlan) -> str:
    payload = "|".join(f"{s.index}:{s.narration}" for s in plan.scenes)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def apply_translations(plan: VideoPlan, texts: dict[int, str]) -> VideoPlan:
    """Return a copy of `plan` with translated scene narration."""
    new_plan = plan.model_copy(deep=True)
    for scene in new_plan.scenes:
        translated = texts.get(scene.index)
        if translated and translated.strip():
            scene.narration = translated
    return new_plan


def load_or_translate_narration(
    plan: VideoPlan,
    lang: str,
    llm_client: object,
    cache_dir: Path,
) -> dict[int, str]:
    """Return scene-index → translated narration, using a cache."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = translation_cache_path(cache_dir, plan, lang)
    key = _translation_key(plan)
    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if data.get("key") == key and isinstance(data.get("scenes"), dict):
                return {int(k): str(v) for k, v in data["scenes"].items()}
        except (OSError, json.JSONDecodeError, ValueError):
            logger.warning("Ignoring unreadable translation cache: %s", cache_path)

    texts = translate_narration(plan, lang, llm_client)
    cache_path.write_text(
        json.dumps(
            {"key": key, "scenes": {str(k): v for k, v in texts.items()}},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return texts


def translate_narration(
    plan: VideoPlan,
    lang: str,
    llm_client: object,
) -> dict[int, str]:
    """Translate each scene narration to `lang` with the LLM."""
    joined = "\n---\n".join(scene.narration for scene in plan.scenes)
    raw = llm_client.complete(  # type: ignore[attr-defined]
        system=(
            "You translate video narration. Keep brand names, product names, and "
            "technical terms untranslated. Keep the meaning and a natural spoken "
            "style. Keep the separator '---' between scenes. "
            "Return ONLY the translated narrations separated by ---."
        ),
        user=f"Translate these scene narrations to {lang}.\n\n" + joined,
        max_tokens=4096,
    )
    parts = [part.strip() for part in raw.strip().split("\n---\n")]
    if len(parts) != len(plan.scenes):
        logger.warning(
            "Translation for %s returned %d scenes, expected %d; missing scenes keep English.",
            lang,
            len(parts),
            len(plan.scenes),
        )
    result: dict[int, str] = {}
    for scene, translated in zip(plan.scenes, parts, strict=False):
        if translated:
            result[scene.index] = translated
    return result


# ---------------------------------------------------------------------------
# Audio timing
# ---------------------------------------------------------------------------


def fit_tempo(translated_secs: float, target_secs: float) -> float:
    """Tempo factor that fits translated speech into the scene window."""
    if translated_secs <= 0 or target_secs <= 0:
        return 1.0
    factor = translated_secs / target_secs
    return max(_MIN_TEMPO, min(_MAX_TEMPO, factor))


def build_dub_filter(segments: list[tuple[float, float]]) -> str:
    """Build the ffmpeg filter that fits each scene audio into its window.

    Each segment is `(target_duration_secs, tempo_factor)`. Input i is the
    translated audio for scene i. Segments are padded or trimmed to the exact
    scene window, then concatenated in scene order.
    """
    parts: list[str] = []
    labels: list[str] = []
    for i, (duration, tempo) in enumerate(segments):
        dur = max(0.01, float(duration))
        filters: list[str] = []
        if abs(tempo - 1.0) > 0.001:
            filters.append(f"atempo={tempo:.3f}")
        filters.append(f"apad=whole_dur={dur:.3f}")
        filters.append(f"atrim=start=0:duration={dur:.3f}")
        filters.append("asetpts=PTS-STARTPTS")
        parts.append(f"[{i}:a]{','.join(filters)}[a{i}]")
        labels.append(f"[a{i}]")
    if len(labels) == 1:
        parts.append(f"{labels[0]}anull[aout]")
    else:
        parts.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[aout]")
    return ";".join(parts)


def assemble_dub_audio(
    translated: list[SceneAudio],
    original: list[SceneAudio],
    output_path: Path,
) -> Path:
    """Join translated scene audio into one track on the original timeline."""
    targets = {a.scene_index: a.duration_secs for a in original}
    ordered = sorted(translated, key=lambda a: a.scene_index)
    if not ordered:
        raise RuntimeError("No translated scene audio to assemble")

    segments: list[tuple[float, float]] = []
    cmd: list[str] = ["ffmpeg", "-y"]
    for audio in ordered:
        target = targets.get(audio.scene_index, audio.duration_secs) or audio.duration_secs
        segments.append((target, fit_tempo(audio.duration_secs, target)))
        cmd += ["-i", str(audio.audio_path)]

    filter_complex = build_dub_filter(segments)
    cmd += [
        "-filter_complex",
        filter_complex,
        "-map",
        "[aout]",
        "-ar",
        "44100",
        "-ac",
        "2",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not output_path.exists():
        raise RuntimeError(f"Dub audio assembly failed: {result.stderr[-300:]}")
    logger.info("Assembled dub audio: %s", output_path)
    return output_path


# ---------------------------------------------------------------------------
# Video dubbing
# ---------------------------------------------------------------------------


def bilingual_output_paths(output_dir: Path, lang: str) -> dict[str, Path]:
    """Paths of the captioned and subtitled dubbed videos for `lang`."""
    return {
        "captioned": output_dir / f"video_{lang}_captioned.mp4",
        "subtitled": output_dir / f"video_{lang}_subtitled.mp4",
    }


def dub_video(
    video_in: Path,
    audio_track: Path,
    video_out: Path,
) -> bool:
    """Replace the audio of `video_in` with `audio_track` (video is copied)."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_in),
        "-i",
        str(audio_track),
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        str(video_out),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not video_out.exists():
        logger.warning("Dub mux failed: %s", result.stderr[-300:])
        return False
    logger.info("Dubbed video: %s", video_out)
    return True


def embed_srt_language(
    video_path: Path,
    srt_path: Path,
    output_path: Path,
    lang: str,
) -> bool:
    """Embed `srt_path` as a soft subtitle track tagged with `lang`."""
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
        f"language={iso_639_2(lang)}",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.warning("SRT embedding failed for %s: %s", lang, result.stderr[:200])
        return False
    logger.info("Subtitled video: %s", output_path)
    return True
