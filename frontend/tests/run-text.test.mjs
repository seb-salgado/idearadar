import { test } from "node:test"
import assert from "node:assert/strict"
import {
  activityOf, appLine, approveLabel, approvePrice, clock, coverage, emptyFindings, gapWords, isLive, neverRead, readsNow, regroupLabel, resultOf, retryLabel, runLabel, sayOnce, sortedToo, spokenOf, stepsOfRun, underCard,
} from "../lib/run-text.ts"
import { APP_STATES, app, change, CHANGES, RUNS } from "./fixtures/runs.ts"

const DUO = "570060128"
/** The whole message, as it reads. */
const said = (run, before) => resultOf(run, before)?.paragraphs.map(p => [p].flat().join("")).join("\n")

test("an app's line, for every state in the design's table", () => {
  const lines = Object.fromEntries(APP_STATES.map(s => [s, appLine(app(DUO, s, 18, 5))]))
  assert.deepEqual(lines, {
    waiting: "Waiting", fetching: "Getting reviews", fetched: "Waiting", reading: "Reading 18 reviews", read: "5 findings",
    nothing_found: "No unmet needs in 18 reviews", no_new_reviews: "No new reviews", no_recent_reviews: "No recent 1–3★ reviews found",
    nothing_usable: "Nothing usable in 18 reviews", empty: "Apple returned no reviews", fetch_failed: "Couldn’t get reviews",
    read_failed: "Couldn’t be read", not_reached: "Not reached", not_recorded: "Not recorded",
  })
  assert.equal(appLine(app(DUO, "reading", 1)), "Reading 1 review")
  assert.equal(appLine(app(DUO, "read", 18, 1)), "1 finding")
})

test("an app with failed pages says so once it has its answer", () => {
  assert.equal(appLine(app(DUO, "read", 18, 5, { partial: true })), "5 findings, some reviews missing")
  assert.equal(appLine(app(DUO, "reading", 18, 0, { partial: true })), "Reading 18 reviews")
})

test("the days an app's reviews cover", () => {
  assert.equal(coverage(app(DUO, "read", 18, 5)), "Dec 2 to Dec 22")
  assert.equal(coverage(app(DUO, "read", 1, 1, { oldest_review_at: "2026-12-22T11:00:00Z" })), "Dec 22")
  assert.equal(coverage(app(DUO, "read", 9, 1, { oldest_review_at: "2025-12-22T12:00:00Z" })), "Dec 22, 2025 to Dec 22, 2026")
  assert.equal(coverage(app(DUO, "empty")), null)
})

test("a run's header, while it's going and after", () => {
  const labels = Object.fromEntries(["starting", "getting", "reading", "grouping", "finishing", "stopping", "finished", "gapsEmpty", "stopped", "failed", "interrupted"].map(k => [k, runLabel(RUNS[k])]))
  assert.deepEqual(labels, {
    starting: "Starting", getting: "Getting reviews, 2 of 5 apps", reading: "Reading reviews, 3 of 5 apps", grouping: "Sorting findings",
    finishing: "Finishing up", stopping: "Stopping after Busuu", finished: "Finished in 5 min", gapsEmpty: "Finished in 5 min",
    stopped: "Stopped after 5 min", failed: "Failed after 1 min", interrupted: "Interrupted after 5 min",
  })
  assert.equal(runLabel({ ...RUNS.legacy, ended_at: null }), "Finished")
})

test("what a screen reader hears has no counts, so it changes once a step", () => {
  assert.equal(activityOf(RUNS.reading), "Reading reviews")
  assert.equal(activityOf({ ...RUNS.reading, apps: RUNS.finished.apps }), "Reading reviews")
})

test("under the card with the unmet needs, only what the card doesn't say", () => {
  const under = (run) => underCard(run, resultOf(run)).map(p => [p].flat().join(""))
  assert.deepEqual(under(RUNS.finished), [])
  assert.match(under(RUNS.gapsEmpty).join(" "), /^Apple’s review feed came back empty for Speak City and Babbel/)
  assert.match(under(RUNS.stopped)[0], /^Stopped\. I kept the findings/)
  const too = { ...RUNS.finished, result: { ...RUNS.finished.result, earlier_findings: 4 } }
  assert.match(under(too)[0], /sorted 4 earlier findings too\. That gave 10 unmet needs\.$/)
})

