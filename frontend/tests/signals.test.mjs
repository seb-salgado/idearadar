import { test } from "node:test"
import assert from "node:assert/strict"
import { HARD_TO_FIX_LABELS, signalText } from "../lib/signals.ts"

test("drops the [n] review number and the wrapping quote marks", () => {
  assert.equal(signalText('"Just get myfitnesspal" [6]'), "Just get myfitnesspal")
  assert.equal(signalText('[3] "useless without this"'), "useless without this")
  assert.equal(signalText("“curly quotes” [12]"), "curly quotes")
})

test("keeps inner quote marks when there is more than one quote", () => {
  assert.equal(signalText('"a" [1], "b" [2]'), '"a", "b"')
})

test("null, empty and marker-only values become null", () => {
  assert.equal(signalText(null), null)
  assert.equal(signalText(undefined), null)
  assert.equal(signalText(""), null)
  assert.equal(signalText("  [2] "), null)
})

test("has a plain label for every hard-to-fix test", () => {
  for (const key of ["business_model", "data_ops", "cross_app", "different_user", "none"]) {
    assert.ok(HARD_TO_FIX_LABELS[key], key)
  }
})
