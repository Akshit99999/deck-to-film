"""Setup checks for `videogen doctor`.

Checks required tools, API keys, and project assets. Prints one table row
per check with a fix hint for failures.
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.table import Table

from videogen.config import Settings

console = Console()

_BINARY_HINTS = {
    "ffmpeg": "brew install ffmpeg  or  apt install ffmpeg",
    "ffprobe": "Comes with ffmpeg",
    "node": "Install from https://nodejs.org",
    "npm": "Comes with Node.js",
    "libreoffice": "brew install libreoffice  or  apt install libreoffice",
    "pdftoppm": "brew install poppler  or  apt install poppler-utils",
    "git": "brew install git  or  apt install git",
}


@dataclass
class Check:
    name: str
    ok: bool
    required: bool
    detail: str
    fix: str = ""


def _has_binary(name: str) -> bool:
    if name == "libreoffice":
        return (
            shutil.which("libreoffice") is not None
            or shutil.which("soffice") is not None
            or Path("/Applications/LibreOffice.app/Contents/MacOS/soffice").exists()
        )
    return shutil.which(name) is not None


def _has_playwright_chromium() -> bool:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    cache_dirs = [
        Path.home() / "Library" / "Caches" / "ms-playwright",
        Path.home() / ".cache" / "ms-playwright",
    ]
    return any(d.exists() and any(d.glob("chromium-*")) for d in cache_dirs)


def collect_checks(cfg: Settings, config_error: str | None = None) -> list[Check]:
    """Return all setup checks in display order."""
    checks: list[Check] = []

    # Python version
    py_ok = sys.version_info >= (3, 11)
    checks.append(
        Check(
            "Python >= 3.11",
            py_ok,
            True,
            f"Python {sys.version.split()[0]}",
            "" if py_ok else "Install Python 3.11 or newer",
        )
    )

    # System binaries
    for name, hint in _BINARY_HINTS.items():
        ok = _has_binary(name)
        checks.append(Check(name, ok, True, "found" if ok else "not found", "" if ok else hint))

    # Remotion dependencies
    remotion_dir = Path(__file__).parent.parent / "remotion"
    remotion_ok = (remotion_dir / "node_modules").exists()
    checks.append(
        Check(
            "Remotion dependencies",
            remotion_ok,
            True,
            "installed" if remotion_ok else "remotion/node_modules missing",
            "" if remotion_ok else "cd remotion && npm install",
        )
    )

    # Playwright browser
    pw_ok = _has_playwright_chromium()
    checks.append(
        Check(
            "Playwright Chromium",
            pw_ok,
            True,
            "installed" if pw_ok else "browser not found",
            "" if pw_ok else "playwright install chromium",
        )
    )

    # Config file
    if config_error:
        checks.append(
            Check("Config", False, True, config_error, "Fix the config file, then run again")
        )
    elif cfg.input is None:
        checks.append(
            Check(
                "Config",
                False,
                True,
                "no input section",
                "cp config.example.yaml videogen.yaml and edit it",
            )
        )
    else:
        checks.append(
            Check("Config", True, True, f"deck: {cfg.input.pptx.name}")
        )

    # API keys
    llm_key = bool(cfg.gemini_api_key or cfg.anthropic_api_key)
    checks.append(
        Check(
            "LLM API key",
            llm_key,
            True,
            "set" if llm_key else "missing",
            "" if llm_key else "export GEMINI_API_KEY=...",
        )
    )
    el_key = bool(cfg.elevenlabs_api_key)
    checks.append(
        Check(
            "ElevenLabs key (optional)",
            el_key,
            False,
            "set" if el_key else "not set — Edge TTS fallback is used",
        )
    )

    return checks


def run_doctor(cfg: Settings, config_error: str | None = None) -> bool:
    """Print the setup report. Return True when all required checks pass."""
    checks = collect_checks(cfg, config_error=config_error)

    table = Table(title="videogen doctor", show_lines=True)
    table.add_column("Check", style="bold")
    table.add_column("Status", justify="center")
    table.add_column("Detail")
    table.add_column("Fix")

    for check in checks:
        if check.ok:
            status = "[green]ok[/green]"
        elif check.required:
            status = "[red]missing[/red]"
        else:
            status = "[yellow]optional[/yellow]"
        table.add_row(check.name, status, check.detail, check.fix)

    console.print(table)

    failed = [c for c in checks if c.required and not c.ok]
    if failed:
        console.print(
            f"[bold red]{len(failed)} required check(s) failed.[/bold red] "
            "Fix the items above, then run `videogen doctor` again."
        )
        return False
    console.print("[bold green]All required checks passed.[/bold green]")
    return True
