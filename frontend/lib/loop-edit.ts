/**
 * What was changed on a watchlist's card before running it. Only type imports,
 * so it also runs under plain `node` (tests/).
 */
import { countriesOf } from "./countries.ts"
import { starsOf } from "./limits.ts"
import { MAX_APPS } from "./new-loop.ts"
import type { Limits, Loop, PlanApp } from "./types.ts"

export interface LoopEdit {
  /** In the order to save them. */
  apps: Array<{ what: "add"; app: PlanApp } | { what: "remove"; id: string }>
  /** Null when they're the same. */
  limits: Limits | null
}

/** Whether both read the same reviews, however they're written down. */
const sameLimits = (a: Limits, b: Limits) => {
  const key = (l: Limits) => JSON.stringify([starsOf(l), l.max_age_days, l.max_reviews_per_app, countriesOf(l)])
  return key(a) === key(b)
}

/** What has to be saved for the loop to be as the card shows it, or null for
 *  nothing. Worked out from the loop as it is now, so what's saved already
 *  isn't saved again. */
export function editOf(loop: Pick<Loop, "curated_apps" | "limits">, apps: PlanApp[], limits: Limits): LoopEdit | null {
  const add = apps.filter(a => !loop.curated_apps.includes(a.id)).map(app => ({ what: "add" as const, app }))
  const remove = [...new Set(loop.curated_apps)].filter(id => !apps.some(a => a.id === id)).map(id => ({ what: "remove" as const, id }))
  // Added first when there's room, so it isn't left without apps if the rest fails.
  const room = loop.curated_apps.length + add.length <= MAX_APPS
  const changed = sameLimits(loop.limits, limits) ? null : limits
  return add.length || remove.length || changed ? { apps: room ? [...add, ...remove] : [...remove, ...add], limits: changed } : null
}