test("the steps say what came of them, or how they ended", () => {
  const meta = run => stepsOfRun(run).map(s => s.meta)
  assert.deepEqual(meta(RUNS.finished), ["43 reviews", "12 findings", "10 unmet needs", null])
  assert.deepEqual(meta(RUNS.stopped), ["32 reviews", "Stopped", "Skipped", "Skipped"])
  assert.deepEqual(meta(RUNS.regrouping), ["Skipped", "Skipped", null, null])
  assert.deepEqual(stepsOfRun(RUNS.legacy), [])
  // An icon that says it alone has words for a screen reader, and never twice.
  for (const run of Object.values(RUNS)) for (const s of stepsOfRun(run)) assert.ok(!!s.spoken !== ["Failed", "Stopped", "Skipped"].includes(s.meta))
})

test("the apps go under the step that has their answer", () => {
  const under = run => stepsOfRun(run).filter(s => s.apps).map(s => s.key)
  assert.deepEqual(under(RUNS.reading), ["read_reviews"])
  assert.deepEqual(under(RUNS.failed), ["get_reviews"])
  assert.deepEqual(under(RUNS.regrouped), [])
})

test("results, for every row in the design's table", () => {
  assert.equal(said(RUNS.finished), "I read 43 reviews from 3 apps and found 10 unmet needs. The strongest is Knowing what new words mean before practicing.")
  assert.equal(said(RUNS.finishedOne), "I read 1 review from 1 app and found 1 unmet need. The strongest is Knowing what new words mean before practicing.")
  assert.equal(said(RUNS.gapsEmpty).split("\n")[1], "Apple’s review feed came back empty for Speak City and Babbel. I can’t tell why, but it can be temporary.")
  assert.equal(said(RUNS.notGrouped), "I read 43 reviews from 3 apps. I found 12 unmet needs but couldn’t sort them into the table.")
  assert.equal(said(RUNS.noNew), "Nothing new since the last run on 12 December.")
  assert.equal(said(RUNS.nothingFound), "I read 140 reviews from 2 apps and found no unmet needs worth building on.")
  assert.equal(said(RUNS.failed, { hasFindings: true }), "The run failed before it read any reviews. Apple’s review feed didn’t answer. Nothing was charged. Your earlier findings haven’t changed.")
  assert.equal(said(RUNS.stopped), "Stopped. I kept the findings from 2 of 5 apps.\nI didn’t get to sort them into the table.\nI didn’t get to Speak City, Babbel and Rosetta Stone Classic (2024).")
  assert.equal(said(RUNS.interrupted), "The run was cut short. I kept the findings from 2 of 5 apps.\nI didn’t get to sort them into the table.\nI didn’t get to Speak City, Babbel and Rosetta Stone Classic (2024).")
})

test("results, for what the table leaves out", () => {
  assert.equal(said({ ...RUNS.noNew, previous_run_at: null }), "Nothing new since the last run.")
  assert.equal(said(RUNS.noRecent), "Speak City, Duolingo, Babbel, Busuu and Rosetta Stone Classic (2024) had no 1–3★ reviews from the last 180 days.")
  assert.equal(said(RUNS.nothingUsable), "Duolingo’s reviews were too short or off topic to use.")
  assert.equal(said(RUNS.nothingMixed), "I found no new reviews I could use.\nDuolingo’s reviews were too short or off topic to use. Busuu had nothing new since the last run.")
  assert.deepEqual(said(RUNS.gapsEveryKind).split("\n").slice(1), [
    "Apple’s review feed came back empty for Speak City. I can’t tell why, but it can be temporary.",
    "Apple’s review feed didn’t answer for Babbel.",
    "I got the reviews for Busuu but couldn’t read them.",
    "I only got some of the reviews for Duolingo.",
    "Rosetta Stone Classic (2024) had nothing new since the last run.",
  ])
  assert.match(said(RUNS.partlyGrouped), /found 7 unmet needs.*\nI couldn’t sort 3 other findings into the table\.$/)
  // However often it failed, it's the same story.
  assert.equal(said(RUNS.groupingPaused), said(RUNS.notGrouped))
  assert.match(said(RUNS.lastStepFailed), /The run’s last step failed, but the findings are saved\.$/)
  assert.match(said(RUNS.failedReading), /^The run failed before it read any reviews\. The Claude account is out of credit\.$/)
  assert.equal(said(RUNS.stoppedEarly), "Stopped. I hadn’t read any reviews yet. Nothing was charged.")
  assert.match(said(RUNS.regrouped), /^I sorted the findings into 10 unmet needs\. The strongest is /)
  assert.equal(said(RUNS.regroupFailed), "I couldn’t sort the findings into the table. Claude was overloaded. They’re still saved.")
  // The server's own words for the same thing aren't said after it.
  assert.equal(said({ ...RUNS.regroupFailed, error: { code: "grouping_failed", message: "I couldn't sort the findings.", step: "group_findings" } }), "I couldn’t sort the findings into the table. They’re still saved.")
})

