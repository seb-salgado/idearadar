import { test } from "node:test"
import assert from "node:assert/strict"
import { scoreReason } from "../lib/score-reason.ts"

const row = ({ apps = 1, reviews = 3, test: hard = "none", counter = null, ...rest } = {}) => ({
  score: 2, claude_score: 2, review_count: reviews, apps: Array(apps).fill({}),
  score_signals: { hard_to_fix: { test: hard, why: "" }, counter_evidence: counter }, ...rest,
})

test("something the apps could fix", () => {
  assert.equal(scoreReason(row({ apps: 4 })), "Four apps have this problem, but they could fix it themselves.")
  assert.equal(scoreReason(row()), "It only came up in one app, which could fix it.")
  assert.equal(scoreReason(row({ reviews: 1 })), "Only one review mentions it, and this app could fix it.")
})

test("something hard to fix", () => {
  assert.equal(scoreReason(row({ apps: 3, test: "business_model" })),
    "Three apps have this problem, and fixing it would hurt how they make money.")
  assert.equal(scoreReason(row({ apps: 3, test: "different_user" })),
    "Three apps have this problem, and none of them is built for these people.")
  assert.equal(scoreReason(row({ test: "different_user" })), "This app is built for other people, but it only came up in one app.")
  assert.equal(scoreReason(row({ reviews: 1, test: "data_ops" })),
    "Fixing it takes something this app doesn't have, but only one review mentions it.")
})

test("says so when a solution may already exist", () => {
  assert.equal(scoreReason(row({ apps: 2, test: "business_model", counter: '"Anki" [3]' })),
    "Fixing it would hurt how these apps make money, but a solution may already exist.")
})

test("nothing to say without signals, without a score, or for the user's own level", () => {
  assert.equal(scoreReason(row({ score_signals: null })), null)
  assert.equal(scoreReason(row({ score: null, claude_score: null })), null)
  assert.equal(scoreReason(row({ score: 4 })), null)
  assert.equal(scoreReason(row({ test: "something_new" })), null)
})
