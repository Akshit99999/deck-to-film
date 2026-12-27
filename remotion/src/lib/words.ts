/**
 * Helpers that link on-screen text to narration word timings.
 * Timings are local to the scene: [word, startSecs, endSecs].
 */

export type WordTiming = [string, number, number];

const norm = (word: string): string =>
  (word || "").toLowerCase().replace(/[^a-z0-9]+/g, "");

export const splitWords = (text: string): string[] =>
  (text || "").trim().split(/\s+/).filter(Boolean);

/**
 * Return the start time (seconds) for each word of `text`, matched in order
 * against the narration timings. Missing words get a short stagger after the
 * previous word. Returns null when nothing matches.
 */
export const matchWordTimes = (
  text: string,
  timings?: WordTiming[],
): number[] | null => {
  const words = splitWords(text);
  if (!words.length) return null;
  const found: number[] = new Array(words.length).fill(-1);
  let cursor = 0;
  let matched = 0;
  if (timings && timings.length) {
    for (let i = 0; i < words.length; i++) {
      const target = norm(words[i]);
      if (!target) continue;
      for (let j = cursor; j < timings.length; j++) {
        if (norm(timings[j][0]) === target) {
          found[i] = timings[j][1];
          cursor = j + 1;
          matched++;
          break;
        }
      }
    }
  }
  if (!matched) return null;
  let last = 0;
  return found.map((value) => {
    if (value >= 0) {
      last = value;
      return value;
    }
    last += 0.12;
    return last;
  });
};

/**
 * Return when the first words of `text` are spoken. Tries a 3-word phrase
 * match, then any single word match, then the fallback time.
 */
export const timeForText = (
  text: string,
  timings: WordTiming[] | undefined,
  fallback: number,
): number => {
  const words = splitWords(text).map(norm).filter(Boolean);
  if (!timings || !timings.length || !words.length) return fallback;
  const timed = timings.map((t) => norm(t[0]));
  const needle = words.slice(0, Math.min(3, words.length));
  for (let i = 0; i + needle.length <= timed.length; i++) {
    let ok = true;
    for (let k = 0; k < needle.length; k++) {
      if (timed[i + k] !== needle[k]) {
        ok = false;
        break;
      }
    }
    if (ok) return timings[i][1];
  }
  for (let i = 0; i < timed.length; i++) {
    if (words.includes(timed[i])) return timings[i][1];
  }
  return fallback;
};
