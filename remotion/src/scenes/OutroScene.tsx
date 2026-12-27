/**
 * OutroScene — call to action with animated accent burst.
 */

import React from "react";
import { useCurrentFrame, useVideoConfig, Audio, Img } from "remotion";
import { spring, remap, easeOutCubic } from "../lib/easing";
import { withAlpha } from "../lib/theme";
import { resolveAsset } from "../lib/assets";
import { CinematicBackdrop } from "../components/CinematicBackdrop";
import { KineticText } from "../components/KineticText";
import { timeForText } from "../lib/words";
import type { SceneProps } from "./types";

export const OutroScene: React.FC<SceneProps> = ({
  scene,
  theme,
  durationFrames,
  logoPath,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const t = spring(frame / fps, 160, 16);
  const secs = frame / fps;
  const headingProgress = easeOutCubic(remap(frame, fps * 0.2, fps * 0.8, 0, 1));
  const ctaProgress = easeOutCubic(remap(frame, fps * 0.6, fps * 1.1, 0, 1));
  const ctaPulse = 1 + Math.sin(secs * 2.4) * 0.02;

  // Outro fade-out
  const fadeOut = durationFrames > 0
    ? easeOutCubic(1 - remap(frame, durationFrames - fps * 0.5, durationFrames, 0, 1))
    : 1;

  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        background: theme.bg,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 40,
        overflow: "hidden",
        opacity: fadeOut,
      }}
    >
      <CinematicBackdrop accent={theme.accent} secondary={theme.secondary} />
      {/* Burst rings */}
      {[1, 1.6, 2.2].map((scale, i) => {
        const ringScale = scale * (0.86 + 0.14 * t) * (1 + 0.03 * Math.sin(secs * 1.4 + i));
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              width: 600,
              height: 600,
              borderRadius: "50%",
              border: `1px solid ${withAlpha(theme.accent, 0.2 - i * 0.05)}`,
              borderTopColor: withAlpha(theme.secondary, 0.45 - i * 0.1),
              transform: `scale(${ringScale}) rotate(${secs * (i % 2 ? -6 : 8)}deg)`,
              transformOrigin: "center",
              opacity: t,
            }}
          />
        );
      })}

      {/* Content */}
      <div style={{ position: "relative", zIndex: 10, textAlign: "center", maxWidth: 1000, padding: "0 80px" }}>
        {logoPath ? (
          <Img
            src={resolveAsset(logoPath)}
            style={{ height: 64, objectFit: "contain", marginBottom: 28, opacity: headingProgress }}
          />
        ) : null}
        <h2
          style={{
            fontFamily: theme.fontHeading,
            fontSize: 80,
            fontWeight: 900,
            color: theme.text,
            lineHeight: 1.05,
            marginBottom: 32,
            opacity: headingProgress,
            transform: `scale(${0.9 + headingProgress * 0.1})`,
            letterSpacing: "-0.03em",
          }}
        >
          <KineticText text={scene.heading} timings={scene.word_timings} />
        </h2>

        {scene.bullets.map((b, i) => {
          const startAt = timeForText(
            b,
            scene.word_timings,
            0.45 + i * Math.min(0.6, (durationFrames / fps) * 0.35 / Math.max(1, scene.bullets.length)),
          );
          const bp = easeOutCubic(remap(frame, fps * startAt, fps * (startAt + 0.5), 0, 1));
          return (
            <p
              key={i}
              style={{
                fontFamily: theme.fontBody,
                fontSize: 36,
                color: theme.textMuted,
                margin: "8px 0",
                opacity: bp,
                transform: `translateY(${(1 - bp) * 18}px)`,
              }}
            >
              {b}
            </p>
          );
        })}

        {/* CTA button visual */}
        <div
          style={{
            display: "inline-block",
            marginTop: 48,
            padding: "20px 56px",
            background: `linear-gradient(135deg, ${theme.accent}, ${theme.secondary})`,
            borderRadius: 100,
            opacity: ctaProgress,
            transform: `scale(${(0.95 + ctaProgress * 0.05) * ctaPulse})`,
            boxShadow: `0 8px ${44 + Math.sin(secs * 2.4) * 10}px ${withAlpha(theme.accent, 0.5)}`,
          }}
        >
          <span
            style={{
              fontFamily: theme.fontBody,
              fontSize: 32,
              fontWeight: 700,
              color: "#fff",
              letterSpacing: "0.02em",
            }}
          >
            {scene.bullets[scene.bullets.length - 1] || "Get Started"}
          </span>
        </div>
      </div>

      {scene.audio_path && <Audio src={resolveAsset(scene.audio_path)} />}
    </div>
  );
};
