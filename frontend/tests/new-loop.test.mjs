import { test } from "node:test"
import assert from "node:assert/strict"
import { canStart, isTaken, newLoopOf, opensNewLoop, outcomeOf, sameAttempt, suggestCategory, suggestName, watchedBy } from "../lib/new-loop.ts"
import { LIMITS } from "./fixtures/runs.ts"

const app = (name, genre = "Games", id = name) => ({ id, name, maker: null, icon_url: null, genre })
const loop = (id, name, extra = {}) => ({ id, name, curated_apps: [], latest_run: null, ...extra })
const CHESS = app("Chess.com - Play and Learn")

test("the name follows the apps", () => {
  assert.equal(suggestName([], []), "")
  assert.equal(suggestName([CHESS], []), "Chess.com")
  assert.equal(suggestName([CHESS, app("Lichess")], []), "Chess.com and 1 more")
  assert.equal(suggestName([CHESS, app("Lichess"), app("Duolingo")], []), "Chess.com and 2 more")
})

test("a taken name gets a number, compared as the server does", () => {
  assert.equal(suggestName([CHESS], [loop(1, " chess.COM ")]), "Chess.com 2")
  assert.equal(suggestName([CHESS], [loop(1, "Chess.com"), loop(2, "Chess.com 2")]), "Chess.com 3")
  assert.ok(isTaken(" CHESS.com", [loop(1, "Chess.com")]))
  assert.ok(!isTaken("Chess", [loop(1, "Chess.com")]))
  assert.ok(!isTaken(" ", [loop(1, "Chess.com")]))
})

test("the category is the most common genre, the earliest app's on a tie", () => {
  assert.equal(suggestCategory([]), "")
  assert.equal(suggestCategory([app("a", "Music"), app("b"), app("c")]), "games")
  assert.equal(suggestCategory([app("a", "Music"), app("b")]), "music")
  assert.equal(suggestCategory([app("a", null), app("b", "Health & Fitness")]), "health & fitness")
  assert.equal(suggestCategory([app("a", null)]), "apps", "never blank, which the server refuses")
})

test("what's sent has the apps' category, which nobody types", () => {
  const rest = { name: "Chess", limits: LIMITS, schedule: "weekly" }
  assert.deepEqual(newLoopOf([CHESS, app("Lichess")], rest), {
    ...rest, category: "games",
    apps: [{ id: CHESS.id, name: CHESS.name, icon_url: null }, { id: "Lichess", name: "Lichess", icon_url: null }],
  })
  assert.equal(newLoopOf([app("a", null)], rest).category, "apps")
})

test("it can start with an app, a name and limits", () => {
  const all = { apps: [CHESS], name: "Chess", limits: LIMITS, unsure: false }
  assert.ok(canStart(all))
  for (const without of [{ apps: [] }, { name: " " }, { limits: null }, { unsure: true }]) assert.ok(!canStart({ ...all, ...without }))
  assert.ok(!canStart({ ...all, apps: Array.from({ length: 9 }, (_, i) => app(`a${i}`)) }))
})

test("the loop that already watches an app", () => {
  const loops = [loop(1, "Sleep", { curated_apps: ["5"] }), loop(2, "Chess", { curated_apps: ["7"] })]
  assert.equal(watchedBy({ id: "7" }, loops), "Chess")
  assert.equal(watchedBy({ id: "8" }, loops), undefined)
})

const running = { latest_run: { id: "r", state: "running" } }

test("without an answer, only a new loop by that name with a run counts", () => {
  const old = loop(1, "Chess", running)
  const attempt = { name: "Chess", before: [1] }
  assert.equal(outcomeOf(attempt, attempt, [old, loop(2, "chess", running)])?.id, 2)
  assert.equal(outcomeOf(attempt, attempt, [old]), null, "it was there before")
  assert.equal(outcomeOf(attempt, attempt, [old, loop(2, "Chess")]), null, "no run")
  assert.equal(outcomeOf(attempt, attempt, [old, loop(2, "Sleep", running)]), null)
})

test("loops asked for before the attempt failed, or after it was dropped, say nothing", () => {
  const attempt = { name: "Chess", before: [] }
  const now = [loop(2, "Chess", running)]
  assert.equal(outcomeOf(attempt, null, now), undefined)
  assert.equal(outcomeOf(attempt, { ...attempt }, now), undefined, "a later attempt")
  assert.equal(outcomeOf(null, attempt, now), undefined, "the dialog was closed")
})

test("pressed again, the same name goes on from the first attempt", () => {
  const attempt = { name: "Chess", before: [1] }
  assert.equal(sameAttempt(attempt, " chess"), attempt)
  assert.equal(sameAttempt(attempt, "Sleep"), null)
  assert.equal(sameAttempt(null, "Chess"), null)
})

const press = (key, more = {}) => ({
  key, code: "", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, repeat: false, isComposing: false, defaultPrevented: false,
  target: { tagName: "BODY", isContentEditable: false }, ...more,
})
const none = () => false

test("C opens the dialog, with Caps Lock on too", () => {
  assert.ok(opensNewLoop(press("c"), none))
  assert.ok(opensNewLoop(press("C"), none))
  assert.ok(opensNewLoop(press("c", { target: { tagName: "BUTTON" } }), none))
  assert.ok(!opensNewLoop(press("k"), none))
})

test("a keyboard without Latin letters opens it where C is", () => {
  for (const key of ["с", "С", "ψ", "ב", "แ"]) assert.ok(opensNewLoop(press(key, { code: "KeyC" }), none), key)
  assert.ok(!opensNewLoop(press("ф", { code: "KeyA" }), none))
  assert.ok(!opensNewLoop(press("с", { code: "KeyC", metaKey: true }), none))
})

test("a Latin keyboard with another letter there doesn't", () => {
  for (const key of ["j", "J", "ä", "Dead", "Process", ";"]) assert.ok(!opensNewLoop(press(key, { code: "KeyC" }), none), key)
  assert.ok(opensNewLoop(press("c", { code: "KeyI" }), none), "C itself, wherever it is")
})

test("not with a modifier, while held down, composing or already handled", () => {
  for (const held of ["metaKey", "ctrlKey", "altKey", "shiftKey", "repeat", "isComposing", "defaultPrevented"]) {
    assert.ok(!opensNewLoop(press("c", { [held]: true }), none), held)
  }
})

test("not while typing, nor with a popup open", () => {
  for (const tagName of ["INPUT", "TEXTAREA", "SELECT"]) assert.ok(!opensNewLoop(press("c", { target: { tagName } }), none), tagName)
  assert.ok(!opensNewLoop(press("c", { target: { tagName: "DIV", isContentEditable: true } }), none))
  assert.ok(!opensNewLoop(press("c"), () => true))
})
