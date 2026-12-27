/**
 * KineticText — reveals each word as the narrator says it.
 * Falls back to a short stagger when no word timings are available.
 */

import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { easeOutCubic, remap } from "../lib/easing";
import { matchWordTimes, splitWords, type WordTiming } from "../lib/words";

export const KineticText: React.FC<{
  text: string;
  timings?: WordTiming[];
  style?: React.CSSProperties;
  wordStyle?: React.CSSProperties;
  delaySecs?: number;
  staggerSecs?: number;
}> = ({
  text,
  timings,
  style,
  wordStyle,
  delaySecs = 0.05,
  staggerSecs = 0.07,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const words = splitWords(text);
  const matched = matchWordTimes(text, timings);
  const starts =
    matched && matched.length === words.length
      ? matched
      : words.map((_, i) => delaySecs + i * staggerSecs);

  return (
    <span style={{ display: "inline", ...style }}>
      {words.map((word, i) => {
        const start = starts[i];
        const p = easeOutCubic(remap(t, start, start + 0.42, 0, 1));
        return (
          <span
            key={`${word}-${i}`}
            style={{
              display: "inline-block",
              whiteSpace: "pre",
              opacity: p,
              transform: `translateY(${(1 - p) * 26}px) scale(${0.92 + p * 0.08})`,
              filter: p < 0.99 ? `blur(${(1 - p) * 6}px)` : undefined,
              ...wordStyle,
            }}
          >
            {word}
            {i < words.length - 1 ? " " : ""}
          </span>
        );
      })}
    </span>
  );
};
