import React from "react";
import { Audio, Img, useCurrentFrame, useVideoConfig } from "remotion";
import { CinematicBackdrop } from "../components/CinematicBackdrop";
import { KineticText } from "../components/KineticText";
import { timeForText } from "../lib/words";
import { easeOutCubic, easeOutExpo, remap, spring } from "../lib/easing";
import { resolveAsset } from "../lib/assets";
import { withAlpha } from "../lib/theme";
import type { SceneProps } from "./types";

export const BulletsScene: React.FC<SceneProps> = ({ scene, theme, durationFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const heading = easeOutExpo(remap(frame, 0, fps * 0.7, 0, 1));
  const count = scene.bullets.length;
  const sceneSecs = durationFrames / fps;
  const slot = durationFrames / Math.max(1, count);
  const tPos = frame / Math.max(1, slot);
  const activeIndex = Math.min(count - 1, Math.max(0, Math.floor(tPos)));
  const activeFrac = Math.min(1, Math.max(0, tPos - activeIndex));
  const weightFor = (index: number): number =>
    Math.min(1, Math.max(0, 1 - Math.abs(tPos - 0.5 - index) * 2.5));
  const hasSlide = scene.assets && scene.assets.length > 0 && scene.assets[0].endsWith(".png");
  const slideSrc = hasSlide ? resolveAsset(scene.assets[0]) : null;

  return (
    <div style={{ position: "absolute", inset: 0, overflow: "hidden", display: "flex", alignItems: "center", background: theme.bg }}>
      <CinematicBackdrop accent={theme.accent} secondary={theme.secondary} />
      <div style={{ position: "relative", zIndex: 1, width: "100%", padding: "0 100px", display: "grid", gridTemplateColumns: hasSlide ? "0.95fr 1.05fr" : "0.8fr 1.2fr", gap: 60, alignItems: "center" }}>
        <section>
          <div style={{ color: theme.accent, fontFamily: theme.fontBody, fontSize: 18, fontWeight: 800, letterSpacing: ".16em", textTransform: "uppercase", opacity: heading }}>Key capability</div>
          <h2 style={{ fontFamily: theme.fontHeading, fontSize: hasSlide ? 56 : 72, fontWeight: 800, color: theme.text, lineHeight: 1.06, letterSpacing: "-.045em", margin: "16px 0 24px", opacity: heading, transform: `translateY(${(1 - heading) * 32}px)` }}><KineticText text={scene.heading} timings={scene.word_timings} /></h2>
          <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 10 }}>
            {scene.bullets.map((bullet, index) => {
              const startAt = timeForText(
                bullet,
                scene.word_timings,
                0.25 + index * Math.min(0.55, (sceneSecs * 0.4) / Math.max(1, count)),
              );
              const delay = fps * startAt;
              const progress = spring(Math.max(0, (frame - delay) / fps), 170, 18);
              const weight = weightFor(index);
              const isActive = index === activeIndex;
              return (
                <div
                  key={bullet}
                  style={{
                    position: "relative",
                    display: "flex",
                    alignItems: "center",
                    gap: 16,
                    padding: "14px 20px",
                    borderRadius: 14,
                    overflow: "hidden",
                    opacity: progress,
                    transform: `translateX(${(1 - progress) * 40}px) scale(${0.985 + weight * 0.015})`,
                    background: `linear-gradient(110deg, ${withAlpha(theme.accent, 0.03 + weight * 0.2)}, rgba(255,255,255,${0.03 + weight * 0.025}))`,
                    border: `1px solid ${withAlpha(weight > 0.05 ? theme.accent : "#ffffff", 0.08 + weight * 0.55)}`,
                    boxShadow: weight > 0.05 ? `0 10px 30px ${withAlpha(theme.accent, weight * 0.14)}` : "none",
                  }}
                >
                  <div style={{ width: 34, height: 34, flexShrink: 0, borderRadius: 10, display: "grid", placeItems: "center", color: "#fff", font: "800 14px Inter, sans-serif", background: `linear-gradient(135deg, ${theme.accent}, ${theme.secondary})`, opacity: 0.35 + weight * 0.65 }}>{String(index + 1).padStart(2, "0")}</div>
                  <p style={{ margin: 0, color: weight > 0.4 ? theme.text : "#cbd5e1", fontFamily: theme.fontBody, fontWeight: weight > 0.4 ? 600 : 450, fontSize: 24, lineHeight: 1.3 }}>{bullet}</p>
                  {isActive && (
                    <div
                      style={{
                        position: "absolute",
                        left: 0,
                        bottom: 0,
                        height: 2,
                        width: `${activeFrac * 100}%`,
                        background: `linear-gradient(90deg, ${theme.accent}, ${theme.secondary})`,
                      }}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </section>

        {/* Right side: Either slide card or large bullet cards */}
        {hasSlide && slideSrc ? (
          <section style={{ display: "flex", flexDirection: "column", alignItems: "center", opacity: heading, transform: `scale(${0.96 + heading * 0.04})` }}>
            <div
              style={{
                position: "relative",
                width: "100%",
                maxWidth: 820,
                borderRadius: 20,
                overflow: "hidden",
                border: `1px solid ${withAlpha("#ffffff", 0.16)}`,
                boxShadow: `0 35px 80px rgba(0,0,0,0.7), 0 0 40px ${withAlpha(theme.accent, 0.25)}`,
                transform: `translateY(${Math.sin(frame / fps * 0.8) * 6}px)`,
              }}
            >
              <Img src={slideSrc} style={{ width: "100%", display: "block", objectFit: "contain" }} />
              <div style={{ position: "absolute", top: 12, right: 14, background: "rgba(0,0,0,0.65)", backdropFilter: "blur(8px)", border: "1px solid rgba(255,255,255,0.15)", borderRadius: 100, padding: "4px 12px", display: "flex", alignItems: "center", gap: 6 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: theme.accent }} />
                <span style={{ color: "#e2e8f0", fontSize: 11, fontWeight: 700, fontFamily: "Inter, sans-serif", letterSpacing: "0.06em" }}>PRESENTATION DECK</span>
              </div>
            </div>
          </section>
        ) : (
          <section style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            {scene.bullets.map((bullet, index) => {
              const startAt = timeForText(
                bullet,
                scene.word_timings,
                0.25 + index * Math.min(0.55, (sceneSecs * 0.4) / Math.max(1, count)),
              );
              const delay = fps * startAt;
              const progress = spring(Math.max(0, (frame - delay) / fps), 170, 18);
              const weight = weightFor(index);
              return (
                <BulletCard
                  key={bullet}
                  text={bullet}
                  number={index + 1}
                  progress={progress}
                  weight={weight}
                  activeFrac={index === activeIndex ? activeFrac : 0}
                  theme={theme}
                />
              );
            })}
          </section>
        )}
      </div>
      {scene.audio_path && <Audio src={resolveAsset(scene.audio_path)} />}
    </div>
  );
};

const BulletCard: React.FC<{
  text: string;
  number: number;
  progress: number;
  weight: number;
  activeFrac: number;
  theme: SceneProps["theme"];
}> = ({ text, number, progress, weight, activeFrac, theme }) => (
  <div style={{
    position: "relative", overflow: "hidden", minHeight: 108, display: "flex", alignItems: "center", gap: 28, padding: "23px 30px", borderRadius: 18,
    opacity: progress, transform: `translateX(${(1 - progress) * 70}px) scale(${1 + weight * 0.018})`,
    background: `linear-gradient(110deg, ${withAlpha(theme.accent, 0.035 + weight * 0.2)}, ${withAlpha("#ffffff", 0.035 + weight * 0.02)})`,
    border: `1px solid ${withAlpha(weight > 0.05 ? theme.accent : "#ffffff", 0.1 + weight * 0.55)}`,
    boxShadow: weight > 0.05 ? `0 18px 48px ${withAlpha(theme.accent, weight * 0.16)}` : "none",
  }}>
    <div style={{ width: 48, height: 48, flexShrink: 0, borderRadius: 14, display: "grid", placeItems: "center", color: "#fff", font: "800 17px Inter, sans-serif", background: `linear-gradient(135deg, ${theme.accent}, ${theme.secondary})`, opacity: 0.4 + weight * 0.6 }}>{String(number).padStart(2, "0")}</div>
    <p style={{ margin: 0, color: weight > 0.4 ? theme.text : "#c5c7d2", fontFamily: theme.fontBody, fontWeight: weight > 0.4 ? 650 : 500, fontSize: 31, lineHeight: 1.2 }}>{text}</p>
    {activeFrac > 0 && (
      <div style={{ position: "absolute", left: 0, bottom: 0, height: 3, width: `${activeFrac * 100}%`, background: `linear-gradient(90deg, ${theme.accent}, ${theme.secondary})` }} />
    )}
  </div>
);
