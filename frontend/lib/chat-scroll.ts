/**
 * What a chat keeps in view. Plain logic with only type imports, so it also
 * runs under plain `node` (tests/).
 */
import type { Turn } from "./types.ts"

/** What stays in view while the chat grows: its end, the newest run's card, or
 *  nothing, once the user scrolled somewhere else. */
export type Anchor = "end" | "card" | null

interface Place { top: number; height: number; view: number }

/** Room above a card that's shown from its top: the gap between messages. */
const ABOVE = 24

export const isAtEnd = ({ top, height, view }: Place) => height - top - view < 24

/** Where to scroll to, or null to stay. The end, which shows all of a new card,
 *  unless the card is too tall for that: then its top, where Stop is. */
export function topFor(anchor: Anchor, { height, view, card }: { height: number; view: number; card: number | null }): number | null {
  if (!anchor) return null
  const end = Math.max(0, height - view)
  return anchor === "card" && card !== null ? Math.max(0, Math.min(end, card - ABOVE)) : end
}

/** After a scroll event. One that says where it was `put` isn't the user's, even when
 *  the chat has grown since: the browser tells it a frame late. */
export function afterScroll(anchor: Anchor, put: number, now: Place): Anchor {
  if (isAtEnd(now)) return anchor ?? "end"
  return Math.abs(now.top - put) <= 1 ? anchor : null
}

/** After new turns. What the user sent or pressed always comes into view, and what
 *  comes by itself only for a reader who was at the end. */
export function afterTurns(anchor: Anchor, atEnd: boolean, added: Pick<Turn, "role">[]): Anchor {
  if (!added.length || (!atEnd && !added.some(t => t.role === "user"))) return anchor
  return added.at(-1)!.role === "run" ? "card" : "end"
}