/** Three apps with the same answer, and one next to an app with findings. */
const ENDED = ["finished", "finished_with_gaps", "stopped", "failed", "interrupted"]
const with_ = (state, apps) => ({
  ...RUNS.finished, state, apps, result: { ...RUNS.finished.result, apps_read: apps.filter(a => ["read", "nothing_found"].includes(a.state)).length, unmet_needs: apps.some(a => a.state === "read") ? 3 : 0 },
})
test("every app is accounted for, whatever came of it and however the run ended", () => {
  for (const state of ENDED) for (const s of APP_STATES) {
    const where = `${state}, ${s}`
    const run = with_(state, [app(DUO, "read", 18, 5), app("829587759", s, 9, s === "read" ? 2 : 0)])
    // One with findings is in the count.
    if (s !== "read") for (const words of [said(run), gapWords(run).join("\n")]) assert.match(words, /Babbel/, where)
    else if (state !== "failed") assert.match(said(run), /2 (of 2 )?apps/, where)
    // All of them alike: by name, or as the whole run.
    const alike = said(with_(state, [app(DUO, s, 9, 2), app("829587759", s, 9, 2)]))
    assert.match(alike, /Duolingo and Babbel|2 (of 2 )?apps|before it read any reviews|hadn’t read any reviews|Nothing new since/, `all ${where}: ${alike}`)
  }
})

test("a mixed failure names each app beside the reason", () => {
  const run = { ...RUNS.failedReading, apps: [app(DUO, "read_failed", 14), app("829587759", "empty"), app("379968583", "no_recent_reviews")] }
  for (const name of ["out of credit", "Duolingo", "Babbel", "Busuu"]) assert.ok(said(run).includes(name) && gapWords(run).join().includes(name), name)
})

test("why a run was cut short is said only when it was recorded", () => {
  const cut = error => said({ ...RUNS.interrupted, error }).split("\n")[0]
  assert.equal(cut({ code: "interrupted", message: "The worker stopped responding.", step: null }), "The run was cut short. I kept the findings from 2 of 5 apps.")
  assert.equal(cut({ code: "launch_failed", message: "The run couldn't start.", step: null }), "The run was cut short. The run couldn't start. I kept the findings from 2 of 5 apps.")
})

test("an app nothing was read from says why, in the app list", () => {
  const words = Object.fromEntries(APP_STATES.map(s => [s, neverRead(s)]))
  assert.deepEqual(words, {
    waiting: "Not read yet", fetching: "Not read yet", fetched: "Not read yet", reading: "Not read yet", read: null, nothing_found: null,
    no_new_reviews: "No new reviews", no_recent_reviews: "No recent reviews", nothing_usable: "Nothing usable", empty: "No reviews returned",
    fetch_failed: "Couldn’t get reviews", read_failed: "Couldn’t be read", not_reached: "Not read yet", not_recorded: "Not read yet",
  })
  assert.equal(neverRead(undefined), "Not read yet")
})

test("every run that's over has a message, and no other does", () => {
  for (const [name, run] of Object.entries(RUNS)) assert.equal(resultOf(run) !== null, !isLive(run) && !run.legacy, name)
  // Even one whose result was never saved.
  for (const state of ["finished", "finished_with_gaps", "stopped", "failed", "interrupted"]) assert.ok(said({ ...RUNS.finished, state, result: null }))
})

