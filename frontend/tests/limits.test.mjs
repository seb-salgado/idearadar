import { test } from "node:test"
import assert from "node:assert/strict"
import { LIMITS, plan } from "./fixtures/runs.ts"
import { capOptions, dollars, estimate, offerOf, periodLabel, periodOptions, priced, reviewsLabel } from "../lib/limits.ts"

const cost = (apps, cap) => dollars(estimate(apps, { max_reviews_per_app: cap }))

test("a run's price, as the contract gives it", () => {
  assert.equal(cost(5, 100), "$1.00")
  assert.equal(cost(1, 100), "$0.28")
  assert.equal(cost(5, 200), "$1.90")
  assert.equal(cost(5, null), "$2.80", "all available counts as 300")
  assert.equal(cost(0, 100), "$0.10", "the fixed part alone")
})

test("a plan shows the server's price, and works one out only while a pick is on its way", () => {
  const card = plan({ estimate_usd: 1.77 })
  assert.deepEqual(offerOf(card, null), { apps: card.apps, limits: LIMITS, price: 1.77 })
  const next = { ...LIMITS, max_reviews_per_app: 50 }
  assert.deepEqual(offerOf(card, { limits: next }), { apps: card.apps, limits: next, price: 0.55 })
  const one = card.apps.slice(0, 1)
  assert.deepEqual(offerOf(card, { apps: one }), { apps: one, limits: LIMITS, price: estimate(1, LIMITS) })
  // The answer comes in as a new card.
  assert.deepEqual(offerOf({ ...card, limits: next, estimate_usd: 1.2 }, null), { apps: card.apps, limits: next, price: 1.2 })
})

test("half a cent rounds up", () => {
  assert.equal(cost(1, 25), "$0.15")
  assert.equal(cost(1, 75), "$0.24")
  assert.equal(cost(5, 25), "$0.33")
  assert.equal(cost(1, 33), "$0.16")
})

test("a price goes after a button's words, with a tilde", () => {
  assert.equal(priced("Try again", 1.8), "Try again ~$1.80")
  assert.equal(priced("Not now", null), "Not now")
})

test("the options are the suggested ones, plus the one in use", () => {
  assert.deepEqual(periodOptions(180), [30, 90, 180, 365, null])
  assert.deepEqual(periodOptions(120), [30, 90, 120, 180, 365, null])
  assert.deepEqual(capOptions(null), [50, 100, 200, null])
  assert.deepEqual(capOptions(75), [50, 75, 100, 200, null])
  assert.deepEqual(capOptions(400), [50, 100, 200, 400, null])
})

test("the limits in words", () => {
  assert.deepEqual([30, 365, 120, 1].map(periodLabel), ["Up to 30 days", "Up to 1 year", "Up to 120 days", "Up to 1 day"])
  assert.deepEqual([100, null].map(reviewsLabel), ["Up to 100 per app", "All available"])
})
