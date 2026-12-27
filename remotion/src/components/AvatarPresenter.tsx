/**
 * AvatarPresenter — an animated AI host that talks along with the narration.
 *
 * The mouth, eyebrows, head motion, and waveform bars are driven by a
 * deterministic speech envelope built from the scene narration and frame
 * time, so renders are repeatable and need no extra audio analysis.
 */

import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { withAlpha } from "../lib/theme";
import { easeOutCubic, remap, spring } from "../lib/easing";
import type { AvatarOptions } from "../scenes/types";
import type { Theme } from "../lib/theme";

interface AvatarPresenterProps {
  options: AvatarOptions;
  theme: Theme;
  durationFrames: number;
  narration: string;
  envelope?: number[];
  compact?: boolean;
}

const _clamp = (v: number, lo: number, hi: number): number =>
  Math.min(hi, Math.max(lo, v));

export const AvatarPresenter: React.FC<AvatarPresenterProps> = ({
  options,
  theme,
  durationFrames,
  narration,
  envelope,
  compact = false,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const totalSecs = Math.max(0.1, durationFrames / fps);
  const intro = spring(Math.min(t, 1.1), 150, 17);
  const accent = theme.accent;
  const secondary = theme.secondary;
  const size = Math.round(options.size * (compact ? 0.86 : 1));

  // Speech envelope. Use real audio loudness when the renderer provides it;
  // otherwise fall back to a deterministic synthetic envelope.
  const speechStart = 0.45;
  const speechEnd = Math.max(speechStart + 0.5, totalSecs - 0.45);
  const inWindow = t >= speechStart && t <= speechEnd;
  const sentencePhase = (t * 1.35) % 1;
  const gapGate = sentencePhase < 0.07 ? 0.25 : 1;
  const hasEnvelope = Boolean(envelope && envelope.length > 0);
  const envIndex = Math.min(
    (envelope?.length ?? 1) - 1,
    Math.max(0, Math.floor(t * fps))
  );
  const envEnergy = hasEnvelope ? (envelope![envIndex] ?? 0) : 0;
  const synthSpeaking = narration.trim().length > 0 && inWindow;
  const speaking = hasEnvelope ? envEnergy > 0.06 : synthSpeaking;
  const rawEnergy = synthSpeaking
    ? 0.5 + 0.28 * Math.sin(t * 12.5) + 0.18 * Math.sin(t * 19.3 + 1.1) + 0.1 * Math.sin(t * 27.7)
    : 0.18 + 0.08 * Math.sin(t * 2.2);
  const energy = hasEnvelope ? _clamp(envEnergy, 0.05, 1) : _clamp(rawEnergy * gapGate, 0.08, 1);
  const mouthOpen = speaking ? 3 + energy * 17 : 2;

  // Blink about every 3.2 s. Some cycles get a quick double blink.
  const blinkCycle = Math.floor(t / 3.2);
  const blinkPhase = (t % 3.2) / 3.2;
  const doubleBlink = blinkCycle % 3 === 1 && blinkPhase > 0.4 && blinkPhase < 0.445;
  const eyeOpen = blinkPhase < 0.04 || (blinkPhase > 0.05 && blinkPhase < 0.065) || doubleBlink ? 0.12 : 1;

  const bobY = Math.sin(t * 1.9) * 3.5;
  const tilt = Math.sin(t * 0.9) * 1.8 + (speaking && inWindow ? Math.sin(t * 6.2) * 0.6 : 0);
  // Small head nod on louder speech syllables.
  const nod = speaking ? Math.sin(t * 5.6) * 2.4 * energy : 0;

  const position: React.CSSProperties =
    options.position === "top-right"
      ? { top: compact ? 148 : 42, right: 34 }
      : options.position === "bottom-left"
      ? { bottom: compact ? 78 : 46, left: 34 }
      : { bottom: compact ? 78 : 46, right: 34 };

  return (
    <div
      style={{
        position: "absolute",
        ...position,
        width: size,
        zIndex: 900,
        pointerEvents: "none",
        opacity: easeOutCubic(remap(frame, 0, fps * 0.5, 0, 1)),
        transform: `translateY(${(1 - intro) * 36 + bobY * 0.3}px) scale(${0.86 + intro * 0.14})`,
        transformOrigin: options.position === "bottom-left" ? "bottom left" : "bottom right",
      }}
    >
      {/* Glass card */}
      <div
        style={{
          position: "relative",
          width: size,
          height: size,
          borderRadius: size * 0.28,
          background: `linear-gradient(160deg, ${withAlpha(accent, 0.22)} 0%, rgba(10,12,20,0.88) 46%, rgba(6,8,14,0.92) 100%)`,
          border: `1.5px solid ${withAlpha(accent, 0.42)}`,
          boxShadow: `0 22px 52px rgba(0,0,0,.55), 0 0 ${26 + energy * 18}px ${withAlpha(accent, 0.26)}`,
          overflow: "hidden",
          backdropFilter: "blur(8px)",
        }}
      >
        {/* Halo rings */}
        <div
          style={{
            position: "absolute",
            inset: -size * 0.18,
            borderRadius: "50%",
            border: `1px solid ${withAlpha(secondary, 0.22)}`,
            transform: `rotate(${t * 14}deg) scale(${1 + Math.sin(t * 1.4) * 0.02})`,
            borderTopColor: withAlpha(accent, 0.55),
          }}
        />
        <div
          style={{
            position: "absolute",
            inset: -size * 0.05,
            borderRadius: "50%",
            border: `1px dashed ${withAlpha(accent, 0.22)}`,
            transform: `rotate(${-t * 10}deg)`,
          }}
        />

        <svg
          viewBox="0 0 240 240"
          width="100%"
          height="100%"
          style={{ position: "relative", display: "block" }}
        >
          <defs>
            <linearGradient id="avatarBody" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={accent} />
              <stop offset="100%" stopColor={secondary} />
            </linearGradient>
            <radialGradient id="avatarBack" cx="50%" cy="42%" r="60%">
              <stop offset="0%" stopColor={withAlpha(accent, 0.35)} />
              <stop offset="100%" stopColor={withAlpha(accent, 0)} />
            </radialGradient>
          </defs>

          <circle cx="120" cy="112" r="98" fill="url(#avatarBack)" />

          <g transform={`rotate(${tilt} 120 150) translate(0 ${Math.sin(t * 1.5) * 1.5 + nod})`}>
            {options.style === "bot" ? (
              <BotFace
                accent={accent}
                secondary={secondary}
                mouthOpen={mouthOpen}
                eyeOpen={eyeOpen}
                energy={energy}
                t={t}
              />
            ) : (
              <PresenterFace
                accent={accent}
                secondary={secondary}
                mouthOpen={mouthOpen}
                eyeOpen={eyeOpen}
                energy={energy}
                t={t}
              />
            )}
          </g>

          {/* Speech waveform bars */}
          <g transform="translate(84 214)">
            {[0, 1, 2, 3, 4].map((i) => {
              const level = speaking
                ? 5 + energy * (14 + 7 * Math.abs(Math.sin(t * (7 + i * 1.7) + i)))
                : 5 + Math.sin(t * 2.4 + i) * 2;
              return (
                <rect
                  key={i}
                  x={i * 16}
                  y={-level / 2}
                  width={8}
                  height={Math.max(4, level)}
                  rx={4}
                  fill={i % 2 ? secondary : accent}
                  opacity={0.55 + energy * 0.45}
                />
              );
            })}
          </g>
        </svg>
      </div>

      {/* Name tag */}
      <div
        style={{
          marginTop: 9,
          display: "flex",
          justifyContent: "center",
        }}
      >
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 7,
            padding: "6px 13px",
            borderRadius: 100,
            background: "rgba(8,10,15,.82)",
            border: `1px solid ${withAlpha(accent, 0.4)}`,
            boxShadow: "0 8px 20px rgba(0,0,0,.35)",
            fontFamily: "Inter, sans-serif",
            fontSize: Math.max(12, Math.round(size * 0.062)),
            fontWeight: 700,
            color: "#e2e8f0",
            letterSpacing: ".02em",
            whiteSpace: "nowrap",
          }}
        >
          <span
            style={{
              width: 7,
              height: 7,
              borderRadius: "50%",
              background: speaking ? "#22c55e" : accent,
              boxShadow: `0 0 8px ${speaking ? "#22c55e" : accent}`,
            }}
          />
          {options.name}
        </div>
      </div>
    </div>
  );
};

