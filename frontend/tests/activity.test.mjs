import { test } from "node:test"
import assert from "node:assert/strict"
import { byScore, explain, flagOf, listOf, openAtFirst, openIdOf, plainError, stepsOf, timeline, until } from "../lib/activity.ts"

const now = new Date(2026, 11, 20, 23, 30)

test("the next run is counted in calendar days", () => {
  assert.equal(until(new Date(2026, 11, 20, 23, 45), now), "today")
  assert.equal(until(new Date(2026, 11, 21, 0, 10), now), "tomorrow")
  assert.equal(until(new Date(2027, 0, 1), now), "in 12 days")
})

test("a missed run starts today", () => {
  assert.equal(until(new Date(2026, 11, 1), now), "today")
})

test("names read as a list", () => {
  assert.equal(listOf(["Nomo"]), "Nomo")
  assert.equal(listOf(["Nomo", "Reframe"]), "Nomo and Reframe")
  assert.equal(listOf(["Nomo", "Reframe", "Loosid"]), "Nomo, Reframe and Loosid")
})

test("findings go strongest first, unscored ones last", () => {
  assert.deepEqual(byScore([{ score: 1 }, { score: null }, { score: 4 }]).map(f => f.score), [4, 1, null])
})

test("a finding opens the table's, or itself when it isn't there", () => {
  assert.equal(openIdOf({ finding_id: 7, detail: null }), 7)
  assert.equal(openIdOf({ finding_id: null, detail: { id: -3 } }), -3)
})

const change = (id, what, at) => ({ id, what, at })

test("changes of one kind in a row are one event, and a run splits them", () => {
  const runs = [{ started_at: "2026-12-10T10:00:00+00:00" }]
  const changes = [
    change(4, "added", "2026-12-12T12:00:00+00:00"),
    change(3, "removed", "2026-12-12T11:00:00+00:00"),
    change(2, "removed", "2026-12-12T10:00:00+00:00"),
    change(1, "removed", "2026-12-09T10:00:00+00:00"),
  ]
  const events = timeline(runs, changes)
  assert.deepEqual(events.map(e => ("run" in e ? "run" : e.changes.map(c => c.id))), [[4], [3, 2], "run", [1]])
})

// ── The run log. Every line here is one backend/agent.py or
//    backend/reread_stored_reviews.py writes. ───────────────────────────────────

const app = (app_id, name, reviews, found, over) => ({ app_id, name, reviews, found, findings: found, fetched: null, failed: false, ...over })
const run = (log, over) => ({
  status: "done", error_message: null, notes: null, findings_count: 0, findings: [], apps: [], log_lines: log.trim().split("\n"), ...over,
})
const APPS = [app("1", "Reframe: Drink Less & Thrive", 61, 2), app("2", "I Am Sober", 17, 4), app("3", "Loosid Recovery & Sober App", 0, 0)]
const START = `Starting scrape...
406 raw reviews fetched
78 new reviews across 3 apps
Analyzing Reframe: Drink Less & Thrive (61 reviews)...`
const READ = `${START}
Analyzing I Am Sober (17 reviews)...
6 findings across 3 apps`
const PLAN = "Running meta-analysis...\nMeta-analysis complete"
const says = steps => steps.map(s => [s.kind, s.status, s.label])

test("a run reads as its steps, in order, with the note where it was written", () => {
  const steps = stepsOf(run(`${READ}\nGrouped 6 findings by person\n${PLAN}`, { apps: APPS, notes: "A good run." }))
  assert.deepEqual(says(steps), [
    ["fetch", "done", "Fetched 406 reviews from the App Store"],
    ["sort", "done", "Found 78 new ones"],
    ["read", "done", "Read 78 reviews in 2 apps"],
    ["group", "done", "Sorted 6 findings into the table"],
    ["plan", "done", "Planned the next run"],
  ])
  assert.equal(steps[1].details.at(-1), "Nothing new in Loosid")
  assert.equal(steps[2].result, "6 findings")
  assert.deepEqual(steps[2].apps.map(a => [a.app_id, a.reviews, a.findings]), [["1", 61, 2], ["2", 17, 4]])
  assert.deepEqual(steps.map(s => s.note), [null, null, null, null, "A good run."])
  assert.deepEqual(openAtFirst(steps), [])
})

