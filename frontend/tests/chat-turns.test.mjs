import { test } from "node:test"
import assert from "node:assert/strict"
import { groupTurns, hear, openAnswers, openChoices, planOf, unused } from "../lib/chat-turns.ts"
import { problemOf, Refused, refusedBy, UNREACHABLE } from "../lib/refused.ts"
import { focusAfter } from "../lib/focus-after.ts"
import { CHOICES, REFUSED, REPLIES, RUNS, TURNS } from "./fixtures/runs.ts"

const says = choices => ({ ...REPLIES.done, choices })

test("one answer takes every button under a message away", () => {
  assert.equal(openChoices(CHOICES.readNow).length, 2)
  assert.deepEqual(openChoices(CHOICES.answered), [])
})

test("each button under a result goes when it's used", () => {
  const [retry, regroup] = CHOICES.both
  assert.deepEqual(unused([{ ...retry, used: true }, regroup]), [regroup])
})

test("answers sit above the message box only while they're the last thing said", () => {
  assert.deepEqual(openAnswers([says(CHOICES.reply)]), CHOICES.reply)
  assert.deepEqual(openAnswers([says(CHOICES.reply), { role: "user", text: "Something else" }]), [])
  assert.deepEqual(openAnswers([says(CHOICES.readNow)]), [])
  assert.deepEqual(openAnswers([]), [])
  assert.deepEqual(openChoices(CHOICES.reply), [])
})

test("a run finds the plan that started it", () => {
  for (const [run, card] of [[RUNS.gapsEmpty, "c_7f3a"], [RUNS.finished, "c_2b10"]]) {
    const plan = planOf(TURNS, run.id)
    assert.equal(plan?.card_id, card)
    assert.equal(run.chat.card_id, card)
    assert.deepEqual(plan.apps.map(a => a.id).sort(), run.apps.map(a => a.app_id).sort())
    const { choices } = TURNS.find(t => t.role === "result" && t.run_id === run.id)
    assert.equal(choices.some(c => c.kind === "retry"), run.result.retry !== null)
  }
  assert.equal(planOf(TURNS, "another"), undefined)
})

test("what's said in one go is one turn", () => {
  assert.deepEqual(groupTurns(TURNS, t => t.role === "user").map(g => [g.first, g.items.length]), [[0, 1], [1, 1], [2, 1], [3, 2], [5, 1], [6, 1], [7, 1], [8, 2]])
})

test("a refusal is in the server's words, with the loop and the run in the way", () => {
  const err = refusedBy(409, { detail: REFUSED })
  assert.ok(err instanceof Refused)
  assert.deepEqual(problemOf(err), { text: REFUSED.message, loopId: 5, runId: REFUSED.run_id })
  assert.equal(problemOf(refusedBy(409, { detail: { ...REFUSED, code: "loop_full" } })).loopId, null)
  assert.equal(problemOf(refusedBy(400, { detail: "Plain words" })).text, "Plain words")
  assert.equal(problemOf(refusedBy(500, null)).text, "Something went wrong (500).")
})

test("no answer at all is the server being away", () => {
  assert.equal(problemOf(new TypeError("Failed to fetch")).text, UNREACHABLE)
})

test("every run in the samples has its own id", () => {
  const ids = Object.values(RUNS).map(r => r.id)
  assert.equal(new Set(ids).size, ids.length)
})

test("an outdated approval brings the updated chat along", () => {
  const chat = { id: 4, title: "Calories", turns: TURNS }
  const err = refusedBy(409, { detail: { ...REFUSED, code: "card_outdated", chat } })
  assert.equal(err.detail.chat, chat)
})

test("a screen reader hears what's said while a chat is open, once", () => {
  const words = id => id === "r1" ? "I read 43 reviews." : null
  const start = hear(null, [REPLIES.done, { role: "result", run_id: "old", choices: [] }, REPLIES.pending], words)
  assert.equal(start.words, "")
  // The one it was waiting for.
  const turns = [REPLIES.done, { role: "result", run_id: "old", choices: [] }, REPLIES.searched]
  const answered = hear(start.heard, turns, words)
  assert.equal(answered.words, REPLIES.searched.text)
  assert.equal(hear(answered.heard, turns, words), null, "a poll that brings nothing new")
  assert.equal(hear(answered.heard, turns, () => "Its run came in late"), null, "an old result")
  // A result waits for its run.
  const more = [...turns, { role: "result", run_id: "r1", choices: [] }]
  assert.equal(hear(answered.heard, more, () => null), null)
  assert.equal(hear(answered.heard, more, words).words, "I read 43 reviews.")
  assert.equal(hear(answered.heard, [...turns, REPLIES.failed], words).words, REPLIES.failed.error.message)
  assert.equal(hear(answered.heard, [...turns, { role: "user", text: "Hi" }, REPLIES.pending], words), null)
})

test("the cursor goes to the message box of the chat it was asked in, or stays", () => {
  const [body, button, composer, other] = [1, 2, 3, 4].map(n => ({ n, isConnected: true }))
  const base = { sameChat: true, worked: true, toComposer: true, from: button, now: body, body, composer }
  assert.equal(focusAfter(base), composer)
  assert.equal(focusAfter({ ...base, sameChat: false }), null, "another chat is open now")
  assert.equal(focusAfter({ ...base, now: other }), null, "it's in use elsewhere")
  assert.equal(focusAfter({ ...base, worked: false }), button)
  assert.equal(focusAfter({ ...base, worked: false, from: { isConnected: false } }), composer, "the button went away")
  assert.equal(focusAfter({ ...base, toComposer: false }), null)
})