const PresenterFace: React.FC<{
  accent: string;
  secondary: string;
  mouthOpen: number;
  eyeOpen: number;
  energy: number;
  t: number;
}> = ({ accent, secondary, mouthOpen, eyeOpen, energy, t }) => {
  const browRaise = energy * 4.5;
  return (
    <>
      {/* Shoulders */}
      <path
        d="M40 240 C44 192 78 172 120 172 C162 172 196 192 200 240 Z"
        fill="url(#avatarBody)"
      />
      <path d="M96 172 L144 172 L138 196 L102 196 Z" fill="#e8b48f" />
      {/* Collar accent */}
      <path d="M100 196 L120 214 L140 196" fill="none" stroke={withAlpha("#ffffff", 0.6)} strokeWidth={3} />
      {/* Neck */}
      <rect x="106" y="146" width="28" height="34" rx="11" fill="#e8b48f" />
      {/* Ears */}
      <ellipse cx="68" cy="108" rx="9" ry="13" fill="#e3ad86" />
      <ellipse cx="172" cy="108" rx="9" ry="13" fill="#e3ad86" />
      {/* Head */}
      <ellipse cx="120" cy="102" rx="52" ry="58" fill="#f3c9a8" />
      {/* Hair */}
      <path
        d="M68 94 C66 48 96 30 124 30 C158 30 176 54 172 96 C164 70 148 58 120 58 C94 58 76 70 68 94 Z"
        fill="#232743"
      />
      <path
        d="M150 42 C166 52 174 68 172 88"
        fill="none"
        stroke={withAlpha(secondary, 0.6)}
        strokeWidth={4}
        strokeLinecap="round"
      />
      {/* Headset band + mic */}
      <path
        d="M66 96 C66 44 174 44 174 96"
        fill="none"
        stroke={accent}
        strokeWidth={5}
        strokeLinecap="round"
        opacity={0.85}
      />
      <rect x="59" y="92" width="14" height="26" rx="7" fill={accent} />
      <rect x="167" y="92" width="14" height="26" rx="7" fill={accent} />
      <path
        d="M66 118 C68 136 84 142 96 140"
        fill="none"
        stroke={accent}
        strokeWidth={4}
        strokeLinecap="round"
      />
      <circle cx="98" cy="140" r="4.5" fill={accent} />
      {/* Eyes */}
      <g>
        <ellipse cx="100" cy="102" rx="13" ry={11 * eyeOpen} fill="#ffffff" />
        <ellipse cx="140" cy="102" rx="13" ry={11 * eyeOpen} fill="#ffffff" />
        {eyeOpen > 0.3 && (
          <>
            <circle cx="102" cy="102" r="6.2" fill="#1f2937" />
            <circle cx="142" cy="102" r="6.2" fill="#1f2937" />
            <circle cx="104" cy="99.5" r="2" fill="#ffffff" />
            <circle cx="144" cy="99.5" r="2" fill="#ffffff" />
          </>
        )}
      </g>
      {/* Brows */}
      <path
        d={`M86 ${86 - browRaise} Q100 ${80 - browRaise} 113 ${86 - browRaise}`}
        fill="none"
        stroke="#232743"
        strokeWidth={4}
        strokeLinecap="round"
      />
      <path
        d={`M127 ${86 - browRaise} Q140 ${80 - browRaise} 154 ${86 - browRaise}`}
        fill="none"
        stroke="#232743"
        strokeWidth={4}
        strokeLinecap="round"
      />
      {/* Nose */}
      <path d="M120 108 Q116 118 121 120" fill="none" stroke="#d6a17b" strokeWidth={3} strokeLinecap="round" />
      {/* Mouth */}
      <ellipse
        cx="120"
        cy="136"
        rx={11 + Math.sin(t * 9) * 0.8}
        ry={Math.max(2, mouthOpen * 0.75)}
        fill="#7c2d3a"
      />
      <ellipse
        cx="120"
        cy={136 - Math.max(0, mouthOpen * 0.25)}
        rx={7}
        ry={Math.max(1, mouthOpen * 0.28)}
        fill="#ffffff"
        opacity={mouthOpen > 5 ? 0.85 : 0}
      />
    </>
  );
};

