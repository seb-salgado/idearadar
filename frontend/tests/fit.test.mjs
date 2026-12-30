import { test } from "node:test"
import assert from "node:assert/strict"
import { chipsThatFit, fitWidths } from "../lib/fit.ts"

const sum = widths => Object.values(widths).reduce((a, b) => a + b, 0)

test("unmet need is as wide as its longest name, and Description gives way", () => {
  assert.deepEqual(fitWidths(1000, ["name", "app"], true, 420), { name: 420, app: 290, description: 290 })
})

test("Found in and Description shrink before a name is cut", () => {
  assert.deepEqual(fitWidths(700, ["name", "app"], true, 420), { name: 420, app: 160, description: 120 })
  assert.deepEqual(fitWidths(630, ["name", "app"], true, 420), { name: 420, app: 110, description: 100 })
  assert.deepEqual(fitWidths(500, ["name", "app"], true, 420), { name: 294, app: 110, description: 96 })
})

test("the columns fill the box, until their floors", () => {
  for (const room of [400, 555, 777, 1234]) assert.equal(sum(fitWidths(room, ["name", "app"], true, 431.4)), room)
  assert.equal(fitWidths(200, ["name", "app"], true, 431).name, 150)
})

test("without Description, unmet need takes the rest", () => {
  assert.deepEqual(fitWidths(1000, ["name", "app"], false, 420), { name: 710, app: 290 })
})

test("the +N stays on the chips' row, counting one more when it wouldn't fit", () => {
  const chips = [60, 115, 160, 140]
  assert.equal(chipsThatFit(chips, 5, 30, 6, 540), 4)
  assert.equal(chipsThatFit(chips, 5, 30, 6, 500), 3)
  // Nothing left out, so no +N to make room for.
  assert.equal(chipsThatFit(chips, 4, 30, 6, 500), 4)
  assert.equal(chipsThatFit(chips, 5, 30, 6, 40), 1)
  assert.equal(chipsThatFit([], 0, 30, 6, 500), 0)
})