test("nothing new to read is not a reading step", () => {
  const steps = stepsOf(run(`Starting scrape...\n406 raw reviews fetched\n0 new reviews across 5 apps\n0 findings across 5 apps\n${PLAN}`))
  assert.deepEqual(steps.map(s => s.label), ["Fetched 406 reviews from the App Store", "Found no new ones", "Planned the next run"])
})

test("one app that fails is named, and the run goes on", () => {
  const steps = stepsOf(run(`${START}
Error analyzing Reframe: Drink Less & Thrive: Request timed out.
Analyzing I Am Sober (17 reviews)...
4 findings across 3 apps
Grouped 4 findings by person
${PLAN}`, { apps: APPS }))
  const read = steps[2]
  assert.deepEqual([read.status, read.label, read.problem], ["failed", "Read 17 reviews in I Am Sober", "Couldn’t read Reframe"])
  assert.equal(explain(read), "Claude took too long to answer. The run went on without it. The next run tries those 61 reviews again.")
  assert.deepEqual(read.apps.map(a => [a.name, a.failed, a.findings]), [["Reframe: Drink Less & Thrive", true, null], ["I Am Sober", false, 4]])
  assert.deepEqual(openAtFirst(steps), ["2"])
})

test("apps that fail for different reasons each say why", () => {
  const read = stepsOf(run(`${START}
Error analyzing Reframe: Drink Less & Thrive: Request timed out.
Analyzing I Am Sober (17 reviews)...
Error analyzing I Am Sober: Analysis of I Am Sober was cut off at max_tokens
0 findings across 3 apps`, { apps: APPS })).at(-1)
  assert.equal(read.why, null)
  assert.deepEqual(read.apps.map(a => a.why), ["Claude took too long to answer", "Claude’s answer was too long and got cut off"])
  assert.deepEqual([read.label, flagOf(read)], ["Couldn’t read 2 apps", "Failed"])
})

test("grouping that fails says what happens next, in every wording it has had", () => {
  const group = line => stepsOf(run(`${READ}\n${line}\n${PLAN}`)).find(s => s.kind === "group")
  const first = group("Grouping failed (1 in a row), will retry next run: ValueError: Findings not placed in any row: [1, 2]")
  assert.equal(explain(first), "Claude left 2 findings out. The findings stay out of the table until they’re sorted.")
  assert.match(group("Grouping failed (3 in a row), Grouping is now paused until it's turned back on from the dashboard: APITimeoutError: Request timed out.").next, /^The findings stay out of the table/)
  assert.equal(group("Grouping failed, will retry next run: Connection error.").why, "Couldn’t connect to Claude")
  const paused = group("Grouping paused: it failed 3 runs in a row. Findings stay ungrouped until it's turned back on from the dashboard")
  assert.deepEqual([paused.status, paused.label], ["skipped", "Didn’t sort the findings"])
})

test("a fatal error stops the step it was in, and speaks for the log", () => {
  const steps = stepsOf(run(`${START}
Error analyzing Reframe: Drink Less & Thrive: Request timed out.
6 findings across 3 apps
Grouped 6 findings by person
Running meta-analysis...
Fatal error: Error code: 529 - {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}`,
  { status: "error", findings_count: 6 }))
  const last = steps.at(-1)
  assert.deepEqual([last.kind, last.status, last.label, flagOf(last)], ["plan", "stopped", "Couldn’t plan the next run", "Stopped"])
  assert.equal(explain(last), "Claude was overloaded. The run stopped here. The 6 findings it had made were saved.")
})

test("a fatal error after a finished step belongs to the next one", () => {
  const kind = log => stepsOf(run(log, { status: "error" })).at(-1).kind
  assert.equal(kind("Fatal error: x"), "start")
  assert.equal(kind("Starting scrape...\nFatal error: x"), "fetch")
  assert.equal(kind("Starting scrape...\n5 raw reviews fetched\nFatal error: x"), "sort")
  assert.equal(kind(`${READ}\nFatal error: x`), "group")
})