const BotFace: React.FC<{
  accent: string;
  secondary: string;
  mouthOpen: number;
  eyeOpen: number;
  energy: number;
  t: number;
}> = ({ accent, secondary, mouthOpen, eyeOpen, energy, t }) => (
  <>
    {/* Body */}
    <path d="M48 240 C52 198 82 180 120 180 C158 180 188 198 192 240 Z" fill="url(#avatarBody)" />
    <rect x="104" y="160" width="32" height="26" rx="8" fill="#0f172a" />
    <circle cx="120" cy="174" r="5" fill={accent} opacity={0.6 + 0.4 * Math.sin(t * 4)} />
    {/* Antenna */}
    <path d="M120 44 L120 26" stroke={accent} strokeWidth={4} strokeLinecap="round" />
    <circle cx="120" cy="22" r={5 + energy * 2} fill={accent} />
    <circle cx="120" cy="22" r={10 + energy * 6} fill={withAlpha(accent, 0.2)} />
    {/* Side ears */}
    <rect x="48" y="88" width="16" height="42" rx="8" fill={secondary} />
    <rect x="176" y="88" width="16" height="42" rx="8" fill={secondary} />
    {/* Head */}
    <rect x="62" y="48" width="116" height="118" rx="38" fill="#131a2b" stroke={accent} strokeWidth={3} />
    {/* Face screen */}
    <rect x="74" y="66" width="92" height="82" rx="26" fill="#080d1a" stroke={withAlpha("#ffffff", 0.12)} strokeWidth={1.5} />
    {/* Eyes */}
    <g>
      <rect
        x="92"
        y={96 - 8 * eyeOpen}
        width="18"
        height={Math.max(4, 18 * eyeOpen)}
        rx="8"
        fill={accent}
      />
      <rect
        x="130"
        y={96 - 8 * eyeOpen}
        width="18"
        height={Math.max(4, 18 * eyeOpen)}
        rx="8"
        fill={accent}
      />
      <rect x="92" y={96 - 8 * eyeOpen} width="18" height={Math.max(4, 18 * eyeOpen)} rx="8" fill={accent} opacity={0.5} />
      <rect x="130" y={96 - 8 * eyeOpen} width="18" height={Math.max(4, 18 * eyeOpen)} rx="8" fill={accent} opacity={0.5} />
    </g>
    {/* Mouth waveform */}
    <g transform="translate(104 124)">
      {[0, 1, 2, 3].map((i) => {
        const h = 4 + mouthOpen * (0.55 + 0.45 * Math.abs(Math.sin(t * (8 + i) + i * 1.3)));
        return (
          <rect
            key={i}
            x={i * 9}
            y={-h / 2}
            width="5"
            height={Math.max(3, h)}
            rx="2.5"
            fill={secondary}
          />
        );
      })}
    </g>
    {/* Cheek lights */}
    <circle cx="86" cy="132" r="3" fill={withAlpha(secondary, 0.6)} />
    <circle cx="154" cy="132" r="3" fill={withAlpha(secondary, 0.6)} />
  </>
);
