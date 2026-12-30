/**
 * What a run did, as the run log's steps: while it's going, and after. Read from
 * the run's own record, which knows how every app went. Imports only plain
 * logic, so it also runs under plain `node` (tests/).
 */
import { COULDNT, linesByKind, UNSORTED, type RunStep, type StepKind } from "./activity.ts"
import { plural } from "./format.ts"
import { activityOf, appLine, coverage, isLive, isOver, stepsOfRun } from "./run-text.ts"
import { shortAppName } from "./search.ts"
import type { ActivityRun, AppResult, RunRecord, StepKey, StepState } from "./types.ts"

// ── While it's going ─────────────────────────────────────────────────────────

export interface LiveStep { key: StepKey; state: StepState; label: string; meta: string | null; spoken: string | null }

const DONE: Record<StepKey, string> = {
  get_reviews: "Got reviews", read_reviews: "Read reviews", group_findings: "Sorted findings", finish_up: "Finished up",
}

/** Its steps, with the app it's at. The ones it skips aren't there. */
export function liveSteps(run: RunRecord): LiveStep[] {
  return stepsOfRun(run).filter(s => s.state !== "skipped").map(({ key, state, name, meta, spoken }, i) => {
    if (run.state === "starting" && i === 0) return { key, state: "now", label: "Starting", meta: null, spoken: null }
    if (state !== "now") return { key, state, label: state === "done" ? DONE[key] : name, meta, spoken }
    const reading = run.apps.find(a => a.state === "reading")
    const label = run.state === "running" && reading ? `Reading ${shortAppName(reading.name)}` : activityOf(run)
    const done = key === "get_reviews" ? run.apps.filter(a => a.state !== "waiting" && a.state !== "fetching").length
      : run.apps.filter(a => isOver(a.state)).length
    const counts = run.state === "running" && run.apps.length > 0 && (key === "get_reviews" || key === "read_reviews")
    // The app it's reading counts as the one it's at.
    return { key, state, label, spoken, meta: counts ? `${done + (reading ? 1 : 0)} of ${plural(run.apps.length, "app")}` : null }
  })
}

// ── After ────────────────────────────────────────────────────────────────────

const KIND: Record<StepKey, StepKind> = { get_reviews: "fetch", read_reviews: "read", group_findings: "group", finish_up: "plan" }
const NO_REVIEWS = ["empty", "fetch_failed"]
const wasRead = (a: AppResult) => a.state === "read" || a.state === "nothing_found"
const which = (apps: AppResult[]) => apps.length === 1 ? shortAppName(apps[0].name) : `${apps.length} apps`

/** The steps it got to. `activity` adds what only the timeline has: how many
 *  reviews Apple gave, the agent's note and the log's own lines. */
export function logOf(run: RunRecord, activity: ActivityRun | null = null): RunStep[] {
  if (isLive(run) || !run.steps) return []
  const lines = activity ? linesByKind(activity) : {}
  const result = run.result
  return run.steps.flatMap(({ key, state }) => {
    const paused = key === "group_findings" && result?.grouping === "paused"
    const nothingToSort = key === "group_findings" && state === "skipped" && result?.grouping === "skipped" && run.apps.some(wasRead)
    if (state === "waiting" || (state === "skipped" && !paused && !nothingToSort)) return []
    // It only plans after reading something.
    if (key === "finish_up" && state === "done" && !run.apps.some(wasRead)) return []

    const kind = KIND[key]
    const step: RunStep = {
      kind, status: "done", label: "", result: null, problem: null, why: null, next: null,
      details: [], apps: [], note: null, lines: lines[kind] ?? [],
    }

    if (key === "get_reviews") {
      const missing = run.apps.filter(a => NO_REVIEWS.includes(a.state))
      const fresh = run.apps.reduce((n, a) => n + (a.state === "nothing_usable" ? 0 : a.reviews ?? 0), 0)
      step.label = activity?.fetched != null ? `Fetched ${plural(activity.fetched, "review")} from the App Store`
        : fresh ? `Found ${plural(fresh, "new review")}` : "Found no new reviews"
      if (missing.length) {
        step.status = "failed"
        step.problem = `No reviews from ${which(missing)}`
      }
      step.apps = run.apps.flatMap(a => {
        const failed = NO_REVIEWS.includes(a.state)
        const fetched = activity?.apps.find(b => b.app_id === a.app_id)?.fetched
        return failed || fetched != null
          ? [{ app_id: a.app_id, name: a.name, reviews: 0, findings: null, failed, why: null, said: failed ? appLine(a) : plural(fetched!, "review") }]
          : []
      })
    }

    if (key === "read_reviews") {
      const read = run.apps.filter(wasRead)
      const unread = run.apps.filter(a => a.state === "read_failed")
      const reviews = read.reduce((n, a) => n + (a.reviews ?? 0), 0)
      const findings = read.reduce((n, a) => n + (a.findings ?? 0), 0)
      step.label = read.length ? `Read ${plural(reviews, "review")} in ${read.length === 1 ? shortAppName(read[0].name) : plural(read.length, "app")}`
        : unread.length ? `Couldn’t read ${which(unread)}` : "Found nothing new to read"
      if (read.length) step.result = findings ? plural(findings, "finding") : "No findings"
      if (unread.length) {
        step.status = "failed"
        step.problem = `Couldn’t read ${which(unread)}`
      }
      step.apps = run.apps.filter(a => !NO_REVIEWS.includes(a.state)).map(a => {
        const days = coverage(a)
        return {
          app_id: a.app_id, name: a.name, reviews: a.reviews ?? 0, findings: a.findings, failed: a.state === "read_failed", why: null,
          said: appLine(a, run.limits) + (days ? `, ${days}` : ""),
        }
      })
    }

    if (key === "group_findings") {
      const n = (result?.findings ?? 0) + (result?.earlier_findings ?? 0)
      step.label = nothingToSort || !n ? "Had no findings to sort" : `Sorted ${plural(n, "finding")} into the table`
      if (result?.unmet_needs) step.result = plural(result.unmet_needs, "unmet need")
      if (paused) Object.assign(step, { status: "skipped", label: "Didn’t sort the findings", problem: "Sorting was off", next: UNSORTED })
    }

    if (key === "finish_up") {
      step.label = "Planned the next run"
      step.note = activity?.notes ?? null
    }

    if (state === "failed" && !step.problem) {
      step.status = "failed"
      step.label = step.problem = COULDNT[kind]
      step.result = null
      if (kind === "group") step.next = UNSORTED
    }
    if (state === "stopped") {
      // The user stopped it themselves, so it's a pause and not an error.
      step.status = "skipped"
      step.problem = "Stopped"
      if (key !== "read_reviews" || !run.apps.some(wasRead)) step.label = stepsOfRun(run).find(s => s.key === key)!.name
    }
    // Its own name already says that sorting failed.
    if (run.error?.step === key && run.error.code !== "grouping_failed") step.why = run.error.message.replace(/\.$/, "")
    return [step]
  })
}
