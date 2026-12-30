/**
 * The Activity tab's plain logic: the order and wording of what it lists.
 * Imports only plain logic, so it also runs under plain `node` (tests/).
 */
import { plural } from "./format.ts"
import { shortAppName } from "./search.ts"
import type { ActivityRun, AppChange, LoopEvent, RunFinding } from "./types.ts"

/** How a schedule reads after "Then". */
export const EVERY: Record<string, string> = {
  weekly: "every week", biweekly: "every 2 weeks", monthly: "every month",
}

/** "today", "tomorrow", "in 12 days", counted in calendar days. A date that
 *  has passed is a run about to start. */
export function until(at: Date, now: Date): string {
  const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((midnight(at) - midnight(now)) / 86_400_000)
  return days <= 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`
}

/** "Reframe, Nomo and I Am Sober". */
export function listOf(names: string[]): string {
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`
}

/** The strongest first, in the order given within a level. */
export const byScore = (findings: RunFinding[]) => [...findings].sort((a, b) => (b.score ?? 0) - (a.score ?? 0))

/** The id a finding's panel opens under: the table's, or its own (negative)
 *  when it isn't in the table. */
export const openIdOf = (finding: RunFinding) => finding.finding_id ?? finding.detail?.id ?? null

type TimelineItem<R> = { run: R } | { changes: AppChange[] } | { event: LoopEvent }

/** The timeline's events, newest first. App changes of the same kind made one
 *  after the other in the same place (a chat, or by hand) are one event. */
export function timeline<R extends { started_at: string }>(
  runs: R[], changes: AppChange[], loopEvents: LoopEvent[] = [],
): TimelineItem<R>[] {
  const events: TimelineItem<R>[] = []
  const all = [
    ...runs.map(run => ({ at: Date.parse(run.started_at), run })),
    ...changes.map(change => ({ at: Date.parse(change.at), change })),
    ...loopEvents.map(event => ({ at: Date.parse(event.at), event })),
  ].sort((a, b) => b.at - a.at)
  for (const item of all) {
    const last = events.at(-1)
    if ("run" in item) events.push({ run: item.run })
    else if ("event" in item) events.push({ event: item.event })
    else if (
      last && "changes" in last && last.changes[0].what === item.change.what
      && last.changes[0].chat_id === item.change.chat_id
    ) last.changes.push(item.change)
    else events.push({ changes: [item.change] })
  }
  return events
}

// ── A run's log, as steps ────────────────────────────────────────────────────

export type StepKind = "start" | "fetch" | "sort" | "read" | "group" | "plan" | "other"
/** "failed" didn't stop the run, "stopped" did, "recovered" worked on a second
 *  try, "skipped" was never tried. */
export type StepStatus = "done" | "failed" | "recovered" | "stopped" | "skipped"

export interface StepApp {
  app_id: string | null
  name: string
  reviews: number
  /** Null for a step that finds none (fetching). */
  findings: number | null
  failed: boolean
  /** Why it failed, when the step doesn't already say so for all of them. */
  why: string | null
  /** All of its line in one go, instead of the counts. */
  said?: string
}

export interface RunStep {
  kind: StepKind
  status: StepStatus
  /** What the agent did, in the past tense. */
  label: string
  /** What came out of it: "7 findings". */
  result: string | null
  /** What went wrong, short enough for the step's own row. */
  problem: string | null
  why: string | null
  /** What the run did about it. */
  next: string | null
  details: string[]
  apps: StepApp[]
  /** The agent's note on the run. */
  note: string | null
  /** The log lines it came from, numbered as in the whole log. */
  lines: Array<{ n: number; text: string; error: boolean }>
}

interface Reading { name: string; reviews: number; findings: number | null; error: string | null }

/** A step while its lines are being read. */
interface Draft {
  kind: StepKind
  lines: RunStep["lines"]
  count?: number
  /** The step's closing line came, so an error after it belongs to the next one. */
  over?: boolean
  apps: Reading[]
  reread?: boolean
  error?: string
  stopped?: boolean
  /** Grouping: tried again, off, or how many runs in a row it has failed. */
  second?: boolean
  paused?: boolean
  failures?: number
  notes: string[]
}

const AFTER: Partial<Record<StepKind, StepKind>> = { fetch: "sort", sort: "read", read: "group", group: "plan" }
/** What backend/matcher.py says when Claude's groups break a rule. */
const GROUPING_ERROR = /^(Findings not placed|Matching |Unknown or repeated|New row |Row |Finding \d|Person cites)/

