import { test } from "node:test"
import assert from "node:assert/strict"
import { byApp, matchesSearch } from "../lib/people.ts"

const NAMES = { 1: "BitePal", 2: "MyFitnessPal", 3: "Cal AI" }
const finding = (id, ...appIds) => ({ id, apps: appIds.map(a => ({ app_id: String(a), app_name: NAMES[a] })) })
const shape = groups => groups.map(g => [g.appName, g.items.map(f => f.id)])

test("a finding is under every app it was found in, the app with the most first", () => {
  const found = [finding(10, 1, 2, 3), finding(11, 2), finding(12, 3)]
  // Cal AI and MyFitnessPal tie, so by name.
  assert.deepEqual(shape(byApp(found)), [["Cal AI", [10, 12]], ["MyFitnessPal", [10, 11]], ["BitePal", [10]]])
})

test("filtered by app, only that app's group is left", () => {
  assert.deepEqual(shape(byApp([finding(10, 1, 2, 3), finding(11, 2)], ["MyFitnessPal"])), [["MyFitnessPal", [10, 11]]])
  assert.equal(byApp([finding(10, 1, 2)], []).length, 2, "a filter with nothing picked yet hides nothing")
})

test("search matches the name or the description, ignoring case and outer spaces", () => {
  const row = { name: "people who feel judged", description: "The raccoon mascot shames them." }
  assert.equal(matchesSearch(row, "  JUDGED "), true)
  assert.equal(matchesSearch(row, "raccoon"), true)
  assert.equal(matchesSearch(row, "barcode"), false)
  assert.equal(matchesSearch(row, ""), true)
})
