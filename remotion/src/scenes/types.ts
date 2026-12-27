/**
 * Shared TypeScript types for scene components.
 */

import type { Theme } from "../lib/theme";

export interface SceneData {
  index: number;
  type: string;
  heading: string;
  bullets: string[];
  narration: string;
  assets: string[];
  motif_3d: string;
  accent_color: string;
  transition_in: string;
  demo_flow: string | null;
  stat_value: string | null;
  stat_label: string | null;
  audio_path: string;
  audio_envelope?: number[];
  word_timings?: [string, number, number][];
  duration_secs: number;
  demo_video_path?: string;
  demo_actions?: DemoAction[];
  demo_duration_secs?: number;
  demo_viewport_width?: number;
  demo_viewport_height?: number;
  device_type?: "laptop" | "phone";
}

export interface DemoAction {
  timestamp_ms: number;
  action: string;
  x: number;
  y: number;
  width: number;
  height: number;
  narration_cue: string;
  cursor_x?: number;
  cursor_y?: number;
}

export interface AvatarOptions {
  enabled: boolean;
  style: "presenter" | "bot";
  position: "bottom-right" | "bottom-left" | "top-right";
  name: string;
  show_in_demo: boolean;
  size: number;
}

export interface PlanData {
  title: string;
  accent_color: string;
  secondary_color: string;
  font_heading: string;
  font_body: string;
  has_responsive_mobile: boolean;
  logo_path?: string;
  watermark_path?: string;
  watermark_opacity?: number;
  avatar?: AvatarOptions;
}

export interface SceneProps {
  scene: SceneData;
  theme: Theme;
  durationFrames: number;
  srtContent?: string;
  logoPath?: string;
}

export interface VideoProps {
  plan: PlanData;
  scenes: SceneData[];
  srt_path: string;
  width: number;
  height: number;
  fps: number;
  timeline_offset_secs?: number;
}