/** The log's lines sorted into steps. A line none of these know starts a step of
 *  its own, unless it continues the error above it (some errors span lines). */
function drafts(run: ActivityRun): Draft[] {
  const steps: Draft[] = []
  const open = (kind: StepKind) => {
    const step: Draft = { kind, lines: [], apps: [], notes: [] }
    steps.push(step)
    return step
  }
  const at = (kind: StepKind) => steps.at(-1)?.kind === kind ? steps.at(-1)! : open(kind)
  // The step an error stopped: the one in progress, or the one that came next.
  const stopIn = (error: string, kind?: StepKind) => {
    const last = steps.at(-1)
    const step = kind ? at(kind) : !last ? open("start") : last.over && AFTER[last.kind] ? open(AFTER[last.kind]!) : last
    step.stopped = true
    step.error = error
    return step
  }

  let inError = false
  run.log_lines.forEach((text, i) => {
    let m: RegExpMatchArray | null = null
    const is = (pattern: RegExp) => (m = text.match(pattern)) !== null
    const part = (n: number) => m![n] ?? ""
    let step: Draft
    let error = false
    // Ends in an error's own words, which can go on in the next line.
    let runsOn = false

    if (text === "Starting scrape...") step = at("fetch")
    else if (is(/^(\d+) raw reviews fetched$/)) {
      step = at("fetch")
      step.count = +part(1)
      step.over = true
    } else if (is(/^(\d+) new reviews across \d+ apps$/)) {
      step = at("sort")
      step.count = +part(1)
      step.over = true
    } else if (text.startsWith("Re-reading ")) {
      step = at("read")
      step.reread = true
    } else if (is(/^Analyzing (.+) \((\d+) reviews\)\.\.\.$/)) {
      step = at("read")
      step.apps.push({ name: part(1), reviews: +part(2), findings: null, error: null })
    } else if (is(/^Re-read (.+) \((\d+) (?:stored )?reviews\): (\d+) findings$/)) {
      step = at("read")
      step.apps.push({ name: part(1), reviews: +part(2), findings: +part(3), error: null })
    } else if (is(/^Error analyzing (.*)$/)) {
      step = at("read")
      const app = step.apps.at(-1)
      const said = app && part(1).startsWith(`${app.name}: `) ? part(1).slice(app.name.length + 2) : part(1)
      if (app) app.error = said
      else step.error = said
      error = runsOn = true
    } else if (steps.length && is(/^(\d+) findings (?:across \d+ apps|from \d+ stored reviews\.)$/)) {
      // With nothing new to read there was no reading step.
      step = steps.at(-1)!
      if (step.kind === "read") step.count = +part(1)
      step.over = true
    } else if (is(/^Grouped (\d+) findings by person( on resume)?$/)) {
      step = part(2) ? open("group") : at("group")
      step.count = +part(1)
      step.second = !!part(2)
      step.over = true
    } else if (is(/^Grouping failed(?: \((\d+) in a row\))?, (.*?): (.*)$/)) {
      step = at("group")
      step.failures = +part(1) || 1
      step.paused = part(2).includes("paused")
      step.error = part(3)
      step.over = error = runsOn = true
    } else if (is(/^Grouping paused: it failed (\d+) runs/)) {
      step = at("group")
      step.failures = +part(1)
      step.paused = step.over = true
    } else if (text === "Running meta-analysis...") step = at("plan")
    else if (text === "Meta-analysis complete") step = at("plan")
    else if (is(/^Didn't queue (.+?) \(\d+\): (.*)$/)) {
      step = at("plan")
      const real = part(2).match(/^that id is (.*)$/)?.[1]
      step.notes.push(`Didn’t suggest ${part(1)}: ${
        real ? `its App Store ID belongs to ${real}` : part(2).startsWith("no App Store") ? "the App Store has no app with its ID" : "couldn’t check it in the App Store"}`)
      runsOn = true
    } else if (is(/^Dropping (.+) \(\d+\): reached low signal threshold$/)) {
      step = at("plan")
      step.notes.push(`Stopped watching ${shortAppName(part(1))}, after too many runs without findings`)
    } else if (is(/^Fatal error: (.*)$/)) {
      step = stopIn(part(1))
      error = runsOn = true
    } else if (is(/^Stopped after error: (.*)$/)) {
      const grouping = GROUPING_ERROR.test(part(1)) || !!run.log_lines[i + 1]?.endsWith(" on resume")
      step = stopIn(part(1), grouping ? "group" : "read")
      error = runsOn = true
    } else if (inError) {
      step = steps.at(-1)!
      error = steps.at(-1)!.lines.at(-1)!.error
      runsOn = true
    } else step = open("other")

    step.lines.push({ n: i + 1, text, error })
    inError = runsOn
  })

  // A run can end without its log saying so.
  if (run.status === "error" && !steps.some(s => s.stopped)) stopIn(run.error_message ?? "")
  return steps
}

/** An error in plain words. One that isn't known here is shown as it is. */
export function plainError(raw: string): string {
  const text = raw.replace(/^[A-Z]\w*(?:Error|Exception|Timeout): /, "")
  const said = text.match(/['"]message['"]: (['"])(.*?)\1[,}]/)?.[2] ?? text
  if (/credit balance is too low/i.test(said)) return "The Claude account is out of credit"
  if (/overloaded/i.test(said)) return "Claude was overloaded"
  if (/^Error code: 429/.test(text)) return "The Claude account hit its rate limit"
  if (text === "Request timed out.") return "Claude took too long to answer"
  if (text === "Connection error.") return "Couldn’t connect to Claude"
  if (/was cut off at max_tokens$/.test(text)) return "Claude’s answer was too long and got cut off"
  if (/was refused$/.test(text)) return "Claude refused to answer"
  if (/returned invalid JSON/.test(text)) return "Claude’s answer came back broken"
  const left = text.match(/^Findings not placed in any row: \[(.*)\]$/)?.[1].split(",").length
  if (left) return `Claude left ${plural(left, "finding")} out`
  const store = text.match(/^(?:Client|Server) error '(.+?)' for url '\S*apple\.com/)?.[1]
  if (store) return `The App Store answered “${store}”`
  return said.trim() || "It didn’t say why"
}

