/**
 * LiveDemoScene — recorded demo footage inside a 3D device frame.
 * Camera drifts, zooms into action regions, shows callout labels.
 */

import React from "react";
import { useCurrentFrame, useVideoConfig, Audio } from "remotion";
import { remap, easeOutCubic } from "../lib/easing";
import { withAlpha } from "../lib/theme";
import { resolveAsset } from "../lib/assets";
import { DeviceFrame } from "../components/DeviceFrame";
import { CinematicBackdrop } from "../components/CinematicBackdrop";
import { KineticText } from "../components/KineticText";
import type { SceneProps } from "./types";

export const LiveDemoScene: React.FC<SceneProps> = ({
  scene,
  theme,
  durationFrames,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const introProgress = easeOutCubic(remap(frame, 0, fps * 0.6, 0, 1));

  const actions = scene.demo_actions || [];

  const hasDemoVideo = Boolean(scene.demo_video_path);

  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        background: theme.bg,
        overflow: "hidden",
      }}
    >
      <CinematicBackdrop accent={theme.accent} secondary={theme.secondary} intensity={0.95} />
      {/* Intro label */}
      <div
        style={{
          position: "absolute",
          top: 48,
          left: "50%",
          transform: `translateX(-50%)`,
          opacity: introProgress,
          zIndex: 20,
        }}
      >
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 12,
            background: withAlpha(theme.accent, 0.15),
            border: `1px solid ${withAlpha(theme.accent, 0.4)}`,
            borderRadius: 100,
            padding: "10px 28px",
          }}
        >
          {/* Live dot */}
          <div
            style={{
              width: 10,
              height: 10,
              borderRadius: "50%",
              background: "#ef4444",
              boxShadow: "0 0 8px #ef4444",
              animation: "pulse 1s infinite",
            }}
          />
          <span
            style={{
              fontFamily: theme.fontBody,
              fontSize: 22,
              color: theme.text,
              fontWeight: 600,
              letterSpacing: "0.06em",
              textTransform: "uppercase",
            }}
          >
            Live Demo
          </span>
        </div>
        <h2
          style={{
            fontFamily: theme.fontHeading,
            fontSize: 40,
            fontWeight: 700,
            color: theme.text,
            textAlign: "center",
            marginTop: 16,
            opacity: introProgress,
          }}
        >
          <KineticText text={scene.heading} timings={scene.word_timings} />
        </h2>
      </div>

      {/* Demo video in device frame */}
      {hasDemoVideo ? (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            paddingTop: 140,
            paddingBottom: 40,
          }}
        >
          <DeviceFrame
            videoSrc={resolveAsset(scene.demo_video_path!)}
            deviceType={scene.device_type || "laptop"}
            actions={actions}
            accentColor={theme.accent}
            durationFrames={durationFrames}
            clipDurationSecs={scene.demo_duration_secs}
            viewportWidth={scene.demo_viewport_width}
            viewportHeight={scene.demo_viewport_height}
          />
        </div>
      ) : (
        <FallbackSlides scene={scene} theme={theme} frame={frame} fps={fps} />
      )}

      {scene.audio_path && <Audio src={resolveAsset(scene.audio_path)} />}
    </div>
  );
};

/**
 * A designed command-suite overview when an individual capture is unavailable.
 * It is intentionally useful rather than a warning card: viewers can still see
 * the complete product layout and how its operating surfaces fit together.
 */
const FallbackSlides: React.FC<{
  scene: any;
  theme: any;
  frame: number;
  fps: number;
}> = ({ scene, theme, frame, fps }) => {
  const t = easeOutCubic(remap(frame, 0, fps * 0.8, 0, 1));

  const assets: string[] = (scene.assets || []).filter((a: string) => a.endsWith(".png")).slice(0, 3);
  const src = assets.length > 0 ? resolveAsset(assets[0]) : "";
  const bullets: string[] = scene.bullets || [];

  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        overflow: "hidden",
        display: "flex",
        alignItems: "center", justifyContent: "center", padding: "150px 118px 80px",
      }}
    >
      <div style={{ display: "grid", gridTemplateColumns: src ? "0.95fr 1.05fr" : "1fr", width: "100%", maxWidth: 1520, gap: 42, alignItems: "center", opacity: t, transform: `translateY(${(1 - t) * 24}px)` }}>
        {src ? (
          <div style={{ position: "relative", border: `1px solid ${withAlpha(theme.accent, 0.42)}`, borderRadius: 18, overflow: "hidden", background: "#0b0e16", boxShadow: `0 30px 72px rgba(0,0,0,.58), 0 0 42px ${withAlpha(theme.accent, 0.15)}` }}>
            <img src={src} style={{ width: "100%", display: "block" }} alt={scene.heading} />
            <div style={{ position: "absolute", inset: 0, background: "linear-gradient(135deg, rgba(255,255,255,.13), transparent 28%, transparent)" }} />
          </div>
        ) : null}
        <div>
          <div style={{ color: theme.accent, font: "800 16px Inter, sans-serif", letterSpacing: ".14em", textTransform: "uppercase", marginBottom: 14 }}>Live Demo</div>
          <h3 style={{ color: theme.text, fontFamily: theme.fontHeading, fontSize: 46, lineHeight: 1.05, letterSpacing: "-.035em", margin: "0 0 24px" }}>{scene.heading}</h3>
          <div style={{ display: "grid", gap: 10 }}>
            {bullets.map((item, index) => {
              const appear = easeOutCubic(remap(frame, fps * (0.22 + index * 0.06), fps * (0.65 + index * 0.06), 0, 1));
              return <div key={index} style={{ padding: "13px 15px", borderRadius: 11, background: "rgba(255,255,255,.055)", border: `1px solid ${withAlpha("#ffffff", 0.1)}`, opacity: appear, transform: `translateX(${(1 - appear) * 16}px)`, color: theme.text, font: "700 17px Inter, sans-serif" }}>{item}</div>;
            })}
          </div>
        </div>
      </div>
    </div>
  );
};
