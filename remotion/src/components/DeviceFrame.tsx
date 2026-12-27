/**
 * Content-first demo presentation.
 *
 * The recording is shown at its exact aspect ratio so click boxes and the
 * cursor line up with the real page. The clip is played once at a fitted rate
 * (no restart loop), and a smooth camera push highlights the active step.
 */

import React from "react";
import { useCurrentFrame, useVideoConfig, OffthreadVideo } from "remotion";
import { spring } from "../lib/easing";
import { withAlpha } from "../lib/theme";
import {
  actionHasBox,
  actionWindow,
  cameraAt,
  clickPulse,
  computePlaybackRate,
  cursorAt,
  stepLabel,
} from "../lib/demo";
import type { DemoAction } from "../scenes/types";

interface DeviceFrameProps {
  videoSrc: string;
  deviceType: "laptop" | "phone";
  actions: DemoAction[];
  accentColor: string;
  durationFrames: number;
  clipDurationSecs?: number;
  viewportWidth?: number;
  viewportHeight?: number;
}

const CHROME_H = 38;

export const DeviceFrame: React.FC<DeviceFrameProps> = ({
  videoSrc,
  deviceType,
  actions,
  accentColor,
  durationFrames,
  clipDurationSecs,
  viewportWidth,
  viewportHeight,
}) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const sceneSecs = durationFrames / fps;
  const currentMs = (frame / fps) * 1000;
  const intro = spring(Math.min(frame / fps, 1.2), 145, 18);

  const viewportW = viewportWidth && viewportWidth > 0 ? viewportWidth : deviceType === "phone" ? 390 : 1920;
  const viewportH =
    viewportHeight && viewportHeight > 0 ? viewportHeight : deviceType === "phone" ? 844 : 1080;
  const aspect = viewportW / viewportH;

  const playbackRate =
    clipDurationSecs && clipDurationSecs > 0
      ? computePlaybackRate(clipDurationSecs, sceneSecs)
      : 1;

  const maxW = deviceType === "phone" ? width * 0.26 : width * 0.74;
  const maxH = deviceType === "phone" ? height * 0.76 : height * 0.7;
  const screenW = Math.min(maxW, 1400, maxH * aspect);
  const contentH = screenW / aspect;
  const screenH = contentH + (deviceType === "laptop" ? CHROME_H : 0);
  const stageY = deviceType === "phone" ? 18 : 34;

  const camera = cameraAt(actions, currentMs, viewportW, viewportH);
  const activeAction = camera.activeIndex >= 0 ? actions[camera.activeIndex] : null;
  const cursor = cursorAt(actions, currentMs, viewportW, viewportH);
  const pulse = clickPulse(actions, currentMs);
  const idle = Math.sin((frame / fps) * 0.7);
  const rotationY = (activeAction ? 0 : idle * 1.1) + (1 - intro) * -7;
  const rotationX = (activeAction ? 0.5 : 1.8) + (1 - intro) * 4;

  const cxPct = `${(camera.cx / viewportW) * 100}%`;
  const cyPct = `${(camera.cy / viewportH) * 100}%`;
  const cursorLeft = `${Math.max(0, Math.min(100, (cursor.x / viewportW) * 100))}%`;
  const cursorTop = `${Math.max(0, Math.min(100, (cursor.y / viewportH) * 100))}%`;

  const stepCount = actions.length;
  const activeStep = camera.activeIndex;

  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        perspective: 2000,
      }}
    >
      {/* Ambient glow */}
      <div
        style={{
          position: "absolute",
          width: screenW * 1.25,
          height: contentH * 1.15,
          borderRadius: "50%",
          background: `radial-gradient(ellipse, ${withAlpha(accentColor, 0.3)} 0%, transparent 67%)`,
          filter: "blur(30px)",
          transform: `translateY(${stageY + contentH * 0.2}px)`,
          opacity: intro,
        }}
      />

      {/* Device chassis */}
      <div
        style={{
          position: "relative",
          width: screenW,
          height: screenH,
          transform: `translateY(${stageY + (1 - intro) * 70}px) scale(${0.9 + intro * 0.1}) rotateX(${rotationX}deg) rotateY(${rotationY}deg)`,
          transformStyle: "preserve-3d",
          opacity: intro,
          zIndex: 2,
        }}
      >
        <div
          style={{
            position: "absolute",
            inset: -14,
            padding: 14,
            borderRadius: deviceType === "phone" ? 42 : 26,
            background: "linear-gradient(145deg, #4b5060 0%, #171a22 21%, #050609 78%, #393f4e 100%)",
            boxShadow: `0 50px 86px rgba(0,0,0,.66), 0 0 0 1px ${withAlpha("#ffffff", 0.12)}, 0 0 60px ${withAlpha(accentColor, 0.22)}`,
          }}
        >
          <div
            style={{
              position: "absolute",
              inset: 2,
              borderRadius: "inherit",
              border: `1px solid ${withAlpha("#ffffff", 0.2)}`,
              pointerEvents: "none",
            }}
          />
          {deviceType === "laptop" && <CameraDot />}
          <div
            style={{
              position: "relative",
              width: "100%",
              height: "100%",
              overflow: "hidden",
              borderRadius: deviceType === "phone" ? 30 : 13,
              background: "#080a0f",
              boxShadow: "inset 0 0 0 1px rgba(255,255,255,.09)",
              display: "flex",
              flexDirection: "column",
            }}
          >
            {/* Browser chrome (outside the video area) */}
            {deviceType === "laptop" && (
              <div
                style={{
                  height: CHROME_H,
                  background: "#131620",
                  borderBottom: "1px solid rgba(255,255,255,0.08)",
                  display: "flex",
                  alignItems: "center",
                  padding: "0 14px",
                  gap: 12,
                  flexShrink: 0,
                  zIndex: 10,
                }}
              >
                <div style={{ display: "flex", gap: 7 }}>
                  <div style={{ width: 10, height: 10, borderRadius: "50%", background: "#ff5f57" }} />
                  <div style={{ width: 10, height: 10, borderRadius: "50%", background: "#ffbd2e" }} />
                  <div style={{ width: 10, height: 10, borderRadius: "50%", background: "#27c840" }} />
                </div>
                <div
                  style={{
                    flex: 1,
                    maxWidth: 520,
                    margin: "0 auto",
                    height: 23,
                    background: "rgba(0,0,0,0.45)",
                    borderRadius: 6,
                    border: "1px solid rgba(255,255,255,0.07)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 6,
                    fontSize: 12,
                    color: "#94a3b8",
                    fontFamily: "Inter, sans-serif",
                  }}
                >
                  <span style={{ fontSize: 10, opacity: 0.7 }}>🔒</span>
                  <span>Product preview</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <div style={{ width: 6, height: 6, borderRadius: "50%", background: "#10b981", boxShadow: "0 0 8px #10b981" }} />
                  <span style={{ fontSize: 11, fontWeight: 700, color: "#10b981", fontFamily: "Inter, sans-serif", letterSpacing: "0.06em" }}>LIVE</span>
                </div>
              </div>
            )}

            {/* Video area: exactly the recording aspect ratio */}
            <div
              style={{
                position: "relative",
                width: "100%",
                height: contentH,
                overflow: "hidden",
                background: "#080a0f",
              }}
            >
              <div
                style={{
                  position: "absolute",
                  inset: 0,
                  transformOrigin: `${cxPct} ${cyPct}`,
                  transform: `scale(${camera.zoom})`,
                }}
              >
                <OffthreadVideo
                  src={videoSrc}
                  volume={0}
                  playbackRate={playbackRate}
                  style={{ width: "100%", height: "100%", objectFit: "fill", display: "block" }}
                />

                {/* Glass sheen */}
                <div
                  style={{
                    position: "absolute",
                    inset: 0,
                    background:
                      "linear-gradient(118deg, rgba(255,255,255,.10) 0%, transparent 18%, transparent 71%, rgba(255,255,255,.035) 100%)",
                    pointerEvents: "none",
                    mixBlendMode: "screen",
                  }}
                />

                {/* Active step box */}
                {activeAction && actionHasBox(activeAction) && (
                  <ActionBox
                    action={activeAction}
                    accentColor={accentColor}
                    focus={camera.focus}
                    viewportW={viewportW}
                    viewportH={viewportH}
                    stepNumber={camera.activeIndex + 1}
                  />
                )}

                {/* Click/tap ripple */}
                {pulse && (
                  <div
                    style={{
                      position: "absolute",
                      left: `${(pulse.x / viewportW) * 100}%`,
                      top: `${(pulse.y / viewportH) * 100}%`,
                      width: 12 + pulse.progress * 74,
                      height: 12 + pulse.progress * 74,
                      marginLeft: -(12 + pulse.progress * 74) / 2,
                      marginTop: -(12 + pulse.progress * 74) / 2,
                      borderRadius: "50%",
                      border: `3px solid ${withAlpha(accentColor, 0.9 * (1 - pulse.progress))}`,
                      background: withAlpha(accentColor, 0.22 * (1 - pulse.progress)),
                      boxShadow: `0 0 22px ${withAlpha(accentColor, 0.55 * (1 - pulse.progress))}`,
                      pointerEvents: "none",
                    }}
                  />
                )}

                {/* Cursor */}
                <div
                  style={{
                    position: "absolute",
                    left: cursorLeft,
                    top: cursorTop,
                    width: 34,
                    height: 34,
                    marginLeft: -4,
                    marginTop: -3,
                    pointerEvents: "none",
                    filter: `drop-shadow(0 4px 6px rgba(0,0,0,.55)) drop-shadow(0 0 10px ${withAlpha(accentColor, 0.55)})`,
                  }}
                >
                  <svg viewBox="0 0 24 24" width="34" height="34">
                    <path
                      d="M4 2 L4 20 L9.2 15.2 L12.6 22 L15.6 20.6 L12.2 13.8 L19 13.8 Z"
                      fill="#ffffff"
                      stroke="#111827"
                      strokeWidth="1.4"
                      strokeLinejoin="round"
                    />
                  </svg>
                </div>
              </div>

              {/* Subtle frame glow over video */}
              <div
                style={{
                  position: "absolute",
                  inset: 0,
                  pointerEvents: "none",
                  boxShadow: `inset 0 0 0 1px rgba(255,255,255,.07), inset 0 0 60px ${withAlpha(accentColor, 0.06)}`,
                }}
              />
            </div>
          </div>
        </div>
        {deviceType === "laptop" && <LaptopBase width={screenW} accentColor={accentColor} />}
      </div>

      {/* Step progress pill */}
      <div
        style={{
          position: "absolute",
          bottom: 34,
          display: "flex",
          alignItems: "center",
          gap: 12,
          maxWidth: 760,
          padding: "10px 18px",
          borderRadius: 100,
          background: "rgba(8,10,15,.72)",
          border: `1px solid ${withAlpha(accentColor, 0.34)}`,
          boxShadow: "0 14px 34px rgba(0,0,0,.32)",
          opacity: Math.min(1, intro * 1.2),
        }}
      >
        <span style={{ width: 7, height: 7, borderRadius: "50%", background: accentColor, boxShadow: `0 0 12px ${accentColor}` }} />
        {stepCount > 0 ? (
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            {actions.map((action, i) => {
              const nextMs = i + 1 < actions.length ? actions[i + 1].timestamp_ms : null;
              const [start, end] = actionWindow(action, nextMs, 0);
              const done = currentMs > end;
              const active = i === activeStep;
              return (
                <div
                  key={i}
                  style={{
                    width: active ? 22 : 8,
                    height: 8,
                    borderRadius: 100,
                    background: active ? accentColor : done ? withAlpha(accentColor, 0.55) : "rgba(255,255,255,.18)",
                    transition: "none",
                  }}
                />
              );
            })}
          </div>
        ) : null}
        <span
          style={{
            color: "#d6d9e4",
            fontFamily: "Inter, sans-serif",
            fontSize: 15,
            fontWeight: 700,
            letterSpacing: ".06em",
            textTransform: "uppercase",
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
          }}
        >
          {activeStep >= 0 ? `Step ${activeStep + 1} / ${stepCount}` : "Product walkthrough"}
        </span>
      </div>
    </div>
  );
};

