/**
 * Display labels for opportunity potential, and the Findings table's grouping
 * by it. The underlying 1–5 score and its
 * rubric are unchanged: 5 comes from cross-app grouping.
 *
 * Pure, with no imports, so it also runs under plain `node` (tests/).
 */

export const SCORE_LABELS: Record<number, string> = {
  5: "Very High",
  4: "High",
  3: "Medium",
  2: "Low",
  1: "Very Low",
}

/** Tiers in display order, strongest first. Null ("Unscored") is handled separately. */
export const SCORE_TIERS = [5, 4, 3, 2, 1] as const

export function scoreLabel(score: number | null | undefined): string {
  if (score == null) return "Unscored"
  return SCORE_LABELS[score] ?? "Unscored"
}

/** One section of a table grouped by opportunity potential. `key` is also the
 *  collapse key (`score:4`, `score:null`). */
export interface ScoreGroup<T> {
  key: string
  score: number | null
  items: T[]
}

/** Items grouped by opportunity potential, as the Findings table
 *  shows them: tiers 5 → 1, then Unscored, leaving out empty groups.
 *  Inside a group items keep the order they came in, or are sorted by
 *  `compare` when given (a stable sort, so ties keep it). The input is left
 *  as it was. */
/** The collapse key of the group a score lands in: `score:5` … `score:1`,
 *  or `score:null` for Unscored and anything off the scale. */
export function scoreGroupKey(score: number | null): string {
  const tiers: readonly number[] = SCORE_TIERS
  return score != null && tiers.includes(score) ? `score:${score}` : "score:null"
}

export function groupByScore<T extends { score: number | null }>(
  items: T[],
  compare?: (a: T, b: T) => number,
): ScoreGroup<T>[] {
  const groups: ScoreGroup<T>[] = []
  const add = (key: string, score: number | null, inGroup: T[]) => {
    if (!inGroup.length) return
    if (compare) inGroup.sort(compare)
    groups.push({ key, score, items: inGroup })
  }
  for (const tier of SCORE_TIERS) add(scoreGroupKey(tier), tier, items.filter(i => i.score === tier))
  // Anything off the scale counts as Unscored, matching scoreLabel, so no
  // item can fall between the groups.
  const tiers: readonly number[] = SCORE_TIERS
  add(scoreGroupKey(null), null, items.filter(i => i.score == null || !tiers.includes(i.score)))
  return groups
}
