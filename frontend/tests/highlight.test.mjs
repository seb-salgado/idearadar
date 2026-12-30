import { test } from "node:test"
import assert from "node:assert/strict"
import { findQuote, highlight, previewStart } from "../lib/highlight.ts"

const marked = ({ segments }) => segments.filter(s => s.mark).map(s => s.text)

test("splits text around a quote", () => {
  assert.deepEqual(highlight("I don't trust anything", ["don't trust"]), {
    segments: [
      { text: "I ", mark: false },
      { text: "don't trust", mark: true },
      { text: " anything", mark: false },
    ],
    found: [true],
  })
})

test("ignores case and runs of whitespace", () => {
  assert.deepEqual(marked(highlight("Brands  PAY\nfor ratings", ["brands pay for"])), ["Brands  PAY\nfor"])
})

test("matches straight and curly apostrophes", () => {
  assert.deepEqual(marked(highlight("I don’t trust it", ["I don't trust"])), ["I don’t trust"])
})

test("an ellipsis splits a quote into parts found separately", () => {
  const text = "A raccoon that tells someone to starve themselves. Honestly it isn't helping them"
  assert.deepEqual(
    marked(highlight(text, ["A raccoon that tells someone to starve themselves...isn't helping"])),
    ["A raccoon that tells someone to starve themselves", "isn't helping"],
  )
})

test("a quote with a missing part is not found and marks nothing", () => {
  assert.deepEqual(highlight("abc", ["abc...xyz"]), { segments: [{ text: "abc", mark: false }], found: [false] })
  assert.equal(findQuote("abc", "abc … xyz"), null)
})

test("overlapping quotes merge into one mark", () => {
  assert.deepEqual(highlight("one two three", ["one two", "two three"]).segments, [{ text: "one two three", mark: true }])
})

test("regex characters in a quote are literal", () => {
  assert.deepEqual(marked(highlight("costs $9.99 (monthly) now", ["$9.99 (monthly)"])), ["$9.99 (monthly)"])
})

test("no quotes or empty text", () => {
  assert.deepEqual(highlight("plain", []), { segments: [{ text: "plain", mark: false }], found: [] })
  assert.deepEqual(highlight("", ["x"]), { segments: [], found: [false] })
})

test("all quote marks match each other", () => {
  assert.deepEqual(marked(highlight("food “natural flavors” are", ["'natural flavors' are"])), ["“natural flavors” are"])
})

test("double quotes wrapping a quote are ignored", () => {
  assert.deepEqual(marked(highlight("I love it", ['"love it"'])), ["love it"])
  assert.deepEqual(marked(highlight("I love it", ["“love it”"])), ["love it"])
})

test("found reports each quote separately", () => {
  assert.deepEqual(highlight("one two", ["one", "zzz", "two"]).found, [true, false, true])
})

test("a quote that is only an ellipsis is not found", () => {
  assert.deepEqual(highlight("abc", ["..."]), { segments: [{ text: "abc", mark: false }], found: [false] })
  assert.deepEqual(highlight("abc", ["…"]).found, [false])
})

test("a split quote's parts match whole words, so \"I\" is not found inside \"This\"", () => {
  const { segments } = highlight("This is fine. I love it", ["I...love it"])
  assert.deepEqual(marked({ segments }), ["I", "love it"])
  assert.deepEqual(segments[0], { text: "This is fine. ", mark: false })
})

test("a part that only appears before the previous part means not found", () => {
  assert.deepEqual(highlight("love it. I", ["I...love it"]).found, [false])
})

test("a short part is not matched inside a longer word that comes first", () => {
  assert.deepEqual(marked(highlight("I tried it, love it", ["I...love it"])), ["I", "love it"])
  assert.deepEqual(
    marked(highlight("I really wish this app worked, but honestly love it", ["I...love it"])),
    ["I", "love it"],
  )
})

test("accented letters count as letters", () => {
  assert.deepEqual(marked(highlight("très élevé ici", ["élevé"])), ["élevé"])
  assert.deepEqual(highlight("très élevé ici", ["lev"]).found, [false])
})

test("a part cut off mid-word is not found", () => {
  assert.deepEqual(highlight("loving it", ["lov"]).found, [false])
  assert.deepEqual(highlight("loving it", ["ing it"]).found, [false])
})

test("a preview starts at the sentence that has the words", () => {
  const long = "This took me a while to write because the app is so slow for me. "
  assert.equal(previewStart("Go Proton Mail. " + long, "proton mail"), 0)
  assert.equal(previewStart(long + "Go Proton Mail.", "proton mail"), long.length)
  assert.equal(previewStart(long + "nothing", "Proton Mail"), 0)
  // A sentence that runs on is cut between two words.
  const run = "word ".repeat(40)
  const from = previewStart(run + "Proton Mail", "Proton Mail")
  assert.ok(from > 0 && run.length - from <= 60 && run[from - 1] === " ")
})
