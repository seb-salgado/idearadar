import { test } from "node:test"
import assert from "node:assert/strict"
import { pathOf, placeOf } from "../lib/place.ts"

test("every place has an address that leads back to it", () => {
  for (const place of [
    { kind: "home" }, { kind: "chat", id: null }, { kind: "chat", id: 4 },
    { kind: "loop", id: 5, tab: "findings" }, { kind: "loop", id: 5, tab: "charts" }, { kind: "loop", id: 5, tab: "activity" },
  ]) assert.deepEqual(placeOf(pathOf(place)), place)
})

test("an address the app doesn't have leads nowhere", () => {
  for (const path of ["/loops", "/loops/new", "/loops/5/runs", "/loops/5/activity/2", "/chats", "/chats/x", "/nope"])
    assert.equal(placeOf(path), null, path)
})
