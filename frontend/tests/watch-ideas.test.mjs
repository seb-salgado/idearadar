import assert from "node:assert/strict"
import test from "node:test"
import { starsOf, starsText, withStarsOf } from "../lib/limits.ts"
import { DEMO_IDEAS } from "../lib/demo/ideas.ts"
import { IDEAS, tagsFor } from "../lib/watch-ideas.ts"

const tap = (draft, label) => tagsFor(draft).tags.find(t => t.label === label).text
const labels = draft => tagsFor(draft).tags.map(t => t.label)
const lit = draft => tagsFor(draft).tags.filter(t => t.picked).map(t => t.label)

test("tags write the message: a kind, then its apps in the order tapped", () => {
  assert.deepEqual(labels(""), IDEAS.map(i => i.label))
  let draft = tap("", "Running")
  assert.equal(draft, "Running apps")
  for (const app of ["Strava", "Runna", "Nike Run Club"]) draft = tap(draft, app)
  assert.equal(draft, "Running apps like Strava, Runna and Nike Run Club")
  assert.deepEqual(lit(draft), ["Running", "Nike Run Club", "Strava", "Runna"])
})

test("a tap on a lit tag takes out only that one", () => {
  const all = "Running apps like Strava, Runna and Nike Run Club"
  assert.equal(tap(all, "Runna"), "Running apps like Strava and Nike Run Club")
  assert.equal(tap("Running apps like Strava", "Strava"), "Running apps")
  const alone = tap("Running apps like Strava and Runna", "Running")
  assert.equal(alone, "Apps like Strava and Runna")
  assert.deepEqual(lit(alone), ["Strava", "Runna"])
  assert.equal(tap(alone, "Nike Run Club"), "Apps like Strava, Runna and Nike Run Club")
  assert.equal(tap("Apps like Strava", "Strava"), "")
  assert.equal(tap("Running apps", "Running"), "")
})

test("typing narrows the tags, and deleting letter by letter keeps them", () => {
  assert.deepEqual(labels("me"), ["Meditation"])
  for (const all of ["Running apps like Strava, Runna and Nike Run Club", "Apps like Strava and Runna"])
    for (let n = all.length; n >= 0; n--) assert.ok(labels(all.slice(0, n)).length, all.slice(0, n))
})

test("no tags beside your own words, which a tap would replace", () => {
  for (const own of ["Something else", "Running apps for beginners", "Apps like Strava for beginners"]) assert.deepEqual(labels(own), [])
})

test("the demo's ideas work the same way", () => {
  const tagOf = (draft, label) => tagsFor(draft, DEMO_IDEAS).tags.find(t => t.label === label)
  assert.deepEqual(tagsFor("", DEMO_IDEAS).tags.map(t => t.label), DEMO_IDEAS.map(i => i.label))
  const draft = tagOf(tagOf(tagOf("", "Plant care").text, "Planta").text, "Greg").text
  assert.equal(draft, "Plant care apps like Planta and Greg")
  assert.equal(tagOf(draft, "Plant care").text, "Apps like Planta and Greg")
})

test("a range of stars reads as one number when it's only that one", () => {
  const limits = { max_stars: 3, max_age_days: 180, max_reviews_per_app: 100 }
  assert.deepEqual(starsOf(limits), [1, 3])
  assert.equal(starsText(limits), "1–3★")
  assert.equal(starsText(withStarsOf(limits, [1, 1])), "1★")
  assert.equal(starsText(withStarsOf(limits, [2, 3])), "2–3★")
  assert.equal(starsText(withStarsOf(limits, [1, 5])), "1–5★")
  // A lowest of 1 is left out again, as saved limits have it.
  assert.deepEqual(withStarsOf(withStarsOf(limits, [2, 3]), [1, 3]), limits)
})
