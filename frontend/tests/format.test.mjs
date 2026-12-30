import { test } from "node:test"
import assert from "node:assert/strict"
import { displayName, formatRelativeDate } from "../lib/format.ts"

test("acronyms in a lowercase need name go back to capitals", () => {
  assert.equal(displayName("a tracker free of forced ai"), "a tracker free of forced AI")
  assert.equal(displayName("log food without ai-generated advice"), "log food without AI-generated advice")
  assert.equal(displayName("see my bmi and tdee"), "see my BMI and TDEE")
})

test("only whole words change", () => {
  assert.equal(displayName("help with daily aims and guidance"), "help with daily aims and guidance")
  assert.equal(displayName("build a quick plan"), "build a quick plan")
})

test("a relative date starts its cell with a capital", () => {
  const ago = days => formatRelativeDate(new Date(Date.now() - days * 86_400_000 - 1000).toISOString())
  assert.deepEqual([0, 1, 2, 8, 65].map(ago), ["Today", "Yesterday", "2d ago", "1w ago", "2mo ago"])
})
