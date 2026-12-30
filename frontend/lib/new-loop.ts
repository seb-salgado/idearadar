/**
 * The New loop dialog's name, what it sends and whether it can start, and the
 * key that opens it. Plain logic, so it also runs under plain `node` (tests/).
 */
import { shortAppName } from "./search.ts"
import type { Limits, Loop, PlanApp, RepeatValue, StoreApp } from "./types.ts"

/** What POST /api/loops/start takes, besides the price. */
export interface NewLoop {
  name: string
  category: string
  apps: PlanApp[]
  limits: Limits
  schedule: RepeatValue
}

/** Keep in step with MAX_APPS_PER_LOOP in backend/storage.py. */
export const MAX_APPS = 8

type Named = { name: string }

const nameKey = (name: string) => name.trim().toLowerCase()

export const isTaken = (name: string, loops: Named[]) => !!name.trim() && loops.some(l => nameKey(l.name) === nameKey(name))

/** "Chess.com", or "Chess.com and 2 more". One that's taken gets a number. */
export function suggestName(apps: Named[], loops: Named[]): string {
  if (!apps.length) return ""
  const first = shortAppName(apps[0].name)
  const name = apps.length === 1 ? first : `${first} and ${apps.length - 1} more`
  let free = name
  for (let n = 2; isTaken(free, loops); n++) free = `${name} ${n}`
  return free
}

/** Apple's most common genre among the apps, the earliest app's on a tie. */
export function suggestCategory(apps: Pick<StoreApp, "genre">[]): string {
  if (!apps.length) return ""
  const count = new Map<string, number>()
  for (const { genre } of apps) if (genre) count.set(genre, (count.get(genre) ?? 0) + 1)
  const most = Math.max(...count.values())
  // A Map keeps the order they came in. Without any genre: a category can't be blank.
  return ([...count].find(([, n]) => n === most)?.[0] ?? "apps").toLowerCase()
}

/** What Start sends. Nobody is asked for the category, which the agent reads the
 *  reviews with: it comes from the apps. */
export const newLoopOf = (apps: StoreApp[], rest: Pick<NewLoop, "name" | "limits" | "schedule">): NewLoop => ({
  ...rest, category: suggestCategory(apps), apps: apps.map(({ id, name, icon_url }) => ({ id, name, icon_url })),
})

/** `unsure`: an earlier press got no answer, and the loops haven't been read
 *  since, so it may have made one. */
export const canStart = ({ apps, name, limits, unsure }: { apps: StoreApp[]; name: string; limits: Limits | null; unsure: boolean }) =>
  !unsure && apps.length > 0 && apps.length <= MAX_APPS && !!name.trim() && limits !== null

/** The name of a loop that already watches the app. */
export const watchedBy = (app: Pick<StoreApp, "id">, loops: Pick<Loop, "name" | "curated_apps">[]) =>
  loops.find(l => l.curated_apps.includes(app.id))?.name

/** A press of Start that got no answer: the loop may exist all the same. */
export interface Attempt {
  name: string
  /** The loops there were before it. */
  before: number[]
}

/** The attempt a new press goes on from: pressed again under the same name, the
 *  first one can still have made the loop. */
export const sameAttempt = (attempt: Attempt | null, name: string) =>
  attempt && nameKey(attempt.name) === nameKey(name) ? attempt : null

/** What the loops say about an attempt: the loop it made, one by its name that
 *  wasn't there before and has a run, or null for none yet. Undefined when they
 *  can't tell, since they were asked for before it failed (`asked`: the attempt
 *  there was at that time). */
export function outcomeOf<L extends Pick<Loop, "id" | "name" | "latest_run">>(attempt: Attempt | null, asked: Attempt | null, now: L[]): L | null | undefined {
  if (!attempt || attempt !== asked) return undefined
  return now.find(l => l.latest_run && nameKey(l.name) === nameKey(attempt.name) && !attempt.before.includes(l.id)) ?? null
}

/** The key is C, or where C is on a keyboard that types no Latin letters. */
const isC = ({ key, code }: Pick<KeyboardEvent, "key" | "code">) =>
  key.toLowerCase() === "c" || (code === "KeyC" && /^[\p{L}\p{M}]+$/u.test(key) && !/\p{Script=Latin}/u.test(key))

/** Whether a key press opens the dialog: C alone, unless it's being typed or
 *  something else is open. By the letter in either case, for Caps Lock. */
export function opensNewLoop(
  e: Pick<KeyboardEvent, "key" | "code" | "metaKey" | "ctrlKey" | "altKey" | "shiftKey" | "repeat" | "isComposing" | "defaultPrevented" | "target">,
  popupOpen: () => boolean,
): boolean {
  if (!isC(e) || e.defaultPrevented) return false
  if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || e.repeat || e.isComposing) return false
  const at = e.target as Partial<HTMLElement> | null
  if (at?.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(at?.tagName ?? "")) return false
  return !popupOpen()
}
