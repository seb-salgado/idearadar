/** The app's two weights. Nothing is heavier than `semibold`, which is
 *  Fluid's name for what reads as medium (550). Fluid also ships a 700
 *  `bold`; it's left out on purpose (chat 2026-12-18), so reinstalling this
 *  file means removing it again (tests/font-weight.test.mjs checks). */
export const fontWeights = {
  normal: "'wght' 400, 'opsz' 14",
  semibold: "'wght' 550, 'opsz' 18",
} as const;
