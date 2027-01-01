import { test } from "node:test"
import assert from "node:assert/strict"
import { LIMITS } from "./fixtures/runs.ts"
import { withCountries } from "../lib/countries.ts"
import { withStarsOf } from "../lib/limits.ts"
import { editOf } from "../lib/loop-edit.ts"

const app = id => ({ id, name: `App ${id}`, icon_url: null })
const apps = (...ids) => ids.map(app)
const loop = (curated_apps, limits = LIMITS) => ({ curated_apps, limits })

test("nothing changed, nothing to save", () => {
  assert.equal(editOf(loop(["1", "2"]), apps("1", "2"), LIMITS), null)
  assert.equal(editOf(loop(["1", "2"]), apps("2", "1"), LIMITS), null, "an app removed and added again")
})

test("limits that were changed and put back are the same", () => {
  const stars = withStarsOf(withStarsOf(LIMITS, [2, 4]), [1, 3])
  assert.equal(editOf(loop(["1"]), apps("1"), stars), null)
  assert.equal(editOf(loop(["1"]), apps("1"), withCountries(withCountries(LIMITS, ["us", "de"]), ["us"])), null)
  assert.equal(editOf(loop(["1"], { ...LIMITS, min_stars: 1, countries: ["us"] }), apps("1"), LIMITS), null, "the defaults written out")
})

test("only what changed is saved", () => {
  const limits = { ...LIMITS, max_reviews_per_app: 50 }
  assert.deepEqual(editOf(loop(["1"]), apps("1"), limits), { apps: [], limits })
  assert.deepEqual(editOf(loop(["1", "2"]), apps("1"), LIMITS), { apps: [{ what: "remove", id: "2" }], limits: null })
  assert.deepEqual(editOf(loop(["1"]), apps("1", "2"), LIMITS), { apps: [{ what: "add", app: app("2") }], limits: null })
})

test("apps are added first, unless the watchlist is too full for that", () => {
  const order = (had, has) => editOf(loop(had), apps(...has), LIMITS).apps.map(a => a.what)
  assert.deepEqual(order(["1"], ["2"]), ["add", "remove"])
  const full = ["1", "2", "3", "4", "5", "6", "7", "8"]
  assert.deepEqual(order(full, [...full.slice(1), "9"]), ["remove", "add"])
})

test("what was saved already isn't saved again", () => {
  const limits = { ...LIMITS, max_age_days: 30 }
  assert.deepEqual(editOf(loop(["1", "2"]), apps("1", "2"), limits), { apps: [], limits }, "the app got there, the limits didn't")
  assert.equal(editOf(loop(["1", "2"], limits), apps("1", "2"), limits), null)
})