export const COULDNT: Record<StepKind, string> = {
  start: "Couldn’t start", fetch: "Couldn’t fetch reviews from the App Store", sort: "Couldn’t look for new reviews",
  read: "Couldn’t read the reviews", group: "Couldn’t sort the findings", plan: "Couldn’t plan the next run",
  other: "Couldn’t go on",
}
export const UNSORTED = "The findings stay out of the table until they’re sorted"
const across = (names: string[]) => names.length === 1 ? shortAppName(names[0]) : `${names.length} apps`

/** What a step says. */
function say(d: Draft, steps: Draft[], run: ActivityRun): RunStep {
  const idOf = (name: string) => run.apps.find(a => a.name === name)?.app_id ?? null
  const step: RunStep = {
    kind: d.kind, status: "done", label: "", result: null, problem: null, why: null, next: null,
    details: [...d.notes], apps: [], note: null, lines: d.lines,
  }

  if (d.kind === "other") step.label = d.lines.map(l => l.text).join(" ")
  if (d.kind === "plan") step.label = "Planned the next run"

  if (d.kind === "fetch") {
    step.label = d.count ? `Fetched ${plural(d.count, "review")} from the App Store` : "Fetched no reviews from the App Store"
    step.apps = run.apps.filter(a => a.fetched !== null).map(a => (
      { app_id: a.app_id, name: a.name, reviews: a.fetched!, findings: null, failed: false, why: null }))
  }

  if (d.kind === "sort") {
    const fetched = steps.find(s => s.kind === "fetch")?.count ?? 0
    const skipped = fetched - (d.count ?? 0)
    const quiet = run.apps.filter(a => !a.reviews).map(a => shortAppName(a.name))
    step.label = d.count ? `Found ${d.count} new ${d.count === 1 ? "one" : "ones"}` : "Found no new ones"
    if (skipped > 0) step.details.push(`Skipped ${skipped}: seen in an earlier run, too old, too short, or about bugs or ads`)
    if (d.count && quiet.length) step.details.push(`Nothing new in ${listOf(quiet)}`)
  }

  if (d.kind === "read") {
    const ok = d.apps.filter(a => a.error === null)
    const failed = d.apps.filter(a => a.error !== null)
    const reviews = ok.reduce((sum, a) => sum + a.reviews, 0)
    const reasons = new Set(failed.map(a => plainError(a.error!)))
    const same = reasons.size === 1
    const found = d.count ?? (d.reread ? ok.reduce((sum, a) => sum + (a.findings ?? 0), 0) : null)
    step.label = `Read ${plural(reviews, d.reread ? "stored review" : "review")} ${d.reread ? "again " : ""}in ${across(ok.map(a => a.name))}`
    step.result = found === null || !ok.length ? null : found ? plural(found, "finding") : "No findings"
    step.apps = d.apps.map(a => ({
      app_id: idOf(a.name), name: a.name, reviews: a.reviews, failed: a.error !== null,
      findings: a.error !== null ? null : a.findings ?? run.apps.find(b => b.name === a.name)?.found ?? null,
      why: a.error !== null && !same ? plainError(a.error) : null,
    }))
    if (failed.length) {
      step.status = "failed"
      step.problem = `Couldn’t read ${across(failed.map(a => a.name))}`
      if (!ok.length) step.label = step.problem
      if (same) step.why = [...reasons][0]
      const unread = failed.reduce((sum, a) => sum + a.reviews, 0)
      // agent.py leaves them marked as unread, so the next run picks them up.
      step.next = `${ok.length ? "The run went on without " + (failed.length === 1 ? "it" : "them") : "The run went on"}. The next run tries ${
        unread === 1 ? "that review" : `those ${unread} reviews`} again`
    }
  }

  if (d.kind === "group") {
    const listed = run.findings.length
    step.label = !d.count ? "Had no findings to sort"
      : `Sorted ${plural(d.count, "finding")} ${d.second ? "on a second try" : "into the table"}`
    if (d.count && listed && listed < d.count) {
      step.result = `${listed} left`
      step.details.push("Findings about the same need became one, and ones with no potential were left out")
    }
    if (d.error !== undefined && !d.stopped) {
      step.status = "failed"
      step.label = step.problem = COULDNT.group
      step.why = plainError(d.error)
      step.next = UNSORTED
    } else if (d.paused) {
      step.status = "skipped"
      step.label = "Didn’t sort the findings"
      step.problem = "Sorting was off"
      step.why = `It had failed ${d.failures} runs in a row`
      step.next = UNSORTED
    }
  }

  if (d.stopped) {
    const saved = run.findings_count
    step.why = plainError(d.error ?? "")
    if (steps.some(s => s.second)) {
      step.status = "recovered"
      step.label = COULDNT.group
      step.next = "The findings were kept for a second try"
    } else {
      step.status = "stopped"
      if (!d.apps.length) step.label = COULDNT[d.kind]
      step.next = saved ? `The run stopped here. ${saved === 1 ? "The finding it had made was" : `The ${saved} findings it had made were`} saved` : "The run stopped here"
    }
  }
  return step
}