const CameraDot: React.FC = () => (
  <div
    style={{
      position: "absolute",
      top: 5,
      left: "50%",
      width: 7,
      height: 7,
      marginLeft: -3.5,
      borderRadius: "50%",
      background: "#06070a",
      boxShadow: "0 0 0 1px rgba(255,255,255,.12)",
    }}
  />
);

const LaptopBase: React.FC<{ width: number; accentColor: string }> = ({ width, accentColor }) => (
  <div
    style={{
      position: "absolute",
      width: width * 1.1,
      height: 32,
      left: "50%",
      bottom: -44,
      transform: "translateX(-50%) rotateX(54deg)",
      transformOrigin: "top",
      borderRadius: "2px 2px 18px 18px",
      background: "linear-gradient(180deg, #5b6371, #171a21 58%, #090a0d)",
      boxShadow: `0 20px 32px rgba(0,0,0,.45), 0 0 24px ${withAlpha(accentColor, 0.12)}`,
    }}
  >
    <div style={{ width: "21%", height: 5, margin: "6px auto", borderRadius: 20, background: "rgba(0,0,0,.42)" }} />
  </div>
);

const ActionBox: React.FC<{
  action: DemoAction;
  accentColor: string;
  focus: number;
  viewportW: number;
  viewportH: number;
  stepNumber: number;
}> = ({ action, accentColor, focus, viewportW, viewportH, stepNumber }) => {
  const left = Math.max(0, Math.min(94, (action.x / viewportW) * 100));
  const top = Math.max(0, Math.min(92, (action.y / viewportH) * 100));
  const width = Math.max(3.2, Math.min(48, (action.width / viewportW) * 100));
  const height = Math.max(4.5, Math.min(40, (action.height / viewportH) * 100));
  const label = stepLabel(action);
  const labelAbove = top > 14;
  return (
    <div
      style={{
        position: "absolute",
        left: `${left}%`,
        top: `${top}%`,
        width: `${width}%`,
        height: `${height}%`,
        opacity: focus,
        transform: `scale(${0.93 + focus * 0.07})`,
        transformOrigin: "center",
        pointerEvents: "none",
      }}
    >
      <div
        style={{
          position: "absolute",
          inset: -6,
          borderRadius: 12,
          border: `2.5px solid ${accentColor}`,
          boxShadow: `0 0 0 5px ${withAlpha(accentColor, 0.16)}, 0 0 26px ${withAlpha(accentColor, 0.7)}`,
        }}
      />
      {label ? (
        <div
          style={{
            position: "absolute",
            left: 0,
            top: labelAbove ? undefined : "calc(100% + 12px)",
            bottom: labelAbove ? "calc(100% + 12px)" : undefined,
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            maxWidth: 520,
            padding: "7px 12px",
            borderRadius: 8,
            background: accentColor,
            color: "white",
            font: "700 15px Inter, sans-serif",
            whiteSpace: "nowrap",
            boxShadow: `0 10px 22px ${withAlpha(accentColor, 0.4)}`,
          }}
        >
          <span
            style={{
              display: "inline-grid",
              placeItems: "center",
              width: 20,
              height: 20,
              borderRadius: 5,
              background: "rgba(0,0,0,.22)",
              fontSize: 12,
            }}
          >
            {stepNumber}
          </span>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{label}</span>
        </div>
      ) : null}
    </div>
  );
};
