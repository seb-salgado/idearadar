/**
 * Which reviews a loop's runs read, and what that costs. Only type imports, so
 * it also runs under plain `node` (tests/).
 */
import { countriesOf, ENGLISH } from "./countries.ts"
import type { Limits, PlanCardData, PlanEdit } from "./types.ts"

/** All available in one country, for the price. */
const ALL = 300
const CENTS_PER_REVIEW = 0.18
/** The same, when reviews may be in other languages and are translated first. */
const CENTS_PER_TRANSLATED = 0.2
const CENTS_PER_RUN = 10

/** What a run over this many apps costs, in dollars, as the backend works it
 *  out: rounded once, half up, in whole cents. */
export function estimate(apps: number, limits: Pick<Limits, "max_reviews_per_app" | "countries">): number {
  const countries = countriesOf(limits)
  const cents = countries.every(c => ENGLISH.has(c)) ? CENTS_PER_REVIEW : CENTS_PER_TRANSLATED
  return Math.floor(apps * (limits.max_reviews_per_app ?? ALL * countries.length) * cents + CENTS_PER_RUN + 0.5) / 100
}

/** What an open plan shows: what the server saved, at its price. A pick that's
 *  on its way there shows at once, at the price worked out here. */
export const offerOf = (card: PlanCardData, picked: PlanEdit | null) => {
  const { apps, limits } = { apps: card.apps, limits: card.limits, ...picked }
  return { apps, limits, price: picked ? estimate(apps.length, limits) : card.estimate_usd }
}

export const dollars = (usd: number) => `$${usd.toFixed(2)}`

/** A button's words, with what it costs after them: "Try again ~$1.80". */
export const priced = (label: string, usd: number | null) => usd === null ? label : `${label} ~${dollars(usd)}`

/** The lowest and highest star rating it reads. */
export const starsOf = (limits?: Pick<Limits, "min_stars" | "max_stars"> | null): [number, number] => [limits?.min_stars ?? 1, limits?.max_stars ?? 3]

/** The limits with other stars. A lowest of 1 is left out, as the server saves it. */
export function withStarsOf(current: Limits, [min, max]: [number, number]): Limits {
  const limits = { ...current, max_stars: max, min_stars: min }
  if (min === 1) delete (limits as Limits).min_stars
  return limits
}

/** "1–3★", or "1★" when it's only that one. Drawn with the app's own star. */
export const starsText = (limits?: Pick<Limits, "min_stars" | "max_stars"> | null) => {
  const [min, max] = starsOf(limits)
  return min === max ? `${min}★` : `${min}–${max}★`
}

export const periodLabel = (days: number | null) => days === null ? "All time" : days === 365 ? "Up to 1 year" : days === 1 ? "Up to 1 day" : `Up to ${days} days`
/** The same under a label that says "per app". */
export const capLabel = (cap: number | null) => cap === null ? "All available" : `Up to ${cap}`
export const reviewsLabel = (cap: number | null) => cap === null ? "All available" : `Up to ${cap} per app`

const PERIODS = [30, 90, 180, 365, null]
const CAPS = [50, 100, 200, null]

/** The options, with the value in use among them when it's another one:
 *  config.yaml can hold any. */
function withCurrent<T extends number | null>(options: T[], current: T): T[] {
  if (options.includes(current)) return options
  return [...options, current].sort((a, b) => (a ?? Infinity) - (b ?? Infinity))
}
export const periodOptions = (current: number | null) => withCurrent<number | null>(PERIODS, current)
export const capOptions = (current: number | null) => withCurrent<number | null>(CAPS, current)
