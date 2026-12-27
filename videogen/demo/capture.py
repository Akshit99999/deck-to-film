"""Demo capture — record live website flows using Playwright.

Features:
  - 1920×1080, deviceScaleFactor 2
  - Clean browser profile (no extensions, bookmarks, banners)
  - Smooth animated cursor with click ripple
  - Eased mouse movement (cubic bezier)
  - Human-like typing delays
  - Smooth scroll
  - Action bounding-box JSON sidecar for renderer auto-zoom
  - Sensitive data masking
  - Speed-ramp through slow moments
  - Flaky step retry
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator

from playwright.async_api import (
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)
from rich.console import Console

from videogen.planner import DemoFlow, DemoStep

logger = logging.getLogger(__name__)
console = Console()

# ---------------------------------------------------------------------------
# Cursor tracking script
# ---------------------------------------------------------------------------
# The visible cursor and click ripple are drawn in Remotion from the action
# sidecar. This keeps them crisp at any zoom and removes duplication. The page
# only tracks pointer coordinates so smooth movement still happens on screen
# before a click fires.

_CURSOR_JS = """
(function() {
  window.__vgX = window.__vgX || window.innerWidth / 2;
  window.__vgY = window.__vgY || window.innerHeight / 2;
  window.__vgMoveCursor = function(x, y) {
    window.__vgX = x;
    window.__vgY = y;
  };
  window.__vgClick = function(x, y) {
    window.__vgX = x;
    window.__vgY = y;
  };
})();
"""

_CAPTURE_VERSION = "v3"


def _capture_geometry(
    mobile: bool, width: int | None = None, height: int | None = None
) -> tuple[dict[str, int], dict[str, int]]:
    """Return (viewport, recorded video size) for the capture mode."""
    if mobile:
        return {"width": 390, "height": 844}, {"width": 780, "height": 1688}
    w = int(width or 1920)
    h = int(height or 1080)
    return {"width": w, "height": h}, {"width": w, "height": h}


def step_hold_secs(step: DemoStep) -> float:
    """How long to hold on screen after a step.

    Holds are tied to the narration cue length (about 0.38 s per word) so the
    clip lasts roughly as long as the narration. A minimum dwell keeps clicks
    readable and lets the page paint.
    """
    words = len([w for w in re.split(r"\s+", step.narration_cue or "") if w])
    hold = max(step.wait_after_ms / 1000.0, words * 0.38)
    minimum = 0.9 if step.action == "goto" else 1.1
    if step.action in {"wait", "screenshot"}:
        minimum = 0.0
    return min(9.0, max(hold, minimum))

# ---------------------------------------------------------------------------
# Bounding box sidecar
# ---------------------------------------------------------------------------


@dataclass
class ActionEvent:
    """Records when and where a user action happened, for renderer zoom."""

    timestamp_ms: float
    action: str
    x: float
    y: float
    width: float
    height: float
    narration_cue: str
    cursor_x: float = 0.0
    cursor_y: float = 0.0
    page_text_chars: int | None = None


@dataclass
class FlowCapture:
    """Result of capturing one demo flow."""

    flow_name: str
    video_path: Path
    actions: list[ActionEvent] = field(default_factory=list)
    duration_ms: float = 0.0
    screenshot_on_failure: Path | None = None
    viewport_width: int = 1920
    viewport_height: int = 1080
    record_width: int = 1920
    record_height: int = 1080
    mobile: bool = False
    warnings: list[str] = field(default_factory=list)

    def sidecar_path(self) -> Path:
        return self.video_path.with_suffix(".json")

    def write_sidecar(self) -> None:
        data = {
            "flow_name": self.flow_name,
            "duration_ms": self.duration_ms,
            "viewport": {
                "width": self.viewport_width,
                "height": self.viewport_height,
            },
            "record_size": {
                "width": self.record_width,
                "height": self.record_height,
            },
            "mobile": self.mobile,
            "warnings": self.warnings,
            "actions": [
                {
                    "timestamp_ms": a.timestamp_ms,
                    "action": a.action,
                    "x": a.x, "y": a.y,
                    "width": a.width, "height": a.height,
                    "cursor_x": a.cursor_x,
                    "cursor_y": a.cursor_y,
                    "narration_cue": a.narration_cue,
                    "page_text_chars": a.page_text_chars,
                }
                for a in self.actions
            ],
        }
        self.sidecar_path().write_text(json.dumps(data, indent=2))


# ---------------------------------------------------------------------------
# Capture engine
# ---------------------------------------------------------------------------


class DemoCapture:
    """Records Playwright browser flows."""

    def __init__(
        self,
        output_dir: Path,
        mask_sensitive: bool = True,
        mobile: bool = False,
        width: int | None = None,
        height: int | None = None,
    ) -> None:
        self.output_dir = output_dir
        self.mask_sensitive = mask_sensitive
        self.mobile = mobile
        self.width = width
        self.height = height
        output_dir.mkdir(parents=True, exist_ok=True)

    def _geometry(self) -> tuple[dict[str, int], dict[str, int]]:
        return _capture_geometry(self.mobile, self.width, self.height)

    def capture_flow_sync(self, flow: DemoFlow, base_url: str) -> FlowCapture:
        """Synchronous wrapper around the async capture."""
        return asyncio.run(self.capture_flow(flow, base_url))

    async def capture_flow(self, flow: DemoFlow, base_url: str) -> FlowCapture:
        """Record one demo flow. Returns FlowCapture with video path."""
        viewport, record_size = self._geometry()
        cache_key = _flow_cache_key(
            flow,
            base_url,
            mobile=self.mobile,
            width=viewport["width"],
            height=viewport["height"],
        )
        suffix = "_mobile" if self.mobile else ""
        video_path = self.output_dir / f"{flow.name}{suffix}_{cache_key}.webm"
        if video_path.exists():
            logger.info("Demo cache hit: %s", video_path)
            sidecar = video_path.with_suffix(".json")
            capture = FlowCapture(
                flow_name=flow.name,
                video_path=video_path,
                viewport_width=viewport["width"],
                viewport_height=viewport["height"],
                record_width=record_size["width"],
                record_height=record_size["height"],
                mobile=self.mobile,
            )
            if sidecar.exists():
                data = json.loads(sidecar.read_text())
                capture.duration_ms = data.get("duration_ms", 0)
                capture.warnings = list(data.get("warnings", []))
                for item in data.get("actions", []):
                    capture.actions.append(
                        ActionEvent(
                            timestamp_ms=item.get("timestamp_ms", 0),
                            action=item.get("action", ""),
                            x=item.get("x", 0),
                            y=item.get("y", 0),
                            width=item.get("width", 0),
                            height=item.get("height", 0),
                            narration_cue=item.get("narration_cue", ""),
                            cursor_x=item.get("cursor_x", 0),
                            cursor_y=item.get("cursor_y", 0),
                            page_text_chars=item.get("page_text_chars"),
                        )
                    )
            return capture

        logger.info("Capturing flow '%s' at %s", flow.name, base_url)
        viewport, record_size = self._geometry()
        capture = FlowCapture(
            flow_name=flow.name,
            video_path=video_path,
            viewport_width=viewport["width"],
            viewport_height=viewport["height"],
            record_width=record_size["width"],
            record_height=record_size["height"],
            mobile=self.mobile,
        )

        async with async_playwright() as pw:
            async with _clean_browser(
                pw,
                video_path.parent,
                mobile=self.mobile,
                width=self.width,
                height=self.height,
            ) as (context, _):
                # Playwright starts recording when the page is created, so this
                # timestamp matches the video start. Actions are relative to it.
                start_ms = time.time() * 1000
                page = await context.new_page()
                start_url = base_url.rstrip("/") + flow.start_url
                try:
                    await page.goto(start_url, wait_until="networkidle", timeout=20000)
                except Exception:
                    await page.goto(start_url, timeout=20000)
                await _inject_cursor(page)

                for attempt in range(3):
                    try:
                        await self._execute_flow(page, flow, base_url, capture, start_ms)
                        break
                    except Exception as e:
                        if attempt == 2:
                            # Step didn't match selector — preserve video recorded so far
                            fail_png = self.output_dir / f"{flow.name}_failure.png"
                            try:
                                await page.screenshot(path=str(fail_png))
                                capture.screenshot_on_failure = fail_png
                            except Exception:
                                pass
                            logger.warning("Flow '%s' step selector timed out (%s). Preserving captured video.", flow.name, e)
                            break
                        logger.warning("Flow '%s' attempt %d failed: %s. Retrying...", flow.name, attempt + 1, e)
                        try:
                            await page.goto(start_url, wait_until="networkidle", timeout=15000)
                        except Exception:
                            await page.goto(start_url, timeout=15000)
                        await _inject_cursor(page)

                capture.duration_ms = time.time() * 1000 - start_ms

        # Rename the video from playwright's temp name
        recordings = list(video_path.parent.glob("*.webm"))
        if recordings:
            latest = max(recordings, key=lambda p: p.stat().st_mtime)
            if latest != video_path:
                latest.rename(video_path)

        capture.write_sidecar()
        logger.info("Flow '%s' captured: %.1fs", flow.name, capture.duration_ms / 1000)
        return capture

    async def _execute_flow(
        self,
        page: Page,
        flow: DemoFlow,
        base_url: str,
        capture: FlowCapture,
        start_ms: float,
    ) -> None:
        """Execute each step of a flow on the page."""
        cursor_x = capture.viewport_width / 2
        cursor_y = capture.viewport_height / 2
        for index, step in enumerate(flow.steps, start=1):
            t_ms = time.time() * 1000 - start_ms
            bbox = await self._execute_step(
                page, step, base_url, warnings=capture.warnings, step_number=index
            )
            if step.action not in {"wait", "screenshot"}:
                if bbox:
                    cursor_x = bbox["x"] + bbox["width"] / 2
                    cursor_y = bbox["y"] + bbox["height"] / 2
                text_chars = await _page_text_chars(page)
                if text_chars is not None and text_chars < 20:
                    capture.warnings.append(
                        f"step {index} ({step.action} {step.target or ''}): "
                        f"page looks empty ({text_chars} text chars)"
                    )
                capture.actions.append(
                    ActionEvent(
                        timestamp_ms=t_ms,
                        action=step.action,
                        x=bbox["x"] if bbox else 0.0,
                        y=bbox["y"] if bbox else 0.0,
                        width=bbox["width"] if bbox else 0.0,
                        height=bbox["height"] if bbox else 0.0,
                        narration_cue=step.narration_cue,
                        cursor_x=cursor_x,
                        cursor_y=cursor_y,
                        page_text_chars=text_chars,
                    )
                )
            await asyncio.sleep(step_hold_secs(step))
            # Let the page paint and network settle after actions that navigate.
            if step.action in {"click", "goto", "press"}:
                try:
                    await page.wait_for_load_state("networkidle", timeout=3000)
                except Exception:
                    pass

    async def _execute_step(
        self,
        page: Page,
        step: DemoStep,
        base_url: str,
        warnings: list[str] | None = None,
        step_number: int = 0,
    ) -> dict[str, float] | None:
        """Execute one step. Returns bounding box if applicable.

        Targets are checked before use. When the exact target is missing, a
        small set of fallback selectors is tried and a warning is recorded.
        """
        notes = warnings if warnings is not None else []
        label = f"step {step_number} ({step.action} '{step.target or ''}')" if step_number else f"{step.action} '{step.target or ''}'"
        match step.action:
            case "goto":
                url = base_url.rstrip("/") + step.target if step.target.startswith("/") else step.target
                await page.goto(url, wait_until="networkidle", timeout=20000)
                await _inject_cursor(page)
                return None

            case "click":
                locator = await _find_locator(page, step.target, notes, label, timeout_ms=3500)
                if locator is None:
                    message = f"{label}: target not found on page"
                    notes.append(message)
                    logger.error(message)
                    m = re.search(r"href=['\"]([^'\"]+)['\"]", step.target or "")
                    if m:
                        nav_url = base_url.rstrip("/") + m.group(1)
                        notes.append(f"{label}: used link navigation to {m.group(1)} instead")
                        try:
                            await page.goto(nav_url, wait_until="networkidle", timeout=10000)
                            await _inject_cursor(page)
                        except Exception as nav_err:
                            logger.warning("Fallback navigation failed for '%s': %s", m.group(1), nav_err)
                    return None
                bbox = await locator.bounding_box()
                if bbox:
                    cx, cy = bbox["x"] + bbox["width"] / 2, bbox["y"] + bbox["height"] / 2
                    await _move_cursor_smooth(page, cx, cy)
                    await page.evaluate(f"window.__vgClick({cx}, {cy})")
                await locator.click()
                try:
                    await page.wait_for_load_state("networkidle", timeout=6000)
                except Exception:
                    pass
                return bbox

            case "type":
                locator = await _find_locator(page, step.target, notes, label, timeout_ms=8000)
                if locator is None:
                    message = f"{label}: field not found on page"
                    notes.append(message)
                    logger.error(message)
                    return None
                bbox = await locator.bounding_box()
                if bbox:
                    await _move_cursor_smooth(page, bbox["x"] + bbox["width"] / 2, bbox["y"] + bbox["height"] / 2)
                await locator.click()
                # Human-like typing
                for char in (step.value or ""):
                    await page.keyboard.type(char)
                    await asyncio.sleep(random.uniform(0.04, 0.09))
                return bbox

            case "scroll":
                amount = int(step.value or "300")
                await _smooth_scroll(page, amount)
                return None

            case "hover":
                locator = await _find_locator(page, step.target, notes, label, timeout_ms=8000)
                if locator is None:
                    message = f"{label}: hover target not found on page"
                    notes.append(message)
                    logger.error(message)
                    return None
                bbox = await locator.bounding_box()
                if bbox:
                    await _move_cursor_smooth(page, bbox["x"] + bbox["width"] / 2, bbox["y"] + bbox["height"] / 2)
                await locator.hover()
                return bbox

            case "wait":
                ms = int(step.value or "1000")
                await asyncio.sleep(ms / 1000)
                return None

            case "press":
                await page.keyboard.press(step.target)
                return None

            case "screenshot":
                out = self.output_dir / f"screenshot_{int(time.time())}.png"
                await page.screenshot(path=str(out))
                return None

            case _:
                logger.warning("Unknown step action: %s", step.action)
                return None


# ---------------------------------------------------------------------------
# Browser helpers
# ---------------------------------------------------------------------------


@asynccontextmanager
async def _clean_browser(
    pw: Playwright,
    video_dir: Path,
    mobile: bool = False,
    width: int | None = None,
    height: int | None = None,
) -> AsyncGenerator[tuple[BrowserContext, Any], None]:
    """Launch a clean Chromium with no bookmarks, extensions, or banners."""
    viewport, record_size = _capture_geometry(mobile, width, height)
    window_size = f"{viewport['width']},{viewport['height']}"
    browser = await pw.chromium.launch(
        headless=True,
        args=[
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-notifications",
            "--disable-infobars",
            "--disable-translate",
            "--disable-features=TranslateUI",
            f"--window-size={window_size}",
        ],
    )
    context = await browser.new_context(
        viewport=viewport,
        device_scale_factor=2,
        record_video_dir=str(video_dir),
        record_video_size=record_size,
    )

    # Block cookie consent banners via route interception
    await context.route(
        re.compile(r"(cookielaw|cookiebot|onetrust|gdpr-cookie)"),
        lambda route: route.abort(),
    )

    try:
        yield context, browser
    finally:
        await context.close()
        await browser.close()


async def _inject_cursor(page: Page) -> None:
    """Inject animated cursor overlay into the page."""
    try:
        await page.evaluate(_CURSOR_JS)
    except Exception:
        pass  # Page may navigate away


async def _move_cursor_smooth(page: Page, target_x: float, target_y: float) -> None:
    """Move cursor along an eased curve (50 steps)."""
    try:
        curr = await page.evaluate("() => ({x: window.__vgX || 960, y: window.__vgY || 540})")
        sx, sy = curr.get("x", 960), curr.get("y", 540)
    except Exception:
        sx, sy = 960, 540

    steps = 40
    for i in range(1, steps + 1):
        t = i / steps
        # Ease in-out cubic
        t2 = t * t * (3 - 2 * t)
        x = sx + (target_x - sx) * t2
        y = sy + (target_y - sy) * t2
        try:
            await page.evaluate(f"() => {{ window.__vgMoveCursor({x:.1f}, {y:.1f}); window.__vgX={x:.1f}; window.__vgY={y:.1f}; }}")
        except Exception:
            break
        await asyncio.sleep(0.012)


async def _smooth_scroll(page: Page, amount: int) -> None:
    """Scroll smoothly over 30 frames."""
    step = amount / 30
    for _ in range(30):
        await page.evaluate(f"window.scrollBy(0, {step:.1f})")
        await asyncio.sleep(0.016)


async def _page_text_chars(page: Page) -> int | None:
    """Return the number of visible text characters on the page."""
    try:
        return int(await page.evaluate(
            "() => (document.body ? document.body.innerText.trim().length : 0)"
        ))
    except Exception:
        return None


def _candidate_targets(target: str) -> list[str]:
    """Return the target first, then a few sensible fallback selectors."""
    target = (target or "").strip()
    if not target:
        return []
    candidates = [target]
    m = re.match(r"role=(\w+)(?:\[name=['\"](.+?)['\"]\])?", target)
    if m:
        role, name = m.group(1), m.group(2)
        if name:
            candidates += [
                f"role={role}[name='{name}' i]",
                f"text={name}",
                f"label={name}",
                f"placeholder={name}",
                f"[aria-label='{name}']",
            ]
    elif target.startswith("text="):
        text = target[5:]
        candidates += [f"role=button[name='{text}']", f"role=link[name='{text}']"]
    elif target.startswith("placeholder="):
        text = target[12:]
        candidates += [f"[placeholder='{text}']", f"[aria-label='{text}']"]
    elif target.startswith("label="):
        text = target[6:]
        candidates += [f"[aria-label='{text}']", f"text={text}"]
    seen: set[str] = set()
    result: list[str] = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


async def _find_locator(
    page: Page,
    target: str,
    warnings: list[str],
    label: str,
    timeout_ms: int = 3000,
):  # type: ignore[no-untyped-def]
    """Find the first visible locator for a target, trying fallbacks.

    Returns the locator, or None when no candidate is visible.
    """
    candidates = _candidate_targets(target)
    for index, candidate in enumerate(candidates):
        locator = _resolve_locator(page, candidate).first
        wait_ms = timeout_ms if index == 0 else max(600, timeout_ms // 3)
        try:
            await locator.wait_for(state="visible", timeout=wait_ms)
        except Exception:
            continue
        if candidate != target:
            message = f"{label}: target not found; used fallback '{candidate}'"
            warnings.append(message)
            logger.warning(message)
        return locator
    return None


def _resolve_locator(page: Page, target: str):  # type: ignore[no-untyped-def]
    """Convert a target string to a Playwright locator.

    Supports:
      - role=button[name='...']
      - text=...
      - #id
      - .class
      - [aria-label='...']
      - raw CSS selectors
    """
    if target.startswith("role="):
        # e.g. role=button[name='Sign in']
        m = re.match(r"role=(\w+)(?:\[name=['\"](.+?)['\"]\])?", target)
        if m:
            role = m.group(1)
            name = m.group(2)
            if name:
                return page.get_by_role(role, name=name)  # type: ignore[arg-type]
            return page.get_by_role(role)  # type: ignore[arg-type]
    if target.startswith("text="):
        return page.get_by_text(target[5:])
    if target.startswith("label="):
        return page.get_by_label(target[6:])
    if target.startswith("placeholder="):
        return page.get_by_placeholder(target[12:])
    # CSS / XPath fallback
    return page.locator(target)


def _flow_cache_key(
    flow: DemoFlow,
    base_url: str,
    mobile: bool = False,
    width: int | None = None,
    height: int | None = None,
) -> str:
    size = f"|{width}x{height}" if width and height else ""
    data = (
        json.dumps(flow.model_dump())
        + base_url
        + ("|mobile" if mobile else "")
        + size
        + f"|{_CAPTURE_VERSION}"
    )
    return hashlib.sha256(data.encode()).hexdigest()[:10]