test("nothing was charged only when Claude was never called", () => {
  for (const [name, run] of Object.entries(RUNS)) {
    if (!said(run)) continue
    if (run.result.claude_was_called) assert.doesNotMatch(said(run), /charged/, name)
    assert.doesNotMatch(said({ ...run, result: null }), /charged/, name)
    assert.doesNotMatch(said({ ...run, result: { ...run.result, claude_was_called: true } }), /charged/, name)
  }
  assert.match(said(RUNS.failed), /Nothing was charged/)
})

test("no message counts the whole loop, or mentions findings that aren't there", () => {
  for (const run of Object.values(RUNS)) assert.doesNotMatch(said(run) ?? "", /loop now has|undefined|null|NaN|\.\.|[→·]/)
  assert.doesNotMatch(said(RUNS.failed), /earlier findings/)
})

test("View findings only when there's something in the table", () => {
  const shows = Object.keys(RUNS).filter(k => resultOf(RUNS[k])?.viewFindings)
  assert.deepEqual(shows, ["finished", "finishedOne", "gapsEmpty", "gapsEveryKind", "partlyGrouped", "lastStepFailed", "regrouped", "cutShort"])
  assert.ok(resultOf(RUNS.noNew, { hasFindings: true }).viewFindings)
})

test("trying again is named after what it reads", () => {
  assert.equal(retryLabel(RUNS.gapsEmpty), "Retry both")
  assert.equal(retryLabel(RUNS.gapsEveryKind), "Retry all 4")
  assert.equal(retryLabel(RUNS.gapsNoNew), "Try again")
  assert.equal(retryLabel(RUNS.failed), "Try again")
  assert.equal(retryLabel(RUNS.interrupted), "Try again")
  assert.equal(retryLabel(RUNS.stopped), "Read the other 3")
  assert.equal(retryLabel(RUNS.stoppedEarly), "Start again")
  assert.equal(regroupLabel(RUNS.notGrouped), "Try sorting again")
  assert.equal(regroupLabel(RUNS.stopped), "Sort findings")
})

test("approving a change is named after it, with a price when it leads to a run", () => {
  const all = Object.fromEntries(Object.entries(CHANGES).map(([k, c]) => [k, [approveLabel(c), approvePrice(c)]]))
  assert.deepEqual(all, {
    add: ["Add app", null], addAndRead: ["Add and read", 0.8], remove: ["Remove app", null], limits: ["Save change", null],
    rename: ["Rename watchlist", null], scheduleOn: ["Turn on schedule", 2.3], scheduleOff: ["Turn off schedule", null], scheduleMore: ["Save changes", 2.3],
    run: ["Run now", 2.3], readAndRename: ["Save and run", 0.8], runAndRename: ["Save and run", 2.55],
    readAndSchedule: ["Save and run", 0.8], several: ["Save changes", 2.55],
  })
  assert.equal(approveLabel(change({ add: [...CHANGES.add.add, ...CHANGES.add.add] })), "Add apps")
})

test("a change that also runs says what it reads", () => {
  // The new app is in the row above.
  assert.equal(readsNow(CHANGES.readAndRename), null)
  assert.equal(readsNow(CHANGES.runAndRename), "All 8 apps")
  assert.equal(readsNow({ ...CHANGES.run, total_apps: 1 }), "1 app")
  assert.equal(readsNow(CHANGES.add), null)
  assert.equal(readsNow(CHANGES.scheduleOn), null)
})

test("a stop keeps findings only from apps that had some", () => {
  assert.equal(said(RUNS.stoppedNoFindings), "Stopped. I read 1 of 2 apps and found no unmet needs worth building on.\nI only got some of the reviews for Duolingo.\nI didn’t get to Babbel.")
  assert.equal(said({ ...RUNS.stoppedNoFindings, state: "interrupted" }), "The run was cut short. I read 1 of 2 apps and found no unmet needs worth building on.\nI only got some of the reviews for Duolingo.\nI didn’t get to Babbel.")
  // Two were read, and one of them had findings.
  const mixed = { ...RUNS.stopped, apps: RUNS.stopped.apps.map(a => a.app_id === DUO ? { ...a, state: "nothing_found", findings: 0 } : a) }
  assert.match(said(mixed), /^Stopped\. I kept the findings from 1 of 5 apps\./)
})

