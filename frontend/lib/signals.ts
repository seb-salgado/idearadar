/**
 * How the detail panel words the analyzer's opportunity signals.
 *
 * Pure, with no imports, so it also runs under plain `node` (tests/).
 */

/** Plain words for hard_to_fix.test (the analyzer's HARD_TO_FIX_TESTS). */
export const HARD_TO_FIX_LABELS: Record<string, string> = {
  business_model: "Business model",
  data_ops: "Needs data the app doesn't have",
  cross_app: "Crosses apps",
  different_user: "Different user",
  none: "No, the app could add it",
}

/** A signal quote as the analyzer writes it, `"quote" [6]`, without its [n]
 *  review numbers or the quote marks around it. Inner quote marks stay when
 *  the value holds more than one quote. Null, or nothing left, is null. */
export function signalText(raw: string | null | undefined): string | null {
  if (raw == null) return null
  const text = raw.replace(/\s*\[\d+\]/g, "").replace(/\s+/g, " ").trim()
  return text.replace(/^["“]([^"“”]*)["”]$/, "$1").trim() || null
}
