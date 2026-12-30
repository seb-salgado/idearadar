import { test } from "node:test"
import assert from "node:assert/strict"
import { SCORE_TIERS, groupByScore, scoreLabel, scoreGroupKey } from "../lib/opportunity-score.ts"

test("labels every score on the 1–5 scale", () => {
  assert.deepEqual(SCORE_TIERS.map(scoreLabel), ["Very High", "High", "Medium", "Low", "Very Low"])
})

test("null, undefined and off-scale scores read as Unscored", () => {
  assert.equal(scoreLabel(null), "Unscored")
  assert.equal(scoreLabel(undefined), "Unscored")
  assert.equal(scoreLabel(0), "Unscored")
})

const item = (id, score, reviews = 0) => ({ id, score, reviews })
const keys = groups => groups.map(g => g.key)
const ids = group => group.items.map(i => i.id)

test("groups run 5 → 1, then Unscored last, with their score and collapse key", () => {
  const groups = groupByScore([item(1, null), item(2, 1), item(3, 3), item(4, 5), item(5, 2), item(6, 4)])
  assert.deepEqual(keys(groups), ["score:5", "score:4", "score:3", "score:2", "score:1", "score:null"])
  assert.deepEqual(groups.map(g => g.score), [5, 4, 3, 2, 1, null])
  assert.deepEqual(groups.map(ids), [[4], [6], [3], [5], [2], [1]])
})

test("off-scale scores fall in Unscored, so no item is lost between groups", () => {
  const input = [item(1, 0), item(2, 4), item(3, 6), item(4, 2.5), item(5, null), item(6, -1)]
  const groups = groupByScore(input)
  assert.deepEqual(keys(groups), ["score:4", "score:null"])
  assert.deepEqual(ids(groups[1]), [1, 3, 4, 5, 6])
  assert.equal(groups.flatMap(g => g.items).length, input.length)
})

test("empty groups are left out, and nothing in gives nothing out", () => {
  assert.deepEqual(keys(groupByScore([item(1, 1), item(2, 4), item(3, 4)])), ["score:4", "score:1"])
  assert.deepEqual(groupByScore([]), [])
})

test("without a compare, items keep the order they came in", () => {
  const groups = groupByScore([item(1, 5, 2), item(2, 4, 9), item(3, 5, 8), item(4, 5, 1)])
  assert.deepEqual(groups.map(ids), [[1, 3, 4], [2]])
})

test("with a compare, items are sorted by it and ties keep the order they came in", () => {
  // The Findings table: most reviews first.
  const byReviews = (a, b) => b.reviews - a.reviews
  const groups = groupByScore([item(1, 3, 2), item(2, 3, 9), item(3, null, 1), item(4, 3, 2), item(5, 0, 4)], byReviews)
  assert.deepEqual(groups.map(ids), [[2, 1, 4], [5, 3]])
})

test("the input array is left as it was", () => {
  const input = [item(1, 3, 1), item(2, 3, 9), item(3, 5, 4)]
  groupByScore(input, (a, b) => b.reviews - a.reviews)
  assert.deepEqual(input.map(i => i.id), [1, 2, 3])
})

test("a score's group key matches the group groupByScore puts it in", () => {
  for (const score of [5, 4, 3, 2, 1, null, 0, 6, 2.5]) {
    const [group] = groupByScore([{ score }])
    assert.equal(scoreGroupKey(score), group.key)
  }
})
