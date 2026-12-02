// Design tokens. Scene code may ONLY use colours from theme.color (the linter enforces this).
export const W = 1280, H = 720;
export const CAPTION_H = 90;              // bottom band reserved for captions
export const SAFE = { x: 40, y: 32, w: 1200, h: H - CAPTION_H - 32 - 8 }; // content area: y 32..630

export const theme = {
  color: {
    bg: '#0b1226',        // dark navy
    bg2: '#060a18',
    surface: '#141f3d',   // panels / cards
    surface2: '#1c2a52',
    line: '#2d3d6b',      // axes, outlines, dividers
    ink: '#eef2fb',       // main text
    muted: '#9aa8c9',     // secondary text
    faint: '#5b6a92',     // tertiary / inactive
    blue: '#4f8cff',
    cyan: '#2fd4f0',
    green: '#34d399',
    amber: '#ffb547',
    red: '#ff5d6c',
    pink: '#f472b6',
    violet: '#a78bfa',
    white: '#ffffff',
    black: '#000000',
  },
  // accents in the order the planner assigns them to concepts
  accents: ['blue', 'amber', 'green', 'red', 'violet', 'cyan', 'pink'],
  font: {
    family: 'Inter, sans-serif',
    display: 64,  // hero titles
    h1: 48,
    h2: 36,
    body: 28,
    label: 22,
    small: 18,    // absolute minimum on screen
  },
  weight: { regular: 400, semibold: 600, bold: 700, black: 800 },
  space: { xs: 8, sm: 16, md: 24, lg: 40, xl: 64 },
  radius: { sm: 8, md: 14, lg: 22, pill: 999 },
  stroke: { thin: 2, base: 4, thick: 8 },
};

// rgba() helper that still uses a theme token: alpha(theme.color.blue, .3)
export function alpha(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}
