/**
 * Design tokens. Data colours are deliberately neutral: party colours (saffron, green, blue, red…) are never
 * used to encode scores or "good/bad" — only as small identity chips next to party names.
 */

export const color = {
  light: {
    bg: "#fbfaf7",
    surface: "#ffffff",
    surfaceMuted: "#f2f0ea",
    text: "#1c1b18",
    textMuted: "#5f5b52",
    border: "#e2ded3",
    accent: "#2f5d8a",
    pos: "#1f7a4d",
    warn: "#a8650b",
    neg: "#b3261e",
  },
  dark: {
    bg: "#121212",
    surface: "#1b1b1a",
    surfaceMuted: "#242422",
    text: "#f1efe9",
    textMuted: "#aaa59a",
    border: "#34322d",
    accent: "#8db4dc",
    pos: "#63c08f",
    warn: "#e0a44a",
    neg: "#f0877f",
  },
} as const;

/** Sequential ramp for choropleths (low → high), colour-blind safe (viridis-like, desaturated). */
export const sequentialRamp = ["#f0f4e8", "#c7e0b4", "#8cc2a0", "#4f9a8f", "#2b6f7e", "#1f4766"] as const;

/**
 * Ramp where the "good" direction depends on the metric: callers flip it when higher_is_better === false.
 * Uses no party-associated hues.
 */
export const outcomeRamp = {
  worse: "#9c4f6b",
  similar: "#d8d2c4",
  better: "#3f7f78",
} as const;

/** Diverging ramp for stance −2..+2 (critical ↔ favourable), violet ↔ teal around a neutral grey. */
export const stanceRamp = ["#6d4c9f", "#a893c9", "#d6d3cc", "#8fc1b8", "#2f8074"] as const;

export const radius = { sm: "6px", md: "10px", lg: "16px" } as const;
export const space = { 1: "4px", 2: "8px", 3: "12px", 4: "16px", 6: "24px", 8: "32px" } as const;
export const font = {
  sans: '"Noto Sans", "Noto Sans Devanagari", system-ui, sans-serif',
  mono: '"JetBrains Mono", ui-monospace, monospace',
} as const;

export function stanceColor(score: number): string {
  const idx = Math.max(0, Math.min(4, Math.round(score) + 2));
  return stanceRamp[idx] ?? stanceRamp[2];
}