test("only apps that weren't read are the others", () => {
  assert.equal(retryLabel(RUNS.stoppedNoFindings), "Retry both")
  assert.equal(retryLabel({ ...RUNS.stopped, apps: RUNS.stopped.apps.map(a => ({ ...a, partial: true })) }), "Read the other 3")
  const all = RUNS.stopped.apps.map(a => a.app_id)
  assert.equal(retryLabel({ ...RUNS.stopped, result: { ...RUNS.stopped.result, retry: { app_ids: all, estimate_usd: 1.8 } } }), "Retry all 5")
})

test("a screen reader hears about gaps, which the header leaves to the message", () => {
  assert.equal(spokenOf(RUNS.gapsEmpty), "Finished with gaps")
  assert.equal(spokenOf(RUNS.finished), "Finished in 5 min")
  assert.equal(spokenOf(RUNS.reading), "Reading reviews")
})

test("a count that was never recorded isn't shown as zero", () => {
  const old = (state, more) => appLine(app(DUO, state, null, null, more))
  assert.equal(old("read"), "Read")
  assert.equal(appLine(app(DUO, "read", 18, null)), "Read 18 reviews")
  assert.equal(old("nothing_found"), "No unmet needs")
  assert.equal(old("nothing_usable"), "Nothing usable")
  assert.equal(old("reading"), "Reading")
  const some = { ...RUNS.finished, apps: [...RUNS.finished.apps, app(DUO, "read", null, null)] }
  assert.deepEqual(stepsOfRun(some).map(s => s.meta).slice(0, 2), [null, null])
})

test("a run's clock", () => {
  assert.deepEqual([0, 59, 60, 166].map(clock), ["0s", "59s", "1m 00s", "2m 46s"])
})

test("an empty table says why, for each way a run can end", () => {
  const ended = (state, result, more) => emptyFindings({ state, scope: "full", legacy: false, result, ...more })
  assert.match(emptyFindings(null), /hasn’t run yet/)
  assert.match(ended("finished", { ungrouped_findings: 3, apps_read: 1, reviews_read: 9 }), /aren’t sorted/)
  assert.match(ended("failed", null), /failed before it read/)
  assert.match(ended("stopped", null), /was stopped/)
  assert.match(ended("interrupted", null), /cut short/)
  assert.match(ended("finished", { apps_read: 1, reviews_read: 1 }), /read 1 review and /)
  assert.match(ended("finished", { apps_read: 0, reviews_read: 0 }), /no new reviews/)
})

test("an empty table doesn't claim what isn't known", () => {
  const run = { state: "finished", scope: "full", legacy: true, result: null }
  assert.match(emptyFindings(run), /no record/)
  assert.match(emptyFindings({ ...run, state: "failed" }), /no record/)
  assert.match(emptyFindings(run, true), /rated not an opportunity/)
  assert.match(emptyFindings({ ...run, legacy: false, result: { unmet_needs: 2, ungrouped_findings: 0, apps_read: 1, reviews_read: 9 } }), /rated not an opportunity/)
})

test("Activity says what a run missed, in the chat's words", () => {
  assert.deepEqual(gapWords(RUNS.finished), [])
  const gaps = { ...RUNS.finished, state: "finished_with_gaps", apps: [app(DUO, "empty"), app("829587759", "no_new_reviews")], result: { ...RUNS.finished.result, apps_read: 0 } }
  assert.deepEqual(gapWords(gaps), [
    "Apple’s review feed came back empty for Duolingo. I can’t tell why, but it can be temporary.",
    "Babbel had nothing new since the last run.",
  ])
  for (const words of gapWords(gaps)) assert.ok(said(gaps).includes(words))
  const unsorted = { ...RUNS.finished, result: { ...RUNS.finished.result, unmet_needs: 0, ungrouped_findings: 3, grouping: "failed" } }
  assert.match(gapWords(unsorted)[0], /couldn’t sort them/)
  const old = { ...RUNS.finished, legacy: true, steps: null, result: null }
  assert.deepEqual(gapWords({ ...old, apps: [app(DUO, "not_recorded"), app("829587759", "read_failed")] }),
    ["I got the reviews for Babbel but couldn’t read them.", "What came of Duolingo wasn’t recorded."])
})

