/**
 * Pure helpers for the live demo player.
 *
 * All inputs are plain numbers so the rules are easy to reason about:
 *  - playbackRate fits a clip into the scene length.
 *  - action windows give each recorded action a focus time range.
 *  - camera state gives a smooth zoom and center for the current time.
 */

import type { DemoAction } from "../scenes/types";

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface CameraState {
  /** Focus point in viewport pixels (0..viewport size). */
  cx: number;
  cy: number;
  /** 1 = no zoom; values > 1 zoom in. */
  zoom: number;
  /** 0..1 focus strength for overlays. */
  focus: number;
  /** Index of the active action, or -1. */
  activeIndex: number;
}

const _clamp = (value: number, lo: number, hi: number): number =>
  Math.min(hi, Math.max(lo, value));

const _remap = (
  value: number,
  inMin: number,
  inMax: number,
  outMin = 0,
  outMax = 1,
): number => {
  if (inMax <= inMin) return outMax;
  const t = _clamp((value - inMin) / (inMax - inMin), 0, 1);
  return outMin + t * (outMax - outMin);
};

const _easeInOut = (t: number): number =>
  t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;

/**
 * Playback rate that makes `clipSecs` of footage last `sceneSecs`.
 * Clamped so the demo never turns into a slideshow or a blur.
 */
export function computePlaybackRate(clipSecs: number, sceneSecs: number): number {
  if (!clipSecs || clipSecs <= 0 || !sceneSecs || sceneSecs <= 0) return 1;
  return _clamp(clipSecs / sceneSecs, 0.5, 2.0);
}

/** Time range [start, end] in ms when one action is in focus. */
export function actionWindow(action: DemoAction, nextMs: number | null, clipMs: number): [number, number] {
  const lead = 120;
  const start = Math.max(0, action.timestamp_ms - lead);
  const naturalEnd = action.timestamp_ms + 2600;
  const boundedEnd = nextMs !== null ? Math.min(naturalEnd, nextMs - lead) : naturalEnd;
  let end = Math.max(start + 900, boundedEnd);
  if (clipMs > 0) end = Math.min(end, Math.max(start + 400, clipMs));
  return [start, end];
}

/** Action center in viewport pixels. Falls back to the cursor point. */
export function actionCenter(action: DemoAction): { x: number; y: number } {
  if (action.width > 0 && action.height > 0) {
    return { x: action.x + action.width / 2, y: action.y + action.height / 2 };
  }
  return {
    x: action.cursor_x ?? action.x,
    y: action.cursor_y ?? action.y,
  };
}

/** Whether an action has a visible box to highlight. */
export function actionHasBox(action: DemoAction): boolean {
  return action.width > 4 && action.height > 4;
}

/**
 * Cursor position at `currentMs`.
 * Moves smoothly to each action's cursor point and stays there between actions.
 */
export function cursorAt(
  actions: DemoAction[],
  currentMs: number,
  viewportW: number,
  viewportH: number,
): { x: number; y: number } {
  const start = { x: viewportW * 0.5, y: viewportH * 0.55 };
  if (actions.length === 0) return start;
  let prev = start;
  for (let i = 0; i < actions.length; i++) {
    const action = actions[i];
    const target = actionCenter(action);
    const moveStart = action.timestamp_ms - 480;
    if (currentMs < moveStart) break;
    if (currentMs <= action.timestamp_ms - 40) {
      const p = _easeInOut(_remap(currentMs, moveStart, action.timestamp_ms - 40));
      return {
        x: prev.x + (target.x - prev.x) * p,
        y: prev.y + (target.y - prev.y) * p,
      };
    }
    prev = target;
  }
  return prev;
}

/** Click ripple radius/opacity for the newest action that was clicked. */
export function clickPulse(
  actions: DemoAction[],
  currentMs: number,
): { x: number; y: number; progress: number } | null {
  for (let i = actions.length - 1; i >= 0; i--) {
    const action = actions[i];
    const isClick = action.action === "click" || action.action === "press" || action.action === "type";
    if (!isClick) continue;
    const dt = currentMs - action.timestamp_ms;
    if (dt < 0 || dt > 620) return null;
    const center = actionCenter(action);
    return { x: center.x, y: center.y, progress: _clamp(dt / 620, 0, 1) };
  }
  return null;
}

/** Smooth camera focus for the current time. */
export function cameraAt(
  actions: DemoAction[],
  currentMs: number,
  viewportW: number,
  viewportH: number,
): CameraState {
  const neutral: CameraState = {
    cx: viewportW / 2,
    cy: viewportH / 2,
    zoom: 1,
    focus: 0,
    activeIndex: -1,
  };
  if (actions.length === 0) return neutral;

  const clipMs = Math.max(...actions.map((a) => a.timestamp_ms)) + 3000;
  let activeIndex = -1;
  let focus = 0;
  for (let i = 0; i < actions.length; i++) {
    const nextMs = i + 1 < actions.length ? actions[i + 1].timestamp_ms : null;
    const [start, end] = actionWindow(actions[i], nextMs, clipMs);
    if (currentMs >= start && currentMs <= end) {
      activeIndex = i;
      const fadeIn = _remap(currentMs, start - 260, start + 80);
      const fadeOut = 1 - _remap(currentMs, end - 180, end + 120);
      focus = Math.max(0, Math.min(fadeIn, fadeOut));
      break;
    }
  }

  // Center: move from the previous focus point toward the active point.
  let from = { x: viewportW / 2, y: viewportH / 2 };
  let to = from;
  let moveProgress = 1;
  if (activeIndex >= 0) {
    const active = actions[activeIndex];
    const nextMs = activeIndex + 1 < actions.length ? actions[activeIndex + 1].timestamp_ms : null;
    const [start] = actionWindow(active, nextMs, clipMs);
    to = actionHasBox(active) ? actionCenter(active) : from;
    if (activeIndex > 0) {
      const prevAction = actions[activeIndex - 1];
      from = actionHasBox(prevAction) ? actionCenter(prevAction) : from;
    }
    moveProgress = _easeInOut(_remap(currentMs, start - 420, start + 120));
  }

  // Keep the zoom center away from the very edges.
  const marginX = viewportW * 0.14;
  const marginY = viewportH * 0.12;
  const cx = _clamp(from.x + (to.x - from.x) * moveProgress, marginX, viewportW - marginX);
  const cy = _clamp(from.y + (to.y - from.y) * moveProgress, marginY, viewportH - marginY);

  const zoom = 1 + 0.22 * focus;
  return { cx, cy, zoom, focus, activeIndex };
}

/** Short label for an action step, safe for an on-screen chip. */
export function stepLabel(action: DemoAction, maxChars = 46): string {
  const cue = (action.narration_cue || "").replace(/\s+/g, " ").trim();
  if (cue.length <= maxChars) return cue;
  return cue.slice(0, maxChars - 1).trimEnd() + "…";
}
