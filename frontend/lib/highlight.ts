/**
 * Finds a finding's evidence quotes inside a review so the detail panel can
 * highlight them.
 *
 * Pure, with no imports, so it also runs under plain `node` (tests/).
 */

export interface Segment {
  text: string
  mark: boolean
}

/** Every kind of quote mark, straight or curly, single or double. The analyzer
 *  often swaps one for another (a reviewer's “natural flavors” comes back as
 *  'natural flavors'), so they all match each other. */
const QUOTE_MARK = "['\"‘’“”]"
const QUOTE_MARKS = new RegExp(QUOTE_MARK, "g")

const LETTER_OR_DIGIT = /[\p{L}\p{M}\p{N}]/u

/** Regex source for one quote part. Case and runs of whitespace don't matter,
 *  and all quote marks match each other. A part starting or ending with a
 *  letter or digit only matches at a word edge, so "I" is not found inside
 *  "this" and a part cut off mid-word is not found at all. */
function partPattern(part: string): string {
  const chars = [...part]
  const before = LETTER_OR_DIGIT.test(chars[0]) ? "(?<![\\p{L}\\p{M}\\p{N}])" : ""
  const after = LETTER_OR_DIGIT.test(chars[chars.length - 1]) ? "(?![\\p{L}\\p{M}\\p{N}])" : ""
  const words = part
    .split(/\s+/)
    .map(word => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(QUOTE_MARKS, QUOTE_MARK))
  return before + words.join("\\s+") + after
}

/** Where a quote appears in `text`, as [start, end) ranges, or null when any
 *  part of it is missing. "..." or "…" splits a quote into parts that are
 *  found separately and in order (each after the one before it), since the
 *  analyzer uses it to skip words. Double quotes wrapping a part are ignored. */
export function findQuote(text: string, quote: string): Array<[number, number]> | null {
  const parts = quote
    .split(/\.\.\.|…/)
    .map(p => p.trim().replace(/^["“”]+|["“”]+$/g, "").trim())
    .filter(Boolean)
  if (!parts.length) return null

  const ranges: Array<[number, number]> = []
  let from = 0
  for (const part of parts) {
    const pattern = new RegExp(partPattern(part), "giu")
    pattern.lastIndex = from
    const match = pattern.exec(text)
    if (!match) return null
    from = match.index + match[0].length
    ranges.push([match.index, from])
  }
  return ranges
}

/** Where a short preview of `text` starts so that `words` are in it: at their
 *  sentence, or up to 60 characters before them when that's further back. 0
 *  when the preview would hold them anyway, or they aren't in it. */
export function previewStart(text: string, words: string): number {
  const at = findQuote(text, words)?.[0][0] ?? 0
  if (at <= 60) return 0
  const before = text.slice(0, at)
  const sentence = Math.max(...[...before.matchAll(/[.!?]\s+|\n+/g)].map(m => m.index + m[0].length), 0)
  if (at - sentence <= 60) return sentence
  return before.indexOf(" ", at - 60) + 1 || at
}

/** Splits `text` into plain and highlighted segments for every quote found
 *  in it. Overlapping or touching highlights merge into one. `found[i]` says
 *  whether quotes[i] appears in this text. */
export function highlight(text: string, quotes: string[]): { segments: Segment[]; found: boolean[] } {
  const ranges: Array<[number, number]> = []
  const found = quotes.map(quote => {
    const r = findQuote(text, quote)
    if (r) ranges.push(...r)
    return r !== null
  })
  ranges.sort((a, b) => a[0] - b[0])

  const segments: Segment[] = []
  let pos = 0
  for (const [start, end] of ranges) {
    if (end <= pos) continue
    if (start > pos) segments.push({ text: text.slice(pos, start), mark: false })
    const from = Math.max(start, pos)
    const last = segments[segments.length - 1]
    if (start <= pos && last?.mark) last.text += text.slice(from, end)
    else segments.push({ text: text.slice(from, end), mark: true })
    pos = end
  }
  if (pos < text.length) segments.push({ text: text.slice(pos), mark: false })
  return { segments, found }
}