test("an error that spans lines stays in one step, all of it in the log", () => {
  const steps = stepsOf(run(`Starting scrape...
Fatal error: Client error '403 Forbidden' for url 'https://itunes.apple.com/lookup?id=1'
For more information check: https://developer.mozilla.org/x`, { status: "error" }))
  assert.equal(steps.length, 1)
  assert.equal(steps[0].why, "The App Store answered “403 Forbidden”")
  assert.deepEqual(steps[0].lines.map(l => [l.n, l.error]), [[1, false], [2, true], [3, true]])
})

test("a run that ended without its log saying so still shows where", () => {
  const steps = stepsOf(run("Starting scrape...", { status: "error", error_message: "disk is full" }))
  assert.deepEqual([steps[0].status, steps[0].why], ["stopped", "disk is full"])
  assert.equal(stepsOf(run("Starting scrape...", { status: "error" }))[0].why, "It didn’t say why")
})

test("a re-read adds up its apps, and its second try at grouping is a step", () => {
  const steps = stepsOf(run(`Re-reading stored reviews with the person-first prompt (no scrape)...
Re-read Reframe: Drink Less & Thrive (88 stored reviews): 6 findings
Re-read I Am Sober (49 stored reviews): 2 findings
Stopped after error: Findings not placed in any row: [277]
Grouped 8 findings by person on resume`, { apps: APPS, findings: [{}, {}, {}] }))
  assert.deepEqual(says(steps), [
    ["read", "done", "Read 137 stored reviews again in 2 apps"],
    ["group", "recovered", "Couldn’t sort the findings"],
    ["group", "done", "Sorted 8 findings on a second try"],
  ])
  assert.equal(steps[0].result, "8 findings")
  assert.equal(steps[2].result, "3 left")
  const old = stepsOf(run("Re-reading stored reviews with the current prompt (clean start, no scrape)...\nRe-read Cal AI (112 reviews): 4 findings\n4 findings from 112 stored reviews."))
  assert.deepEqual(old.map(s => [s.label, s.result]), [["Read 112 stored reviews again in Cal AI", "4 findings"]])
})

test("a re-read that stopped while reading isn't blamed on grouping", () => {
  const steps = stepsOf(run("Re-reading stored reviews...\nRe-read Cal AI (112 stored reviews): 4 findings\nStopped after error: Request timed out.", { status: "error" }))
  assert.deepEqual(says(steps), [["read", "stopped", "Read 112 stored reviews again in Cal AI"]])
})

test("suggestions it turned down and apps it dropped are part of planning", () => {
  const plan = stepsOf(run(`Running meta-analysis...
Didn't queue Adobe Premiere Rush (545519333): that id is Amazon Prime Video
Didn't queue Foo (1): no App Store app has that id
Didn't queue Bar (2): couldn't check it (Client error
For more information check: x)
Dropping Food Calorie Tracker: BitePal (6479529917): reached low signal threshold
Meta-analysis complete`))
  assert.equal(plan.length, 1)
  assert.deepEqual(plan[0].details, [
    "Didn’t suggest Adobe Premiere Rush: its App Store ID belongs to Amazon Prime Video",
    "Didn’t suggest Foo: the App Store has no app with its ID",
    "Didn’t suggest Bar: couldn’t check it in the App Store",
    "Stopped watching BitePal, after too many runs without findings",
  ])
})

test("a line nobody knows is kept as it is, and no line is ever lost", () => {
  const log = `${READ}\nRefreshed 5 app icons\nGrouped 6 findings by person\n${PLAN}`
  const steps = stepsOf(run(log))
  assert.deepEqual(says(steps)[3], ["other", "done", "Refreshed 5 app icons"])
  assert.deepEqual(steps.flatMap(s => s.lines.map(l => l.text)), log.split("\n"))
  assert.deepEqual(stepsOf(run("", { log_lines: [] })), [])
})

test("errors in plain words, or as they are when unknown", () => {
  const credit = "BadRequestError: Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', 'message': 'Your credit balance is too low to access the Anthropic API.'}, 'request_id': 'r'}"
  assert.equal(plainError(credit), "The Claude account is out of credit")
  assert.equal(plainError("Error code: 400 - {'error': {'message': \"can't do that\"}}"), "can't do that")
  assert.equal(plainError("KeyError: 'app_id'"), "'app_id'")
})