test("a step is said once, and not for what happened while away", () => {
  const at = step => ({ ...RUNS.finished, state: "running", step })
  const none = { key: null, words: "" }
  const first = sayOnce(none, at("get_reviews"), true)
  assert.equal(first.words, "Getting reviews")
  assert.equal(sayOnce(first, at("get_reviews"), true), first)
  const away = sayOnce(first, at("get_reviews"), false)
  assert.equal(away.words, "")
  assert.equal(sayOnce(away, at("get_reviews"), true).words, "")
  const ended = sayOnce(away, RUNS.finished, false)
  assert.equal(sayOnce(ended, RUNS.finished, true).words, "")
  assert.equal(sayOnce(away, at("read_reviews"), true).words, "Reading reviews")
})

test("findings that waited from earlier runs are counted apart from what this run read", () => {
  const over = (result, more = {}) => ({ ...RUNS.finished, apps: [app(DUO, "read", 18, 2), app("829587759", "read", 10, 2)], ...more,
    result: { ...RUNS.finished.result, apps_read: 2, reviews_read: 28, findings: 4, unmet_needs: 8, strongest: "Hearing it slowly", earlier_findings: 4, ...result } })
  const both = run => [said(run), sortedToo(run)?.join("") ?? null]
  assert.deepEqual(both(over({})), [
    "I read 28 reviews from 2 apps and sorted 4 earlier findings too. That gave 8 unmet needs. The strongest is Hearing it slowly.",
    "read 28 reviews from 2 apps and sorted 4 earlier findings too. That gave 8 unmet needs.",
  ])
  assert.match(said(over({ earlier_findings: 1, unmet_needs: 1 })), /sorted 1 earlier finding too\. That gave 1 unmet need\. /)
  assert.equal(said(over({ unmet_needs: 0, strongest: null })), "I read 28 reviews from 2 apps and sorted 4 earlier findings too. That gave no unmet needs worth building on.")
  // One that only sorted.
  const only = over({ apps_read: 0, reviews_read: 0, findings: 0, earlier_findings: 16, unmet_needs: 9 }, { scope: "regroup", apps: [] })
  assert.deepEqual(both(only), ["I sorted 16 findings. That gave 9 unmet needs. The strongest is Hearing it slowly.", "sorted 16 findings. That gave 9 unmet needs."])
  // One that read nothing new.
  const quiet = over({ apps_read: 0, reviews_read: 0, findings: 0 }, { apps: [app(DUO, "no_new_reviews")] })
  assert.match(said(quiet), /^I found nothing new to read, but sorted 4 earlier findings\. That gave 8 unmet needs\. /)
  assert.match(said(quiet), /Duolingo had nothing new/)
  // One whose apps all failed says so first, in both places.
  const failed = over({ apps_read: 0, reviews_read: 0, findings: 0 }, { state: "failed", apps: [app(DUO, "empty")] })
  for (const words of [said(failed, { hasFindings: true }), gapWords(failed).join(" ")]) {
    assert.match(words, /came back empty.* I still sorted 4 earlier findings\. That gave 8 unmet needs\.$/)
  }
  // None waited, it isn't known, or they still aren't sorted: as before.
  for (const n of [0, null, undefined]) assert.match(said(over({ earlier_findings: n })), /^I read 28 reviews from 2 apps and found 8 unmet needs\. /)
  assert.equal(sortedToo(over({ unmet_needs: 0, ungrouped_findings: 8 })), null)
})

// ── How far back Apple's feed went ──────────────────────────────────────────

const BUSUU = "379968583"
/** Noon where the test runs, so it's that day in every timezone. */
const cutAt = (year, month, day) => ({ cut_short_at: new Date(year, month - 1, day, 12).toISOString() })
const DEC_20 = cutAt(2026, 12, 20)
const APPLE = "Apple only shares the newest reviews."
/** A run whose apps are these, in the chat and in Activity. */
const reached = (apps, more = {}) => {
  const read = apps.filter(a => ["read", "nothing_found"].includes(a.state)).length
  const run = { ...RUNS.finished, apps, ...more, result: { ...RUNS.finished.result, apps_read: read, unmet_needs: read && 3, ...more.result } }
  return [said(run).split("\n"), gapWords(run)]
}

