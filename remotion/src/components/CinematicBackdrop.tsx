import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { withAlpha } from "../lib/theme";

// Deterministic particles so every render of a frame looks the same.
const PARTICLES = Array.from({ length: 26 }, (_, i) => {
  const r = (n: number) => Math.abs(Math.sin((i + 1) * n) * 10000) % 1;
  return {
    x: r(12.9898) * 100,
    y: r(78.233) * 100,
    size: 2 + r(37.719) * 6,
    speed: 0.5 + r(45.164) * 1.4,
    sway: 8 + r(93.989) * 26,
    phase: r(27.13) * Math.PI * 2,
    opacity: 0.1 + r(63.51) * 0.28,
    accent: r(11.7) > 0.42,
  };
});

/** A subtle, deterministic layer of depth shared by the motion scenes. */
export const CinematicBackdrop: React.FC<{
  accent: string;
  secondary: string;
  intensity?: number;
}> = ({ accent, secondary, intensity = 1 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const driftX = Math.sin(t * 0.23) * 6;
  const driftY = Math.cos(t * 0.19) * 5;
  const driftX2 = Math.cos(t * 0.17) * 8;
  const driftY2 = Math.sin(t * 0.21) * 7;
  const sweep = ((t * 7) % 140) - 20;
  const orbit = Math.sin(t * 0.35) * 2.2;

  return (
    <>
      <div
        style={{
          position: "absolute",
          inset: -80,
          pointerEvents: "none",
          opacity: 0.9 * intensity,
          background: `radial-gradient(ellipse 58% 54% at ${68 + driftX}% ${18 + driftY}%, ${withAlpha(accent, 0.22)} 0%, transparent 68%), radial-gradient(ellipse 42% 44% at ${14 - driftX}% ${84 - driftY}%, ${withAlpha(secondary, 0.14)} 0%, transparent 72%), radial-gradient(ellipse 36% 38% at ${48 + driftX2}% ${52 + driftY2}%, ${withAlpha(secondary, 0.08)} 0%, transparent 74%), linear-gradient(135deg, #06070b 0%, #0c0d15 48%, #06070b 100%)`,
        }}
      />
      {/* Slow rotating light */}
      <div
        style={{
          position: "absolute",
          inset: -120,
          pointerEvents: "none",
          opacity: 0.16 * intensity,
          background: `conic-gradient(from ${(t * 12 + orbit * 20).toFixed(2)}deg at 50% 50%, transparent 0deg, ${withAlpha(accent, 0.4)} 38deg, transparent 82deg, transparent 200deg, ${withAlpha(secondary, 0.3)} 245deg, transparent 292deg)`,
          filter: "blur(46px)",
        }}
      />
      {/* Slow light sweep */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
          opacity: 0.09 * intensity,
          background: `linear-gradient(105deg, transparent ${sweep}%, ${withAlpha("#ffffff", 0.6)} ${sweep + 12}%, transparent ${sweep + 26}%)`,
        }}
      />
      {/* Floating bokeh particles (far and near layers) */}
      {PARTICLES.map((p, i) => {
        const y = (((p.y - t * p.speed * 2.4) % 112) + 112) % 112 - 6;
        const x = p.x + Math.sin(t * 0.45 + p.phase) * (p.sway / 12);
        const twinkle = 0.65 + 0.35 * Math.sin(t * 1.6 + p.phase);
        const color = p.accent ? accent : secondary;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: `${x}%`,
              top: `${y}%`,
              width: p.size,
              height: p.size,
              borderRadius: "50%",
              pointerEvents: "none",
              background: withAlpha(color, 0.85),
              opacity: p.opacity * twinkle * intensity,
              boxShadow: `0 0 ${p.size * 2.5}px ${withAlpha(color, 0.6)}`,
              filter: p.size > 5 ? "blur(1.4px)" : undefined,
            }}
          />
        );
      })}
      <div
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
          opacity: 0.18 * intensity,
          backgroundImage: `linear-gradient(${withAlpha("#ffffff", 0.12)} 1px, transparent 1px), linear-gradient(90deg, ${withAlpha("#ffffff", 0.12)} 1px, transparent 1px)`,
          backgroundSize: "96px 96px",
          backgroundPosition: `${driftX * 1.5}px ${driftY * 1.5}px`,
          maskImage: "radial-gradient(ellipse at center, black, transparent 78%)",
        }}
      />
      {/* Far grid layer moving the other way for parallax depth */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
          opacity: 0.09 * intensity,
          backgroundImage: `linear-gradient(${withAlpha(accent, 0.35)} 1px, transparent 1px), linear-gradient(90deg, ${withAlpha(accent, 0.35)} 1px, transparent 1px)`,
          backgroundSize: "240px 240px",
          backgroundPosition: `${-driftX2 * 2}px ${-driftY2 * 2}px`,
          transform: `perspective(1200px) rotateX(${18 + orbit}deg) scale(1.25)`,
          transformOrigin: "center 70%",
          maskImage: "radial-gradient(ellipse at 50% 60%, black, transparent 72%)",
        }}
      />
      <div
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
          opacity: 0.055,
          backgroundImage:
            "url(\"data:image/svg+xml,%3Csvg viewBox='0 0 160 160' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='.75'/%3E%3C/svg%3E\")",
          mixBlendMode: "soft-light",
        }}
      />
      {/* Vignette */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
          background: "radial-gradient(ellipse at center, transparent 55%, rgba(0,0,0,0.42) 100%)",
        }}
      />
    </>
  );
};
