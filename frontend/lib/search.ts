/**
 * The ⌘K palette's pure helpers: bolding the match, and the list of recently
 * opened findings. No React, so it also runs under plain `node` (tests/).
 */

import type { Segment } from "./highlight.ts"
import { matchesSearch } from "./people.ts"

/** Splits `text` around every occurrence of `query`, any case. A blank query
 *  marks nothing. */
export function matchSegments(text: string, query: string): Segment[] {
  const q = query.trim().toLowerCase()
  if (!q) return [{ text, mark: false }]
  const lower = text.toLowerCase()
  const segments: Segment[] = []
  let pos = 0
  for (let at = lower.indexOf(q); at >= 0; at = lower.indexOf(q, at + q.length)) {
    if (at > pos) segments.push({ text: text.slice(pos, at), mark: false })
    segments.push({ text: text.slice(at, at + q.length), mark: true })
    pos = at + q.length
  }
  if (pos < text.length) segments.push({ text: text.slice(pos), mark: false })
  return segments
}

/** How many recently opened findings are kept. */
export const RECENT_LIMIT = 5

/** `ids` with `id` moved to the front, at most RECENT_LIMIT long. */
export function pushRecent(ids: number[], id: number): number[] {
  return [id, ...ids.filter(i => i !== id)].slice(0, RECENT_LIMIT)
}

// Not "idearadar:recent-findings": ids saved there before 2026-12-21 were one per
// app, and would now open other findings.
const RECENT_KEY = "idearadar:recent-merged-findings"

/** The findings opened most recently, newest first. Kept in this browser only: a
 *  convenience, so an empty or blocked storage just means an empty list. */
export function readRecent(): number[] {
  try {
    const ids = JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]")
    return Array.isArray(ids) ? ids.filter(i => Number.isInteger(i)) : []
  } catch {
    return []
  }
}

export function rememberOpened(id: number) {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(pushRecent(readRecent(), id)))
  } catch {
    // Storage blocked (private window, cleared site data): nothing to remember.
  }
}

// Words an App Store name uses to say what an app does, not what it's called.
// Keep in step with _GENERIC_WORDS in backend/storage.py.
const GENERIC_WORDS = new Set((
  "& a ai alcohol and app baby calorie calories carb counter daily diary diet drink drinking email encrypted fasting " +
  "fitness food for free habit health journal keto log logger loss macro macros meal my newborn " +
  "nutrition planner quit recovery scanner sleep sober sobriety the timer tracker weight"
).split(" "))

const wordsOf = (text: string) => text.split(/\s+/).filter(Boolean)
const isGeneric = (word: string) => GENERIC_WORDS.has(word.toLowerCase().replace(/^[,.!]+|[,.!]+$/g, ""))

/** An App Store name without its tagline: "Cal AI - Calorie Tracker" →
 *  "Cal AI". The tagline can also come first ("Calorie Counter - MyNetDiary"
 *  → "MyNetDiary") or follow with no mark between them ("Loosid Recovery &
 *  Sober App" → "Loosid"). A name with no brand to find is kept whole. */
export function shortAppName(name: string): string {
  const parts = name.split(/\s[-–—|]\s|:\s/).map(p => p.trim()).filter(Boolean)
  if (!parts.length) return name
  const words = wordsOf(parts[0])
  if (parts.length > 1 && words.every(isGeneric)) {
    // A tagline first. The brand is a later part with no such word in it.
    return parts.slice(1).find(p => wordsOf(p).length <= 2 && !wordsOf(p).some(isGeneric)) ?? parts[0]
  }
  if (parts.length === 1 && words[words.length - 1].toLowerCase() === "app") {
    const end = words.findLastIndex(w => !isGeneric(w)) + 1
    return words.slice(0, end).join(" ") || parts[0]
  }
  return parts[0]
}

/** The apps of every watchlist, each once: the first of each, then the second of
 *  each, so the few that fit on ⌘K's row aren't all from one. */
export function appsAcross(
  loops: Array<{ curated_apps: string[]; app_names: Record<string, string> }>,
): Array<{ app_id: string; app_name: string }> {
  const apps = new Map<string, string>()
  const most = Math.max(0, ...loops.map(l => l.curated_apps.length))
  for (let n = 0; n < most; n++) {
    for (const { curated_apps, app_names } of loops) {
      const id = curated_apps[n]
      if (id !== undefined && !apps.has(id)) apps.set(id, app_names[id] ?? id)
    }
  }
  return Array.from(apps, ([app_id, app_name]) => ({ app_id, app_name }))
}

interface Searchable {
  name: string
  description: string
  apps: Array<{ app_name: string; source_reviews: Array<{ body: string | null }> }>
}

/** Whether the search results page lists a finding for these words: by its name or
 *  description, an app's short name, or one of its reviews.
 *  Keep in step with _matches in backend/storage.py. */
export function matchesAnywhere(finding: Searchable, search: string): boolean {
  const q = search.trim().toLowerCase()
  return matchesSearch(finding, q) || finding.apps.some(a =>
    shortAppName(a.app_name).toLowerCase().includes(q) || a.source_reviews.some(r => (r.body ?? "").toLowerCase().includes(q)))
}

/** How many characters of a quote fit in `width` as “text…”, or all of them
 *  when “text” fits whole. `measure(run, bold)` is a run's width; the bold
 *  runs are the matches. Cut in code rather than by CSS so the closing mark
 *  sits right after the ellipsis: CSS leaves the unused space between them. */
export function fitQuote(
  segments: Segment[], width: number, measure: (run: string, bold: boolean) => number,
): number {
  const total = segments.reduce((n, s) => n + s.text.length, 0)
  const widthOf = (n: number, tail: string) =>
    measure("“", false) + measure(tail, false) +
    cutSegments(segments, n).reduce((w, s) => w + measure(s.text, s.mark), 0)
  if (widthOf(total, "”") <= width) return total
  let lo = 0
  let hi = total
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2)
    if (widthOf(mid, "…”") <= width) lo = mid
    else hi = mid - 1
  }
  return lo
}

/** The first `n` characters of `segments`, without trailing spaces. */
export function cutSegments(segments: Segment[], n: number): Segment[] {
  const out: Segment[] = []
  let left = n
  for (const s of segments) {
    if (left <= 0) break
    out.push({ text: s.text.slice(0, left), mark: s.mark })
    left -= s.text.length
  }
  const last = out[out.length - 1]
  if (last) last.text = last.text.trimEnd()
  return out.filter(s => s.text)
}
