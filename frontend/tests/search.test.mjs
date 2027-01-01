import { test } from "node:test"
import assert from "node:assert/strict"
import { appsAcross, cutSegments, fitQuote, matchesAnywhere, matchSegments, pushRecent, RECENT_LIMIT, shortAppName } from "../lib/search.ts"

const marked = segments => segments.filter(s => s.mark).map(s => s.text)

test("bolds every match in any case, keeping the text's own case", () => {
  assert.deepEqual(matchSegments("Log without streaks, Streak!", "STREAK"), [
    { text: "Log without ", mark: false },
    { text: "streak", mark: true },
    { text: "s, ", mark: false },
    { text: "Streak", mark: true },
    { text: "!", mark: false },
  ])
})

test("a blank query marks nothing", () => {
  assert.deepEqual(matchSegments("streak", "  "), [{ text: "streak", mark: false }])
})

test("a match at either end leaves no empty segment", () => {
  assert.deepEqual(marked(matchSegments("streak", "streak")), ["streak"])
  assert.equal(matchSegments("streak", "streak").length, 1)
})

test("recent: newest first, no repeats, capped", () => {
  assert.deepEqual(pushRecent([1, 2, 3], 2), [2, 1, 3])
  const many = Array.from({ length: RECENT_LIMIT }, (_, i) => i)
  assert.equal(pushRecent(many, 99).length, RECENT_LIMIT)
  assert.equal(pushRecent(many, 99)[0], 99)
})

test("app chips drop the App Store tagline", () => {
  assert.equal(shortAppName("Cal AI - Calorie Tracker"), "Cal AI")
  assert.equal(shortAppName("MyFitnessPal: Calorie Counter"), "MyFitnessPal")
  assert.equal(shortAppName("Sunflower – Sober Tracker"), "Sunflower")
  assert.equal(shortAppName("I Am Sober"), "I Am Sober")
  assert.equal(shortAppName("Calorie Counter by FatSecret"), "Calorie Counter by FatSecret")
})

test("finds the brand when the tagline comes first or runs on from it", () => {
  assert.equal(shortAppName("Calorie Counter - MyNetDiary"), "MyNetDiary")
  assert.equal(shortAppName("Food Calorie Tracker: BitePal"), "BitePal")
  assert.equal(shortAppName("Loosid Recovery & Sober App"), "Loosid")
  assert.equal(shortAppName("Encrypted Email - Proton Mail"), "Proton Mail")
  assert.equal(shortAppName("Nomo -  Sobriety Clocks"), "Nomo")
  // No brand to find, so the name stays as it was.
  assert.equal(shortAppName("Calorie Counter - Fast & Easy"), "Calorie Counter")
  assert.equal(shortAppName("Sober App"), "Sober App")
})

// One unit per character, bold ones twice as wide.
const mono = (run, bold) => run.length * (bold ? 2 : 1)

test("a quote that fits keeps every character", () => {
  const segs = matchSegments("abc streak", "streak")
  // “ + 4 plain + 12 bold + ” = 18
  assert.equal(fitQuote(segs, 18, mono), 10)
})

test("a quote that doesn't fit is cut to leave room for …”", () => {
  const segs = matchSegments("abcdefghij", "zz")
  // “ + n + …” <= 8  →  n = 5
  assert.equal(fitQuote(segs, 8, mono), 5)
  assert.deepEqual(cutSegments(segs, 5), [{ text: "abcde", mark: false }])
})

test("cutting drops trailing spaces and empty runs", () => {
  const segs = matchSegments("ab streak", "streak")
  assert.deepEqual(cutSegments(segs, 3), [{ text: "ab", mark: false }])
  assert.deepEqual(cutSegments(segs, 5), [{ text: "ab ", mark: false }, { text: "st", mark: true }])
})

test("results match a finding by its name, description, apps and reviews", () => {
  const finding = {
    name: "A forecast to trust", description: "Two apps disagree.",
    apps: [{ app_name: "CARROT Weather: Alerts & Radar", source_reviews: [{ body: null }, { body: "It won't SYNC." }] }],
  }
  for (const words of ["trust", "disagree", "carrot weather", " sync ", ""]) assert.equal(matchesAnywhere(finding, words), true, words)
  // Not by an app's tagline, which the page doesn't show.
  for (const words of ["radar", "barcode"]) assert.equal(matchesAnywhere(finding, words), false, words)
})

test("every watchlist's apps, each once, taking turns", () => {
  const loops = [
    { curated_apps: ["1", "2", "3"], app_names: { 1: "A", 2: "B", 3: "C" } },
    { curated_apps: ["4", "1"], app_names: { 4: "D", 1: "A" } },
    { curated_apps: [], app_names: {} },
  ]
  assert.deepEqual(appsAcross(loops).map(a => a.app_name), ["A", "D", "B", "C"])
  assert.deepEqual(appsAcross([]), [])
})
