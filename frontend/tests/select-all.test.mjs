import { test } from "node:test"
import assert from "node:assert/strict"
import { idsAcross, isSelectAll } from "../lib/select-all.ts"

const press = (key, held = {}) =>
  ({ key, metaKey: false, ctrlKey: false, altKey: false, isComposing: false, ...held })

test("⌘A and Ctrl+A select all, with Caps Lock on too", () => {
  assert.ok(isSelectAll(press("a", { metaKey: true })))
  assert.ok(isSelectAll(press("a", { ctrlKey: true })))
  assert.ok(isSelectAll(press("A", { metaKey: true })))
})

test("other keys don't", () => {
  assert.ok(!isSelectAll(press("a")))
  assert.ok(!isSelectAll(press("k", { metaKey: true })))
  assert.ok(!isSelectAll(press("a", { metaKey: true, altKey: true })))
  assert.ok(!isSelectAll(press("a", { ctrlKey: true, isComposing: true })))
})

test("every group's rows, a row in several groups once", () => {
  const groups = [
    { items: [{ id: 1 }, { id: 2 }] },
    { items: [{ id: 2 }, { id: 3 }] },
  ]
  assert.deepEqual([...idsAcross(groups)], [1, 2, 3])
  assert.equal(idsAcross([]).size, 0)
})