test("a run Apple's feed cut short says how far back it went, once, in both places", () => {
  for (const words of reached([app(DUO, "read", 18, 5, DEC_20)])) assert.equal(words.at(-1), `${APPLE} For Duolingo they go back to Dec 20.`)
  for (const words of reached([app(DUO, "read", 18, 5, DEC_20), app(BUSUU, "read", 9, 1, DEC_20)])) {
    assert.equal(words.at(-1), `${APPLE} For Duolingo they go back to Dec 20, and for Busuu to Dec 20.`)
  }
  const three = [app(DUO, "read", 18, 5, DEC_20), app(BUSUU, "read", 9, 1, cutAt(2026, 11, 3)), app("829587759", "no_new_reviews", 0, 0, DEC_20)]
  for (const words of reached(three)) {
    assert.equal(words.at(-1), `${APPLE} For Duolingo they go back to Dec 20, for Busuu to Nov 3, and for Babbel to Dec 20.`)
    assert.equal(words.join().split(APPLE).length, 2)
  }
  // One it didn't cut short isn't in it.
  for (const words of reached([app(DUO, "read", 18, 5, DEC_20), app(BUSUU, "read", 9, 1)])) assert.equal(words.at(-1), `${APPLE} For Duolingo they go back to Dec 20.`)
  for (const words of reached([app(DUO, "read", 18, 5)])) assert.doesNotMatch(words.join(), /Apple/)
})

test("one from another year says which", () => {
  const [words] = reached([app(DUO, "read", 18, 5, cutAt(2025, 12, 29))])
  assert.match(words.at(-1), /back to Dec 29, 2025\.$/)
})

test("without 1–3★ reviews in a feed that was cut short, only what was checked is said", () => {
  const one = [app(DUO, "no_recent_reviews", 0, 0, DEC_20)]
  for (const words of reached(one)) assert.deepEqual(words, [`${APPLE} For Duolingo they go back to Dec 20, with no 1–3★ among them.`])
  for (const words of reached([...one, app(BUSUU, "no_recent_reviews")])) {
    assert.deepEqual(words, ["Busuu had no 1–3★ reviews from the last 180 days.", `${APPLE} For Duolingo they go back to Dec 20, with no 1–3★ among them.`])
  }
  for (const words of reached([...one, app(BUSUU, "read", 9, 1, DEC_20)])) {
    assert.equal(words.at(-1), `${APPLE} For Duolingo they go back to Dec 20, and for Busuu to Dec 20. Duolingo’s had no 1–3★ among them.`)
  }
  for (const words of reached([...one, app(BUSUU, "no_recent_reviews", 0, 0, DEC_20)])) {
    assert.deepEqual(words, [`${APPLE} For Duolingo they go back to Dec 20, with no 1–3★ among them, and for Busuu to Dec 20, with no 1–3★ among them.`])
  }
})

test("a run with nothing new still says how far back the feed went", () => {
  const [chat, activity] = reached([app(DUO, "no_new_reviews", 0, 0, DEC_20), app(BUSUU, "no_new_reviews")], { previous_run_at: DEC_20.cut_short_at })
  const reach = `${APPLE} For Duolingo they go back to Dec 20.`
  assert.deepEqual(chat, ["Nothing new since the last run on 20 December.", reach])
  assert.deepEqual(activity, [reach])
})

test("an app that wasn't read has nothing to say of its feed", () => {
  for (const state of ["read_failed", "not_reached"]) {
    for (const words of reached([app(DUO, "read", 18, 5), app(BUSUU, state, 9, 0, DEC_20)], { state: "finished_with_gaps" })) assert.doesNotMatch(words.join(), /Apple/, state)
  }
})

test("a feed that was cut short isn't a gap to try again", () => {
  for (const run of [RUNS.cutShort, RUNS.cutShortNoNew]) {
    assert.equal(spokenOf(run), "Finished in 5 min")
    assert.doesNotMatch(said(run) + gapWords(run).join(), /try|again|temporary/i)
  }
  assert.equal(appLine(RUNS.cutShort.apps[0]), "5 findings")
})

test("a period in a sentence keeps its own words", () => {
  const none = max_age_days => reached([app(DUO, "no_recent_reviews")], { limits: { ...RUNS.finished.limits, max_age_days } })[0][0]
  assert.deepEqual([180, 365, 1].map(none), ["last 180 days", "last year", "last day"].map(p => `Duolingo had no 1–3★ reviews from the ${p}.`))
})