/** The log's own lines under the step they belong to. One that says nothing of
 *  its step belongs to the one before it. */
export function linesByKind(run: ActivityRun): Partial<Record<StepKind, RunStep["lines"]>> {
  const by: Partial<Record<StepKind, RunStep["lines"]>> = {}
  let kind: StepKind = "fetch"
  for (const d of drafts(run)) {
    if (d.kind === "fetch" || d.kind === "read" || d.kind === "group" || d.kind === "plan") kind = d.kind
    const failed = (text: string) => /^(Couldn['’]t|Grouping failed)/.test(text)
    by[kind] = [...(by[kind] ?? []), ...d.lines.map(l => ({ ...l, error: l.error || failed(l.text) }))]
  }
  return by
}

/** What a run did, in order, read out of its log (backend/agent.py writes it). */
export function stepsOf(run: ActivityRun): RunStep[] {
  const all = drafts(run)
  const steps = all.map(d => say(d, all, run))
  // Planning the next run is when it writes the note.
  const noted = steps.findLast(s => s.kind === "plan") ?? steps.at(-1)
  if (noted) noted.note = run.notes
  return steps
}

/** What a step's own row says went wrong, where its name doesn't already. */
export const flagOf = (s: RunStep) =>
  s.status === "stopped" ? "Stopped" : s.problem === s.label || s.status === "recovered" ? "Failed" : s.problem

/** Whether a step has more to show than its own line. */
export const opens = (s: RunStep) => !!(s.why || s.next || s.note || s.details.length || s.apps.length)

/** Why a step went wrong and what the run did next, as one paragraph. */
export const explain = (s: RunStep) => [s.why, s.next].filter(Boolean).map(t => `${t}.`).join(" ")

/** The steps that start out open: the ones that went wrong. */
export const openAtFirst = (steps: RunStep[]) =>
  steps.flatMap((s, i) => ["failed", "stopped", "recovered"].includes(s.status) && opens(s) ? [String(i)] : [])
