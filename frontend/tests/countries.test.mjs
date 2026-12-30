import { test } from "node:test"
import assert from "node:assert/strict"
import { LIMITS } from "./fixtures/runs.ts"
import { countriesOf, countryName, findCountries, withCountries } from "../lib/countries.ts"
import { estimate, periodLabel, withStarsOf } from "../lib/limits.ts"

test("the US alone is the default, and is saved as nothing", () => {
  assert.deepEqual(countriesOf(LIMITS), ["us"])
  assert.deepEqual(withCountries({ ...LIMITS, countries: ["it"] }, ["us"]), LIMITS)
  assert.deepEqual(withCountries(LIMITS, ["pt", "us"]), { ...LIMITS, countries: ["us", "pt"] })
})

test("changing the ratings keeps the countries", () => {
  const italy = withCountries(LIMITS, ["it"])
  assert.deepEqual(withStarsOf(italy, [2, 3]), { ...italy, min_stars: 2 })
  assert.deepEqual(withStarsOf(withStarsOf(italy, [2, 3]), [1, 3]), italy)
})

test("countries only cost more when every review is read", () => {
  const three = withCountries(LIMITS, ["us", "gb", "ca"])
  assert.equal(estimate(5, three), estimate(5, LIMITS))
  assert.equal(estimate(5, { ...three, max_reviews_per_app: null }), 8.2)
})

test("other languages add what translating them costs", () => {
  assert.equal(estimate(5, LIMITS), 1)
  assert.equal(estimate(5, withCountries(LIMITS, ["us", "it"])), 1.1)
})

test("a country is found by its name or its code", () => {
  assert.deepEqual(findCountries("ital"), [["it", "Italy"]])
  assert.deepEqual(findCountries("gb"), [["gb", "United Kingdom"]])
  assert.equal(countryName("kr"), "South Korea")
  assert.equal(periodLabel(null), "All time")
})
