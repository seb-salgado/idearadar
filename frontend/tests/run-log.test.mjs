import { test } from "node:test"
import assert from "node:assert/strict"
import { flagOf } from "../lib/activity.ts"
import { liveSteps, logOf } from "../lib/run-log.ts"
import { RUNS } from "./fixtures/runs.ts"

const rows = run => logOf(run).map(s => [s.label, s.result, flagOf(s)].filter(Boolean).join(" | "))
const live = run => liveSteps(run).map(s => [s.state, s.label, s.meta].filter(Boolean).join(" | "))

test("while it's going, the app it's at and what's next", () => {
  assert.deepEqual(live(RUNS.reading), [
    "done | Got reviews | 43 reviews", "now | Reading Busuu | 4 of 5 apps", "waiting | Sort findings", "waiting | Finish up",
  ])
  assert.equal(live(RUNS.starting)[0], "now | Starting")
  assert.equal(live(RUNS.getting)[0], "now | Getting reviews | 2 of 5 apps")
  assert.equal(live(RUNS.stopping)[1], "now | Stopping after Busuu")
  assert.equal(live(RUNS.regrouping).length, 2)
  assert.deepEqual(logOf(RUNS.reading), [])
})

test("after, each step it got to and what came of it", () => {
  assert.deepEqual(rows(RUNS.finished), [
    "Found 43 new reviews", "Read 43 reviews in 3 apps | 12 findings", "Sorted 12 findings into the table | 10 unmet needs", "Planned the next run",
  ])
})

test("what went wrong is on its own step", () => {
  const [got, read] = rows(RUNS.gapsEveryKind)
  assert.match(got, /No reviews from 2 apps$/)
  assert.match(read, /Couldn’t read Busuu$/)
  assert.ok(rows(RUNS.notGrouped).includes("Couldn’t sort the findings | Failed"))
  assert.ok(rows(RUNS.groupingPaused).includes("Didn’t sort the findings | Sorting was off"))
  assert.ok(rows(RUNS.lastStepFailed).includes("Couldn’t plan the next run | Failed"))
})

test("every run that recorded steps has a log, and no app is lost from it", () => {
  for (const [name, run] of Object.entries(RUNS)) {
    if (run.legacy || !run.ended_at || !run.steps) continue
    const steps = logOf(run)
    assert.ok(steps.length, name)
    if (!steps.some(s => s.kind === "read")) continue
    const said = new Set(steps.flatMap(s => s.apps.map(a => a.app_id)))
    for (const a of run.apps) assert.ok(said.has(a.app_id), `${name}: ${a.name}`)
  }
})
