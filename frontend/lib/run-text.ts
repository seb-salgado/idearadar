/**
 * What a run says, everywhere it's shown: its header, its steps, a line for
 * each app, and the message it ends with. Imports only plain logic, so it also
 * runs under plain `node` (tests/).
 */
import { listOf } from "./activity.ts"
import { displayName, plural } from "./format.ts"
import { countriesOf } from "./countries.ts"
import { starsText } from "./limits.ts"
import { shortAppName } from "./search.ts"
import type { AppResult, AppState, ChangeCardData, Limits, RunRecord, StepKey, StepState } from "./types.ts"

export const isLive = (run: RunRecord) => run.state === "starting" || run.state === "running" || run.state === "stopping"

const MISSING: AppState[] = ["empty", "fetch_failed", "read_failed"]
const wasRead = (a: AppResult) => a.state === "read" || a.state === "nothing_found"
/** Its last answer, whatever that is. */
export const isOver = (state: AppState) => !["waiting", "fetching", "fetched", "reading"].includes(state)

// ── The run ──────────────────────────────────────────────────────────────────

const STEPS: Record<StepKey, { name: string; now: string }> = {
  get_reviews: { name: "Get reviews", now: "Getting reviews" },
  read_reviews: { name: "Read reviews", now: "Reading reviews" },
  group_findings: { name: "Sort findings", now: "Sorting findings" },
  finish_up: { name: "Finish up", now: "Finishing up" },
}

/** What it's doing, without counts, or how it ended. */
export function activityOf(run: RunRecord): string {
  if (run.state === "starting") return "Starting"
  if (run.state === "stopping") {
    const reading = run.apps.find(a => a.state === "reading")
    return reading ? `Stopping after ${shortAppName(reading.name)}` : "Stopping"
  }
  if (run.state === "running") return run.step ? STEPS[run.step].now : "Running"
  const ms = run.ended_at ? Date.parse(run.ended_at) - Date.parse(run.started_at) : null
  const [ended, link] = run.state === "stopped" ? ["Stopped", "after"] : run.state === "failed" ? ["Failed", "after"]
    : run.state === "interrupted" ? ["Interrupted", "after"] : ["Finished", "in"]
  return ms === null ? ended : `${ended} ${link} ${Math.max(1, Math.round(ms / 60_000))} min`
}

/** What a screen reader hears. It changes once a step, and says there are gaps,
 *  which on screen the message under it does. */
export const spokenOf = (run: RunRecord) => run.state === "finished_with_gaps" ? "Finished with gaps" : activityOf(run)

export interface Said { key: string | null; words: string }
/** What a screen reader hears next about a run: each step once, and only while
 *  its place is on screen. What happened meanwhile isn't news afterwards. */
export function sayOnce(before: Said, run: RunRecord | null, shown: boolean): Said {
  const key = run ? `${run.id} ${spokenOf(run)}` : before.key
  if (key === before.key && (shown || !before.words)) return before
  return { key, words: shown && run ? spokenOf(run) : "" }
}

/** The same, with how far it is: "Reading reviews, 3 of 5 apps". */
export function runLabel(run: RunRecord): string {
  const label = activityOf(run)
  if (run.state !== "running" || !run.apps.length) return label
  const of = (done: number) => `${label}, ${done} of ${plural(run.apps.length, "app")}`
  if (run.step === "get_reviews") return of(run.apps.filter(a => a.state !== "waiting" && a.state !== "fetching").length)
  return run.step === "read_reviews" ? of(run.apps.filter(a => isOver(a.state)).length) : label
}

