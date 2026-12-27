# deck-to-film

> Turn a PowerPoint deck + website repo into a polished ~8-minute narrated explainer video with 3D animated scenes, a **live demo** of the actual website running, and professional captions.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://python.org)
[![Node 20+](https://img.shields.io/badge/node-20+-green.svg)](https://nodejs.org)

## What it produces

| File | Description |
|------|-------------|
| `out/video_captioned.mp4` | Final 1920×1080 30fps H.264/AAC video with burned-in captions |
| `out/video_clean.mp4` | Same video without captions (for re-captioning or localization) |
| `out/video_subtitled.mp4` | Same as captioned but with SRT embedded as a soft subtitle track |
| `out/captions_en.srt` / `.vtt` | English captions (one file per language configured) |
| `out/contact_sheet.jpg` | One frame per 30 seconds for quick review |
| `out/qa_report.txt` | Short pass/fail list from the QA stage |
| `out/poster.png` | Poster frame from the title scene |
| `out/thumbnails/thumb_01..04.png` | Four frames for quick sharing |
| `out/social_60s.mp4`, `out/social_15s.mp4` | Short cut-downs with captions (configurable) |
| `out/video_hi_captioned.mp4` | Dubbed video per `voice.languages` with translated captions |
| `out/video_hi_subtitled.mp4` | Dubbed video with translated captions as a soft track |
| `out/script.md` | Full narration script |
| `build/plan.json` | Editable scene plan — re-render without new LLM calls |
| `build/demo/` | Raw demo recordings + demo script JSON |

## Quick start

### Prerequisites

| Tool | Install |
|------|---------|
| Python 3.11+ | [python.org](https://python.org) |
| Node.js 20+ | [nodejs.org](https://nodejs.org) |
| ffmpeg | `brew install ffmpeg` / `apt install ffmpeg` |
| LibreOffice | `brew install libreoffice` / `apt install libreoffice` |
| poppler | `brew install poppler` / `apt install poppler-utils` |
| git | pre-installed on most systems |

### Install

```bash
git clone https://github.com/Akshit99999/deck-to-film
cd deck-to-film

# Python package
pip install -e ".[dev]"

# Playwright browser (for demo capture)
playwright install chromium --with-deps

# Remotion dependencies
cd remotion && npm install && cd ..
```

### Set API keys

```bash
export GEMINI_API_KEY=...                  # Required — scene planning
export ANTHROPIC_API_KEY=sk-ant-...        # Optional — caption translation
export ELEVENLABS_API_KEY=...              # Optional — falls back to Edge TTS (free)
```

Run `videogen doctor` to check tools, keys, and assets before a build.

### Configure

```bash
cp config.example.yaml videogen.yaml
# Edit videogen.yaml — set input.pptx and input.repo at minimum
```

### Run

```bash
# Full pipeline
videogen build

# Dry run (prints cost estimate, no API calls)
videogen build --dry-run

# Individual stages
videogen plan      # PPTX + repo → build/plan.json
videogen demo      # Capture live demo footage
videogen voice     # Generate narration audio
videogen captions  # Generate SRT/VTT captions
videogen render    # Render final video
videogen bilingual # Translated voice track + dubbed videos
videogen preview   # Quick low-res (1280×720) preview
```

---

## Configuration reference

See `config.example.yaml` for all options. Key fields:

```yaml
input:
  pptx: ./deck/my_product.pptx     # Required
  repo: https://github.com/you/app  # Required — URL or local path
  live_url: https://myapp.com       # Optional — skip local build
  brand_colors: ["#6366f1"]         # Optional — detected from deck/repo if omitted
  target_length_secs: 480           # Default: 8 minutes
  demo_credentials:                 # Optional — for login-protected demos
    username: demo@example.com
    password: demo1234

voice:
  provider: auto         # auto | elevenlabs | edge_tts
  voice_id: Rachel       # ElevenLabs: voice name; Edge TTS: see below
  speed: 1.0             # Global narration speed (0.5-2.0)
  languages: [hi, es]    # Optional — extra languages for a translated voice track
  voices:                # Optional — per-language voice; defaults per language
    hi: hi-IN-SwaraNeural

captions:
  languages: [en]        # Primary is burned in; others get SRT/VTT only
  word_highlight: true   # Highlight spoken word in accent color

brand:                   # One block for brand identity
  colors: ["#6366f1"]
  font_heading: Inter
  font_body: Inter
  logo: ./assets/logo.png
  watermark: ./assets/mark.png
  watermark_opacity: 0.35

music:
  path: ./assets/music.mp3   # Mixed under narration, ducked with ffmpeg
  volume: 0.25

llm:
  provider: auto         # auto | gemini | anthropic
  model: gemini-2.5-flash

render:
  export_thumbnails: true
  social_cutdowns: [60, 15]
```

### Video type presets

`--video-type` (or `input.video_type`) picks defaults for length, tone,
pacing, caption size, and planner structure. Values you set yourself win.

| Preset | Length | Tone |
|--------|--------|------|
| `explainer` | 480s | engaging |
| `investor_pitch` | 150s | authoritative |
| `hackathon_demo` | 180s | exciting |
| `marketing_trailer` | 60s | cinematic |
| `technical_walkthrough` | 360s | professional |

### Pacing and voice controls

Set `pacing.scene_min_secs`, `pacing.scene_max_secs`, and
`pacing.total_tolerance_secs` to control scene length and total length QA.
Scenes can also set `voice_speed` (0.5-2.0) and `voice_pause_ms` in
`build/plan.json` for per-scene delivery.

### Edge TTS voice names

If ElevenLabs is unavailable, Edge TTS is used automatically. Available voices:

| Friendly name | Edge TTS voice |
|--------------|----------------|
| Rachel | en-US-AriaNeural |
| Josh | en-US-GuyNeural |
| Bella | en-US-JennyNeural |
| Adam | en-US-DavisNeural |

---

## Hand-editing the demo script

After running `videogen plan`, open `build/plan.json`. Find `demo_flows[*].steps`:

```json
{
  "action": "click",
  "target": "role=button[name='Sign in']",
  "value": null,
  "narration_cue": "Let's sign in to the dashboard.",
  "wait_after_ms": 800
}
```

**Action types:**

| Action | `target` | `value` |
|--------|----------|---------|
| `goto` | URL path `/dashboard` | — |
| `click` | `role=button[name='X']` or CSS `#id` | — |
| `type` | `role=textbox[name='Email']` | Text to type |
| `scroll` | `body` or any selector | Pixels e.g. `"300"` |
| `hover` | any selector | — |
| `wait` | any string (ignored) | Milliseconds e.g. `"1000"` |
| `press` | Key name e.g. `"Enter"` | — |

After editing, run `videogen demo` to re-record, then `videogen render`.

Demo recordings use the narration cue length to set step hold times. The capture
sidecar records the viewport size, step boxes, and cursor points. Remotion then
plays each clip once at a fitted speed, draws the cursor and click ripple, zooms
smoothly into each step, and shows the step label and progress dots.

Capture checks every click, field, and hover target first. When the exact target
is missing, it tries a few fallback selectors and records a warning. It also flags
steps that land on an empty page. Warnings show in the terminal after capture and
in `out/qa_report.txt`.

When caption word timings are available, the renderer retimes each demo clip so
actions happen when the narrator speaks their cue.

**Feature coverage:** the repo analyzer lists every page route and its visible
UI labels (headings, buttons, field placeholders). The planner must cover every
static user-facing route with real demo steps. Each step's cue and each demo
scene's narration must explain the feature with one concrete example. If a
route is still missing after planning, a coverage repair pass adds it. Give the
demo enough room: raise `input.target_length_secs` when the app has many pages.

---

## Hand-editing captions

Edit `out/captions_en.srt` directly:

```srt
1
00:00:02,100 --> 00:00:05,800
Welcome to Launchpad —
the fastest way to ship.

2
00:00:05,900 --> 00:00:09,200
Today I'll show you how to go
from zero to deployed in minutes.
```

Then re-run `videogen render` — the renderer reads the SRT from `out/` directly.

To regenerate captions from scratch: `videogen captions`.

---

## Multi-language captions

Add languages to `config.yaml`:

```yaml
captions:
  languages: [en, hi, pa]
```

- Translation uses the configured LLM (Gemini or Anthropic)
- Brand names and technical terms are preserved untranslated
- Fonts: Noto Sans Devanagari (Hindi), Noto Sans Gurmukhi (Punjabi) — included in the Docker image
- Voice-over stays in English unless you configure a translated voice

---

## Bilingual voice-over

Set `voice.languages` to get a translated voice track from the same script:

```yaml
voice:
  languages: [hi, es]
  voices:
    hi: hi-IN-SwaraNeural
    es: es-ES-ElviraNeural
```

For each language the pipeline:

1. Translates each scene narration with the configured LLM (cached in `build/translations/`).
2. Generates scene audio in `out/voice/<lang>/` with the language voice. A voice is reused from `voices`, else a language default is used for Edge TTS.
3. Fits each scene audio to the original scene length (tempo is clipped to 0.75–1.35) so speech aligns with the visuals.
4. Replaces the audio track of `out/video_clean.mp4` and burns `out/captions_<lang>.srt`.

Outputs: `out/video_<lang>_captioned.mp4` and `out/video_<lang>_subtitled.mp4`.
The translated captions are also written to `out/captions_<lang>.srt` and `.vtt`.
Run `videogen bilingual` to rebuild only this stage from an existing render.

## AI presenter

Turn on an animated presenter that talks with the narration:

```yaml
avatar:
  enabled: true
  style: presenter        # presenter | bot
  position: bottom-right  # bottom-right | bottom-left | top-right
  name: AI Presenter
  show_in_demo: true
  size: 230
```

The host is drawn in Remotion, so it needs no API key and renders the same
every time. The mouth and waveform bars follow the real narration loudness
(from the scene audio). The brows and head motion add small natural pauses.
Captions narrow slightly so they
never sit under the avatar. Set `show_in_demo: false` to hide the host during
live demo scenes.

## Branding customization

Use the `brand:` block:

1. **Colors** — `brand.colors` sets the accent palette. `input.brand_colors` still works.
2. **Fonts** — `brand.font_heading` and `brand.font_body` override the planner fonts.
3. **Logo** — `brand.logo` (or `input.logo`) appears in the title and outro scenes.
4. **Watermark** — `brand.watermark` shows in the top-right of every frame.
5. **Captions style** — edit `/remotion/src/components/CaptionOverlay.tsx` for full control over font, size, position, and animation.

---

## Docker

```bash
# Build
docker build -t videogen:latest .

# Run full pipeline
docker run --rm \
  -e GEMINI_API_KEY=$GEMINI_API_KEY \
  -e ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY \
  -e ELEVENLABS_API_KEY=$ELEVENLABS_API_KEY \
  -v $(pwd)/workspace:/workspace \
  videogen:latest build --config /workspace/videogen.yaml

# Or use docker compose
docker compose run --rm videogen build --config /workspace/videogen.yaml
```

---

## Troubleshooting

**`libreoffice: command not found`**
Install LibreOffice: `brew install libreoffice` (macOS) or `apt install libreoffice` (Ubuntu).

**`pdftoppm: command not found`**
Install poppler: `brew install poppler` or `apt install poppler-utils`.

**Site won't start locally**
Set `input.live_url` in config to use a running instance. Or provide `input.demo_credentials` if login is required.

**ElevenLabs quota exceeded**
The pipeline falls back to Edge TTS automatically. Set `voice.provider: edge_tts` explicitly to skip ElevenLabs entirely.

**Whisper is slow**
Change `captions.whisper_model: tiny` for ~4× speed at slightly lower accuracy. The force-alignment step corrects product name spellings regardless.

**`playwright install` fails**
Run `playwright install chromium --with-deps` to install system dependencies, or use the Docker image which has everything pre-installed.

**Plan looks wrong**
Edit `build/plan.json` directly and run `videogen render` — no API call needed. The critic pass can be re-run manually by deleting `build/plan_meta.json` and re-running `videogen plan`.

---

## Architecture

```
videogen/          Python orchestrator
├── ingest/        PPTX parse + repo clone/analyze
├── demo/          Site runner + Playwright capture
├── planner.py     LLM → scene plan + demo script
├── llm.py         Gemini / Anthropic adapter
├── presets.py     Video type presets
├── doctor.py      Setup checks for tools, keys, and assets
├── voice.py       ElevenLabs / Edge TTS + speed/pause
├── captions.py    Whisper + force-align → SRT/VTT
├── caption_burn.py ffmpeg ASS caption burn
├── audio_mix.py   Music ducking (sidechaincompress)
├── bilingual.py   Translated narration + dubbed videos
├── social.py      Short social cut-downs
├── renderer.py    Scene-cached Remotion orchestration
├── qa.py          Duration + audio + caption QA
└── pipeline.py    Stage runner

remotion/          Remotion + Three.js video renderer
├── src/scenes/    TitleScene, BulletsScene, StatScene,
│                  SlideShowcaseScene, LiveDemoScene,
│                  ArchitectureScene, OutroScene
└── src/components/ CaptionOverlay, DeviceFrame, AvatarPresenter
```

---

## Known limitations

1. **Remotion render requires a display** — in headless CI, set `DISPLAY=:0` or use `xvfb-run`. The Docker image handles this automatically.
2. **Mobile responsive demo** — when the plan sets `has_responsive_mobile`, the pipeline records a 390×844 mobile pass and uses the phone frame. A flow with no mobile capture falls back to the laptop frame.
3. **Caption burn-in** — captions are burned with ffmpeg when the build has libass (`subtitles` filter); otherwise the pipeline renders captioned Remotion chunks. Word highlighting works in both paths.
4. **Music ducking** — background music uses ffmpeg `sidechaincompress` under narration. The music is mixed into the final outputs after scene chunks render.
5. **Long repos** — repos with >80 relevant source files are truncated for the LLM context window. This is intentional; the planner reads enough to understand structure and flows.

---

## Top 3 next improvements

1. **Web UI** — upload a deck and repo URL, preview, and download from a browser.
2. **Remotion Lambda rendering** for faster cloud renders.
3. **Translated on-screen text** — translate scene headings and bullets, not only narration and captions.
