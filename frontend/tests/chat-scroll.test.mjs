import assert from "node:assert/strict"
import { test } from "node:test"
import { afterScroll, afterTurns, isAtEnd, topFor } from "../lib/chat-scroll.ts"

const user = { role: "user" }, run = { role: "run" }, result = { role: "result" }, reply = { role: "assistant" }

test("a new card is shown whole, or from its top when it doesn't fit", () => {
  // 300 of card and padding below its top: the end shows all of it.
  assert.equal(topFor("card", { height: 1500, view: 600, card: 1200 }), 900)
  // 900 of card in a view of 600: its top, with some room above it.
  assert.equal(topFor("card", { height: 2100, view: 600, card: 1200 }), 1176)
  // Not on screen yet.
  assert.equal(topFor("card", { height: 1300, view: 600, card: null }), 700)
  assert.equal(topFor("end", { height: 2100, view: 600, card: 1200 }), 1500)
  // The first message of a new chat stays at the top.
  assert.equal(topFor("card", { height: 500, view: 600, card: 200 }), 0)
  assert.equal(topFor(null, { height: 2100, view: 600, card: 1200 }), null)
})

test("a card that comes in before the scroll event is heard doesn't stop the following", () => {
  // Put at 700, then the content grew by 300 before the browser said so.
  assert.equal(afterScroll("end", 700, { top: 700, height: 1600, view: 600 }), "end")
  assert.equal(afterScroll("card", 700, { top: 700, height: 1600, view: 600 }), "card")
})

test("reading back up stops the following, and coming back to the end starts it", () => {
  for (const anchor of ["end", "card"]) assert.equal(afterScroll(anchor, 700, { top: 640, height: 1300, view: 600 }), null)
  // Down along a card that's too tall is reading as well.
  assert.equal(afterScroll("card", 1176, { top: 1300, height: 2100, view: 600 }), null)
  assert.equal(afterScroll(null, 700, { top: 660, height: 1300, view: 600 }), null)
  assert.equal(afterScroll(null, 700, { top: 690, height: 1300, view: 600 }), "end")
})

test("what the reader did comes into view, what comes by itself only from the end", () => {
  assert.equal(afterTurns(null, false, [user, run]), "card")
  assert.equal(afterTurns(null, false, [user, reply]), "end")
  assert.equal(afterTurns("end", true, [result]), "end")
  assert.equal(afterTurns("card", true, [result]), "end")
  // Scrolled up, or at the top of a card that's too tall.
  assert.equal(afterTurns(null, false, [result]), null)
  assert.equal(afterTurns("card", false, [result]), "card")
  // The card can come on its own, after the message.
  assert.equal(afterTurns("end", true, [run]), "card")
  assert.equal(afterTurns(null, false, [run]), null)
  assert.equal(afterTurns("end", true, []), "end")
})

test("the end is the end within a line", () => {
  assert.ok(isAtEnd({ top: 690, height: 1300, view: 600 }))
  assert.ok(!isAtEnd({ top: 660, height: 1300, view: 600 }))
})