export const clock = (s: number) => s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`

/** We only know how long a run of up to 100 reviews an app takes. */
export const usualTimeOf = (cap: number | null | undefined) =>
  cap != null && cap <= 100 ? "This usually takes 3 to 10 minutes." : null

const STEP_STATES: Record<StepState, string> = {
  waiting: "Waiting", now: "Now", done: "Done", failed: "Failed", stopped: "Stopped", skipped: "Skipped",
}

export interface StepWords {
  key: StepKey
  name: string
  state: StepState
  /** Its state in words, where the icon is all that shows it. */
  spoken: string | null
  /** What came of it. */
  meta: string | null
  /** The apps' lines go under it. */
  apps: boolean
}

export function stepsOfRun(run: RunRecord): StepWords[] {
  const steps = run.steps ?? []
  const under: StepKey = steps[0]?.state === "failed" ? "get_reviews" : "read_reviews"
  // Unknown when one of them is.
  const sum = (list: AppResult[], what: "reviews" | "findings") =>
    list.some(a => a[what] === null) ? undefined : list.reduce((n, a) => n + (a[what] ?? 0), 0)
  const came = (n: number | undefined, word: string) => n ? plural(n, word) : null
  const madeOf: Record<StepKey, () => string | null> = {
    get_reviews: () => came(sum(run.apps.filter(a => a.state !== "nothing_usable"), "reviews"), "review"),
    read_reviews: () => came(sum(run.apps, "findings"), "finding"),
    group_findings: () => came(run.result?.unmet_needs, "unmet need"),
    finish_up: () => null,
  }
  return steps.map(({ key, state }) => {
    const says = state === "failed" || state === "stopped" || state === "skipped"
    return {
      key, state, name: STEPS[key].name, spoken: says ? null : STEP_STATES[state],
      meta: says ? STEP_STATES[state] : state === "done" ? madeOf[key]() : null,
      apps: key === under && run.apps.length > 0,
    }
  })
}

// ── An app ───────────────────────────────────────────────────────────────────

/** What an app's line says. "1–3★" is drawn with the app's own star. An old
 *  run can lack the counts, and then so does the line. */
export function appLine(app: AppResult, limits?: Limits | null): string {
  const reviews = app.reviews === null ? null : plural(app.reviews, "review")
  const within = reviews ? ` in ${reviews}` : ""
  const line: Record<AppState, string> = {
    waiting: "Waiting", fetching: "Getting reviews", fetched: "Waiting", reading: reviews ? `Reading ${reviews}` : "Reading",
    read: app.findings !== null ? plural(app.findings, "finding") : reviews ? `Read ${reviews}` : "Read",
    nothing_found: `No unmet needs${within}`,
    no_new_reviews: "No new reviews", no_recent_reviews: `No ${limits && limits.max_age_days === null ? "" : "recent "}${starsText(limits)} reviews found`,
    nothing_usable: `Nothing usable${within}`, empty: "Apple returned no reviews",
    fetch_failed: "Couldn’t get reviews", read_failed: "Couldn’t be read", not_reached: "Not reached",
    not_recorded: "Not recorded",
  }
  return line[app.state] + (app.partial && isOver(app.state) ? ", some reviews missing" : "")
}

/** What the app list says of one the loop never read a review of: what came of
 *  it the last time, or that it wasn't tried yet. */
export function neverRead(last: AppState | undefined): string | null {
  const said: Partial<Record<AppState, string | null>> = {
    read: null, nothing_found: null, no_new_reviews: "No new reviews", no_recent_reviews: "No recent reviews", nothing_usable: "Nothing usable",
    empty: "No reviews returned", fetch_failed: "Couldn’t get reviews", read_failed: "Couldn’t be read",
  }
  const words = last && said[last]
  return words === undefined ? "Not read yet" : words
}

/** The days its reviews cover: "Dec 20 to Dec 23". */
export function coverage(app: AppResult): string | null {
  if (!app.oldest_review_at || !app.newest_review_at) return null
  const [from, to] = [new Date(app.oldest_review_at), new Date(app.newest_review_at)]
  const year = from.getFullYear() === to.getFullYear() ? undefined : "numeric"
  const [a, b] = [from, to].map(d => d.toLocaleDateString("en-US", { month: "short", day: "numeric", year }))
  return a === b ? a : `${a} to ${b}`
}

// ── What came of it ──────────────────────────────────────────────────────────

/** Words, with the ones that stand out in the middle. */
export type Paragraph = string | [string, string, string]
export interface ResultWords {
  paragraphs: Paragraph[]
  /** There is something to see in the table. */
  viewFindings: boolean
}
export interface LoopBefore {
  /** It had findings already. */
  hasFindings?: boolean
}

const names = (apps: AppResult[]) => listOf(apps.map(a => shortAppName(a.name)))
const sentence = (text: string) => /[.!?]$/.test(text) ? text : `${text}.`
const upperFirst = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)
const MAYBE = "I can’t tell why, but it can be temporary."

/** "Speak City and Babbel’s". */
const possessive = (apps: AppResult[]) => names(apps).replace(/s?$/, end => end ? "s’" : "’s")
/** The state every app shares. Not one with pages missing, which says more. */
const shared = (run: RunRecord): AppState | null => {
  const [first] = run.apps
  return first && run.apps.every(a => a.state === first.state && !a.partial) ? first.state : null
}

const lastDays = (days: number) => days === 365 ? "last year" : days === 1 ? "last day" : `last ${days} days`

/** Apple's feed ended before the period did, for an app that has its answer. */
const cutShort = (a: AppResult) => !!a.cut_short_at && !MISSING.includes(a.state) && a.state !== "not_reached" && isOver(a.state)

/** How far back the reviews went where Apple's feed ended too soon. */
function reachOf(run: RunRecord): string[] {
  const year = new Date(run.started_at).getFullYear()
  const cut = run.apps.filter(cutShort)
  const none = cut.filter(a => a.state === "no_recent_reviews")
  const among = `no ${starsText(run.limits)} among them`
  const parts = cut.map((a, i) => {
    const at = new Date(a.cut_short_at!)
    const day = at.toLocaleDateString("en-US", { month: "short", day: "numeric", year: at.getFullYear() === year ? undefined : "numeric" })
    return `for ${shortAppName(a.name)} ${i ? "" : "they go back "}to ${day}${none.length === cut.length ? `, with ${among}` : ""}`
  })
  if (!parts.length) return []
  const last = parts.pop()!
  // Beside apps that did have some, they get their own sentence.
  const without = none.length && none.length < cut.length ? ` ${possessive(none)} had ${among}.` : ""
  const where = countriesOf(run.limits).length > 1 ? " from each country" : ""
  return [`Apple only shares the newest reviews${where}. ${upperFirst(parts.length ? `${parts.join(", ")}, and ${last}` : last)}.${without}`]
}

/** What came of each app, unless it's in the count of the ones that were read.
 *  A paragraph for each way one gave no answer, or only part of one, then what
 *  trying again wouldn't change. */
function gapsOf(run: RunRecord): string[] {
  const of = (state: AppState) => run.apps.filter(a => a.state === state)
  const [empty, unfetched, unread] = [of("empty"), of("fetch_failed"), of("read_failed")]
  const partial = run.apps.filter(a => a.partial && !MISSING.includes(a.state))
  const missed = run.apps.filter(a => a.state === "not_reached" || !isOver(a.state))
  const [old, unusable, same, unknown] = [of("no_recent_reviews").filter(a => !cutShort(a)), of("nothing_usable"), of("no_new_reviews"), of("not_recorded")]
  // The count says it when none of them had any.
  const without = of("read").length ? of("nothing_found") : []
  const quiet = [
    old.length && `${names(old)} had no ${run.limits ? "" : "recent "}${starsText(run.limits)} reviews${run.limits?.max_age_days ? ` from the ${lastDays(run.limits.max_age_days)}` : ""}.`,
    unusable.length && `${possessive(unusable)} reviews were too short or off topic to use.`,
    same.length && `${names(same)} had nothing new since the last run.`,
    without.length && `I found no unmet needs worth building on for ${names(without)}.`,
    unknown.length && `What came of ${run.legacy && unknown.length === run.apps.length ? "each app" : names(unknown)} wasn’t recorded.`,
  ].filter(p => typeof p === "string")
  return [
    empty.length && `Apple’s review feed came back empty for ${names(empty)}. ${MAYBE}`,
    unfetched.length && `Apple’s review feed didn’t answer for ${names(unfetched)}.`,
    unread.length && `I got the reviews for ${names(unread)} but couldn’t read them.`,
    partial.length && `I only got some of the reviews for ${names(partial)}.`,
    // Unless it was every one, which the run's own sentence says.
    missed.length && (missed.length < run.apps.length || run.state.startsWith("finished")) && `I didn’t get to ${names(missed)}.`,
    quiet.length && quiet.join(" "),
    ...reachOf(run),
  ].filter(p => typeof p === "string")
}

/** Nothing was read, though the run finished. */
function nothingToRead(run: RunRecord): string[] {
  const all = shared(run)
  if (all === "no_new_reviews") {
    const day = run.previous_run_at && new Date(run.previous_run_at).toLocaleDateString("en-GB", { day: "numeric", month: "long" })
    return [day ? `Nothing new since the last run on ${day}.` : "Nothing new since the last run.", ...reachOf(run)]
  }
  return all === "no_recent_reviews" || all === "nothing_usable" ? gapsOf(run) : ["I found no new reviews I could use.", ...gapsOf(run)]
}

function whyFailed(run: RunRecord): string {
  const all = shared(run)
  if (all === "fetch_failed") return "Apple’s review feed didn’t answer."
  if (all === "empty") return `Apple’s review feed came back empty. ${MAYBE}`
  const why = run.error ? [sentence(run.error.message)] : all === "read_failed" ? ["I got the reviews but couldn’t read them."] : []
  // What they share is that none were read, which the message starts with.
  return [...why, ...(all === "read_failed" ? [] : gapsOf(run))].join(" ")
}

/** Why sorting failed, when that says more than that it did. */
const whyUnsorted = (run: RunRecord) => run.error && run.error.code !== "grouping_failed" ? sentence(run.error.message) : ""

const NONE_WORTH = "found no unmet needs worth building on."

/** How many findings that waited from earlier runs it sorted. */
const sortedEarlier = (run: RunRecord) => {
  const r = run.result
  return !r || (r.ungrouped_findings && !r.unmet_needs) ? 0 : r.earlier_findings ?? 0
}
/** " That gave 8 unmet needs.", with the number apart. */
const gave = (n: number) => n ? [" That gave ", plural(n, "unmet need"), "."] : [" That gave no unmet needs worth building on."]

/** What a run did that also sorted findings from earlier ones, for after "I" or
 *  "The agent". Every second part is one to stress. Null for any other run. */
export function sortedToo(run: RunRecord): string[] | null {
  const n = sortedEarlier(run)
  if (!n || (run.state !== "finished" && run.state !== "finished_with_gaps")) return null
  const r = run.result!
  const [needs, ...rest] = gave(r.unmet_needs)
  if (run.scope === "regroup") return ["sorted ", plural(n, "finding"), `.${needs}`, ...rest]
  const earlier = plural(n, "earlier finding")
  return r.apps_read
    ? ["read ", plural(r.reviews_read, "review"), ` from ${plural(r.apps_read, "app")} and sorted `, earlier, ` too.${needs}`, ...rest]
    : ["found nothing new to read, but sorted ", earlier, `.${needs}`, ...rest]
}
/** The same for a run that failed to read anything. */
const stillSorted = (run: RunRecord) => {
  const n = sortedEarlier(run)
  return n ? `I still sorted ${plural(n, "earlier finding")}.${gave(run.result!.unmet_needs).join("")}` : ""
}

/** The message a run ends with. Null while it's going, and for an old run,
 *  where too little was recorded. */
export function resultOf(run: RunRecord, before: LoopBefore = {}): ResultWords | null {
  if (isLive(run) || run.legacy) return null
  const r = run.result
  const free = r?.claude_was_called === false ? ["Nothing was charged."] : []
  const readApps = run.apps.filter(wasRead).length
  const withFindings = run.apps.filter(a => a.state === "read" && a.findings !== 0).length
  const of = plural(run.apps.length, "app")
  const kept = withFindings ? `I kept the findings from ${withFindings} of ${of}.` : `I read ${readApps} of ${of} and ${NONE_WORTH}`
  const words = (viewFindings: boolean, ...paragraphs: Paragraph[]) => ({ paragraphs, viewFindings })
  const said = (...sentences: string[]) => sentences.filter(Boolean).join(" ")
  const regroup = run.scope === "regroup"
  // Findings that aren't sorted yet can't be seen in the table.
  const inTable = !!r?.unmet_needs

  if (run.state === "interrupted") {
    // Only that it stopped answering isn't a cause.
    const cause = run.error && run.error.code !== "interrupted" ? sentence(run.error.message) : ""
    return words(inTable, said("The run was cut short.", cause, readApps ? kept : "I hadn’t read any reviews yet.", ...free), ...unsorted(run), ...gapsOf(run))
  }
  if (run.state === "stopped") {
    if (regroup) return words(false, said("Stopped. The findings are saved, but not all of them are in the table.", ...free))
    return readApps ? words(inTable, `Stopped. ${kept}`, ...unsorted(run), ...gapsOf(run))
      : words(false, said("Stopped. I hadn’t read any reviews yet.", ...free), ...gapsOf(run))
  }
  if (run.state === "failed") {
    if (regroup) return words(false, said("I couldn’t sort the findings into the table.", whyUnsorted(run), "They’re still saved.", ...free))
    const sorted = stillSorted(run)
    return words(inTable, said(
      "The run failed before it read any reviews.", whyFailed(run), ...free, sorted || (before.hasFindings ? "Your earlier findings haven’t changed." : ""),
    ))
  }
  if (!r) return words(false, readApps ? kept : "The run finished.", ...gapsOf(run))

  const needs = plural(r.unmet_needs, "unmet need")
  const read = `I read ${plural(r.reviews_read, "review")} from ${plural(r.apps_read, "app")}`
  const too = sortedToo(run)
  const did = too ? `I ${too.join("")}` : regroup ? `I sorted the findings into ${needs}.` : `${read} and found ${needs}.`
  const rest = [...gapsOf(run), ...lastStep(run)]
  if (r.unmet_needs) {
    const opening: Paragraph = r.strongest ? [`${did} The strongest is `, upperFirst(displayName(r.strongest)), /[.!?]$/.test(r.strongest) ? "" : "."] : did
    return words(true, opening, ...unsorted(run), ...rest)
  }
  if (too) return words(!!before.hasFindings, did, ...rest)
  if (r.ungrouped_findings) return words(false, said(r.apps_read && !regroup ? `${read}.` : "", ...unsorted(run)), ...rest)
  if (regroup) return words(false, "None of the findings were unmet needs worth building on.")
  if (r.apps_read) return words(false, `${read} and ${NONE_WORTH}`, ...rest)
  return words(!!before.hasFindings, ...nothingToRead(run), ...lastStep(run))
}

/** What's left to say under the card with its unmet needs, which already says
 *  how many reviews it read and what it found. */
export function underCard(run: RunRecord, words: ResultWords): Paragraph[] {
  const [first, ...rest] = words.paragraphs
  if (!run.state.startsWith("finished")) return words.paragraphs
  if (!sortedToo(run) || run.scope === "regroup") return rest
  return [typeof first === "string" ? first : first[0].replace(/ The strongest is $/, ""), ...rest]
}

const lastStep = (run: RunRecord) => run.error?.step === "finish_up" ? ["The run’s last step failed, but the findings are saved."] : []

/** What Activity's own sentence about a run leaves out, in the chat's words. */
export function gapWords(run: RunRecord): string[] {
  if (isLive(run)) return []
  // An old one's log has the rest.
  if (run.legacy) return gapsOf({ ...run, apps: run.apps.filter(a => MISSING.includes(a.state) || a.partial || a.state === "not_recorded") })
  const free = run.result?.claude_was_called === false ? "Nothing was charged." : ""
  const said = (...sentences: string[]) => [sentences.filter(Boolean).join(" ")]
  if (run.state === "failed") {
    if (run.scope === "regroup") return said(whyUnsorted(run), "They’re still saved.", free)
    const all = shared(run)
    return said(all === "not_reached" ? "I hadn’t read any reviews yet." : "", whyFailed(run), free, stillSorted(run))
  }
  // Its sentence says there was nothing new.
  const gaps = shared(run) === "no_new_reviews" && !run.result?.apps_read ? reachOf(run) : gapsOf(run)
  return [...unsorted(run), ...gaps, ...lastStep(run)]
}

/** The same as plain words. */
export const textOf = (words: ResultWords | null) => words && words.paragraphs.map(p => typeof p === "string" ? p : p.join("")).join(" ")

/** What the Findings tab says when it's empty. `run` is the loop's last one, or
 *  null before its first. `ratedOut`: a finding was just rated out of it. */
export function emptyFindings(run: RunRecord | null, ratedOut = false): string {
  if (ratedOut || run?.result?.unmet_needs) return "Every finding is rated not an opportunity, so none are shown."
  if (!run) return "This watchlist hasn’t run yet. Findings appear here once it has."
  if (run.legacy && !run.result) return "There’s no record of what the last run found."
  if (run.result?.ungrouped_findings) return "The last run’s findings are saved, but they aren’t sorted into the table yet."
  if (run.state === "failed" && run.scope !== "regroup") return "The last run failed before it read any reviews, so there are no findings yet."
  if (run.state === "stopped") return "The last run was stopped before it found anything."
  if (run.state === "interrupted") return "The last run was cut short before it found anything."
  if (run.result?.apps_read) return `The last run read ${plural(run.result.reviews_read, "review")} and ${NONE_WORTH}`
  return run.scope === "regroup" ? "None of the findings were unmet needs worth building on." : "The last run found no new reviews it could use."
}

/** Findings that were saved but aren't in the table. */
function unsorted(run: RunRecord): string[] {
  const r = run.result
  if (!r?.ungrouped_findings) return []
  const n = r.ungrouped_findings
  const them = n === 1 ? "it" : "them"
  if (r.unmet_needs) return [`I couldn’t sort ${plural(n, "other finding")} into the table.`]
  if (r.grouping === "stopped" || r.grouping === "skipped") return [`I didn’t get to sort ${them} into the table.`]
  return [`I found ${plural(n, "unmet need")} but couldn’t sort ${them} into the table.`]
}

// ── Buttons ──────────────────────────────────────────────────────────────────

/** What trying the missing apps again is called. */
export function retryLabel(run: RunRecord): string {
  const ids = run.result?.retry?.app_ids ?? []
  const n = ids.length
  if (run.state === "stopped") {
    if (!run.apps.some(wasRead)) return "Start again"
    // One that was read, but only in part, isn't one of the others.
    if (!run.apps.some(a => wasRead(a) && ids.includes(a.app_id))) return n === 1 ? "Read the other one" : `Read the other ${n}`
  }
  if (run.state === "failed" || run.state === "interrupted" || n < 2) return "Try again"
  return n === 2 ? "Retry both" : `Retry all ${n}`
}
/** What sorting its findings into the table is called. */
export const regroupLabel = (run: RunRecord) =>
  run.result?.grouping === "failed" || run.result?.grouping === "paused" ? "Try sorting again" : "Sort findings"

/** Which apps approving a change reads right away, when that isn't just the ones
 *  it adds. */
export function readsNow(card: ChangeCardData): string | null {
  if (card.run_scope !== "full") return null
  return card.total_apps === 1 ? "1 app" : `All ${card.total_apps} apps`
}

/** What approving a change is called. */
export function approveLabel(card: ChangeCardData): string {
  const app = (n: number) => n === 1 ? "app" : "apps"
  const { add, remove } = card
  const other = [card.limits, card.new_name, card.new_category, card.schedule].filter(x => x !== null).length
  const changes = other + (add.length ? 1 : 0) + (remove.length ? 1 : 0)
  if (card.run_scope !== "none") {
    if (!changes) return "Run now"
    if (changes === 1 && add.length) return card.run_scope === "added" ? "Add and read" : "Add and run"
    return "Save and run"
  }
  if (changes !== 1) return "Save changes"
  if (add.length) return `Add ${app(add.length)}`
  if (remove.length) return `Remove ${app(remove.length)}`
  if (card.new_name) return "Rename watchlist"
  if (card.schedule === "off") return "Turn off schedule"
  if (card.schedule) return (card.schedule_from ?? "off") === "off" ? "Turn on schedule" : "Save changes"
  return "Save change"
}
/** The price it's approved at: of the run it starts, or each one it schedules. */
export const approvePrice = (card: ChangeCardData) => card.estimate_usd ?? card.schedule_estimate_usd
