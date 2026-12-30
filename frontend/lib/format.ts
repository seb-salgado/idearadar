/**
 * Date formatting shared by the finding detail panel and the Activity tab.
 * Lifted verbatim out of inspector-panel.tsx when that file was split. Also
 * counts with their noun ("3 apps"), for the Insights tab and its panels,
 * and need names as the tables and panels show them.
 */

// The AI writes need names in lowercase, and the UI capitalizes each word with
// CSS, so "ai" would show as "Ai". These go back to capitals first.
const ACRONYMS = ["ai", "adhd", "api", "bmi", "csv", "gps", "ocd", "pcos", "pdf", "sms", "tdee", "ui", "usda"]
const ACRONYM_WORD = new RegExp(`\\b(${ACRONYMS.join("|")})\\b`, "gi")

/** A need name as shown: "a tracker free of forced ai" → "a tracker free of forced AI". */
export function displayName(name: string): string {
  return name.replace(ACRONYM_WORD, word => word.toUpperCase())
}

/** "1 app", "3 apps". Pass the plural for a noun that doesn't just add an s. */
export function plural(n: number, word: string, words = `${word}s`): string {
  return `${n} ${n === 1 ? word : words}`
}

export function formatDate(iso: string | null): string {
  if (!iso) return "—"
  return new Date(iso).toLocaleString("en-US", {
    month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  })
}

/** A calendar day without the time, e.g. "Sep 21, 2026". For review dates. */
export function formatDay(iso: string | null): string {
  if (!iso) return "—"
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
}

export function formatDuration(start: string, end: string | null): string {
  if (!end) return "running…"
  const secs = Math.round((new Date(end).getTime() - new Date(start).getTime()) / 1000)
  if (secs < 60) return `${secs}s`
  return `${Math.floor(secs / 60)}m ${secs % 60}s`
}

/** Capitalized, for where it starts a cell. */
export function formatRelativeDate(iso: string | null): string {
  if (!iso) return "—"
  const date = new Date(iso)
  const now = new Date()
  const days = Math.floor((now.getTime() - date.getTime()) / (1000 * 60 * 60 * 24))
  if (days === 0) return "Today"
  if (days === 1) return "Yesterday"
  if (days < 7) return `${days}d ago`
  if (days < 30) return `${Math.floor(days / 7)}w ago`
  return `${Math.floor(days / 30)}mo ago`
}

/** Each word capitalized, as CSS `capitalize` shows it, for where CSS can't
 *  do it: a tip's mixed text, a document, a word split by a highlight. */
export function titleCase(name: string): string {
  return name.replace(/(^|[\s-])(\p{Ll})/gu, (_, before, letter) => before + letter.toUpperCase())
}
