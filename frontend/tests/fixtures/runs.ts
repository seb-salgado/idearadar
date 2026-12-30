/** Sample data in the shapes the API returns: every run state and outcome, every
 *  app state, every card state and every kind of choice. For the tests and for
 *  reviews. */
import type {
  AppResult, AppState, CardState, ChangeCardData, Choice, Limits, PlanCardData, Refusal, RunRecord, RunResult, StepKey, StepState, Turn,
} from "../../lib/types.ts"

export const LIMITS: Limits = { max_stars: 3, max_age_days: 180, max_reviews_per_app: 100 }

const NAMES = {
  "6806852882": "Speak City: Language Game", "570060128": "Duolingo", "829587759": "Babbel", "379968583": "Busuu",
  "435588892": "Rosetta Stone Classic (2024)",
}
type AppId = keyof typeof NAMES
const [SPEAK, DUO, BABBEL, BUSUU, ROSETTA] = ["6806852882", "570060128", "829587759", "379968583", "435588892"] as AppId[]

const RETRY: AppState[] = ["empty", "fetch_failed", "read_failed", "not_reached"]
export function app(id: AppId, state: AppState, reviews = 0, findings = 0, more: Partial<AppResult> = {}): AppResult {
  const given = state === "read" || state === "nothing_found"
  return {
    app_id: id, name: NAMES[id], icon_url: null, state, reviews, findings, partial: false,
    oldest_review_at: given ? "2026-12-02T12:00:00+00:00" : null, newest_review_at: given ? "2026-12-22T12:00:00+00:00" : null,
    cut_short_at: null, can_retry: RETRY.includes(state) || !!more.partial, ...more,
  }
}

const KEYS: StepKey[] = ["get_reviews", "read_reviews", "group_findings", "finish_up"]
const steps = (...states: StepState[]) => KEYS.map((key, i) => ({ key, state: states[i] }))
const DONE = steps("done", "done", "done", "done")

/** Every run has its own id, as the server gives them. */
let count = 0
function run(state: RunRecord["state"], more: Partial<RunRecord>): RunRecord {
  const live = ["starting", "running", "stopping"].includes(state)
  return {
    id: `2026-12-23T12:${String(count++).padStart(2, "0")}:00+00:00`, loop_id: 9, loop_name: "Language learning apps", trigger: "chat", scope: "full",
    chat: { chat_id: 4, card_id: "c_7f3a" }, retry_of: null, previous_run_at: null, legacy: false, state, step: null, steps: DONE, limits: LIMITS,
    started_at: "2026-12-23T12:00:00+00:00", ended_at: live ? null : "2026-12-23T12:05:02+00:00", apps: [], result: null, error: null, ...more,
  }
}

function result(more: Partial<RunResult>): RunResult {
  return {
    apps_read: 3, reviews_read: 43, findings: 12, unmet_needs: 10, strongest: "knowing what new words mean before practicing",
    grouping: "done", claude_was_called: true, ungrouped_findings: 0, retry: null, regroup: null, ...more,
  }
}
const nothing = { apps_read: 0, reviews_read: 0, findings: 0, unmet_needs: 0, strongest: null, grouping: "skipped" } as const
const retry = (estimate_usd: number, ...app_ids: AppId[]) => ({ app_ids, estimate_usd })
const LAST_RUN = "2026-12-12T09:12:00+00:00"
const CUT = { cut_short_at: "2026-12-20T12:00:00+00:00" }
const REGROUP = { estimate_usd: 0.55 }
const ALL: AppId[] = [SPEAK, DUO, BABBEL, BUSUU, ROSETTA]
const every = (state: AppState, reviews = 0) => ALL.map(id => app(id, state, reviews))

const THREE = [app(DUO, "read", 18, 5), app(BUSUU, "read", 14, 4), app(ROSETTA, "read", 11, 3)]
const HALFWAY = [app(SPEAK, "empty"), app(DUO, "read", 18, 5), app(BABBEL, "fetch_failed"), app(BUSUU, "reading", 14), app(ROSETTA, "fetched", 11)]
const HALF_STOPPED = [app(SPEAK, "not_reached"), app(DUO, "read", 18, 5), app(BABBEL, "not_reached"), app(BUSUU, "read", 14, 4), app(ROSETTA, "not_reached")]

export const RUNS = {
  starting: run("starting", { steps: steps("waiting", "waiting", "waiting", "waiting"), apps: every("waiting") }),
  getting: run("running", {
    step: "get_reviews", steps: steps("now", "waiting", "waiting", "waiting"),
    apps: [app(SPEAK, "empty"), app(DUO, "fetched", 18), app(BABBEL, "fetching"), app(BUSUU, "waiting"), app(ROSETTA, "waiting")],
  }),
  reading: run("running", { step: "read_reviews", steps: steps("done", "now", "waiting", "waiting"), apps: HALFWAY }),
  readingAll: run("running", {
    step: "read_reviews", steps: steps("done", "now", "waiting", "waiting"), apps: HALFWAY, limits: { ...LIMITS, max_reviews_per_app: null },
  }),
  grouping: run("running", { step: "group_findings", steps: steps("done", "done", "now", "waiting"), apps: THREE }),
  finishing: run("running", { step: "finish_up", steps: steps("done", "done", "done", "now"), apps: THREE }),
  stopping: run("stopping", { step: "read_reviews", steps: steps("done", "now", "waiting", "waiting"), apps: HALFWAY }),
  finished: run("finished", { apps: THREE, result: result({}), loop_id: 10, loop_name: "Big language apps", chat: { chat_id: 4, card_id: "c_2b10" } }),
  finishedOne: run("finished", { apps: [app(DUO, "read", 1, 1)], result: result({ apps_read: 1, reviews_read: 1, findings: 1, unmet_needs: 1 }) }),
  nothingFound: run("finished", {
    apps: [app(DUO, "nothing_found", 80), app(BUSUU, "nothing_found", 60)],
    result: result({ ...nothing, apps_read: 2, reviews_read: 140, grouping: "skipped" }),
  }),
  noNew: run("finished", { previous_run_at: LAST_RUN, apps: every("no_new_reviews"), result: result({ ...nothing, claude_was_called: false }) }),
  noRecent: run("finished", { apps: every("no_recent_reviews"), result: result({ ...nothing, claude_was_called: false }) }),
  nothingUsable: run("finished", { apps: [app(DUO, "nothing_usable", 12)], result: result({ ...nothing, claude_was_called: false }) }),
  nothingMixed: run("finished", {
    apps: [app(DUO, "nothing_usable", 12), app(BUSUU, "no_new_reviews")], result: result({ ...nothing, claude_was_called: false }),
  }),
  gapsEmpty: run("finished_with_gaps", {
    apps: [app(SPEAK, "empty"), app(BABBEL, "empty"), ...THREE], result: result({ retry: retry(1.05, SPEAK, BABBEL) }),
  }),
  gapsEveryKind: run("finished_with_gaps", {
    apps: [app(SPEAK, "empty"), app(DUO, "read", 18, 5, { partial: true }), app(BABBEL, "fetch_failed"), app(BUSUU, "read_failed", 14), app(ROSETTA, "no_new_reviews")],
    result: result({ apps_read: 1, reviews_read: 18, findings: 5, unmet_needs: 4, retry: retry(1.55, SPEAK, DUO, BABBEL, BUSUU) }),
  }),
  gapsNoNew: run("finished_with_gaps", {
    previous_run_at: LAST_RUN,
    apps: [app(SPEAK, "empty"), app(DUO, "no_new_reviews")], result: result({ ...nothing, claude_was_called: false, retry: retry(0.8, SPEAK) }),
  }),
  notGrouped: run("finished_with_gaps", {
    apps: THREE, steps: steps("done", "done", "failed", "done"),
    result: result({ unmet_needs: 0, strongest: null, grouping: "failed", ungrouped_findings: 12, regroup: REGROUP }),
  }),
  partlyGrouped: run("finished_with_gaps", {
    apps: THREE, steps: steps("done", "done", "failed", "done"),
    result: result({ unmet_needs: 7, grouping: "failed", ungrouped_findings: 3, regroup: REGROUP }),
  }),
  groupingPaused: run("finished_with_gaps", {
    apps: THREE, steps: steps("done", "done", "skipped", "done"),
    result: result({ unmet_needs: 0, strongest: null, grouping: "paused", ungrouped_findings: 12, regroup: REGROUP }),
  }),
  lastStepFailed: run("finished_with_gaps", {
    apps: THREE, steps: steps("done", "done", "done", "failed"), result: result({}),
    error: { code: "claude", message: "Claude was overloaded", step: "finish_up" },
  }),
  failed: run("failed", {
    apps: every("fetch_failed"), steps: steps("failed", "skipped", "skipped", "skipped"), ended_at: "2026-12-23T12:01:04+00:00",
    result: result({ ...nothing, claude_was_called: false, retry: retry(1.8, ...ALL) }),
  }),
  failedEmpty: run("failed", {
    apps: every("empty"), steps: steps("failed", "skipped", "skipped", "skipped"),
    result: result({ ...nothing, claude_was_called: false, retry: retry(1.8, ...ALL) }),
  }),
  failedReading: run("failed", {
    apps: every("read_failed", 14), steps: steps("done", "failed", "skipped", "skipped"), result: result({ ...nothing, retry: retry(1.8, ...ALL) }),
    error: { code: "claude", message: "The Claude account is out of credit", step: "read_reviews" },
  }),
  stopped: run("stopped", {
    apps: HALF_STOPPED, steps: steps("done", "stopped", "skipped", "skipped"),
    result: result({
      apps_read: 2, reviews_read: 32, findings: 9, unmet_needs: 0, strongest: null, grouping: "stopped", ungrouped_findings: 9,
      retry: retry(1.3, SPEAK, BABBEL, ROSETTA), regroup: REGROUP,
    }),
  }),
  stoppedEarly: run("stopped", {
    apps: every("not_reached"), steps: steps("stopped", "skipped", "skipped", "skipped"), ended_at: "2026-12-23T12:00:20+00:00",
    result: result({ ...nothing, claude_was_called: false, retry: retry(1.8, ...ALL) }),
  }),
  /** Read one app, which had nothing, and only got some of its reviews. */
  stoppedNoFindings: run("stopped", {
    apps: [app(DUO, "nothing_found", 18, 0, { partial: true }), app(BABBEL, "not_reached")], steps: steps("done", "stopped", "skipped", "skipped"),
    result: result({ ...nothing, apps_read: 1, reviews_read: 18, grouping: "skipped", retry: retry(1.05, DUO, BABBEL) }),
  }),
  interrupted: run("interrupted", {
    apps: HALF_STOPPED, steps: steps("done", "failed", "skipped", "skipped"),
    result: result({
      apps_read: 2, reviews_read: 32, findings: 9, unmet_needs: 0, strongest: null, grouping: "skipped", ungrouped_findings: 9,
      retry: retry(1.3, SPEAK, BABBEL, ROSETTA), regroup: REGROUP,
    }),
  }),
  regrouping: run("running", { scope: "regroup", step: "group_findings", steps: steps("skipped", "skipped", "now", "waiting") }),
  regrouped: run("finished", {
    scope: "regroup", steps: steps("skipped", "skipped", "done", "done"), result: result({ apps_read: 0, reviews_read: 0, findings: 0 }),
  }),
  regroupFailed: run("failed", {
    scope: "regroup", steps: steps("skipped", "skipped", "failed", "skipped"),
    result: result({ ...nothing, grouping: "failed", ungrouped_findings: 12, regroup: REGROUP }),
    error: { code: "claude", message: "Claude was overloaded", step: "group_findings" },
  }),
  /** Apple's feed ended for both of them before the period did. */
  cutShort: run("finished", {
    apps: [app(DUO, "read", 18, 5, CUT), app(BUSUU, "no_recent_reviews", 0, 0, CUT)], result: result({ apps_read: 1, reviews_read: 18, findings: 5, unmet_needs: 4 }),
  }),
  cutShortNoNew: run("finished", {
    previous_run_at: LAST_RUN, apps: [app(DUO, "no_new_reviews", 0, 0, CUT)], result: result({ ...nothing, claude_was_called: false }),
  }),
  legacy: run("finished", {
    legacy: true, trigger: null, limits: null, steps: null, chat: null,
    apps: [app(DUO, "not_recorded", 0, 0, { reviews: null, findings: null })],
  }),
} satisfies Record<string, RunRecord>

/** Every app state, in one run. */
export const APP_STATES: AppState[] = [
  "waiting", "fetching", "fetched", "reading", "read", "nothing_found", "no_new_reviews", "no_recent_reviews",
  "nothing_usable", "empty", "fetch_failed", "read_failed", "not_reached", "not_recorded",
]

// ── Cards ────────────────────────────────────────────────────────────────────

const planApp = (id: AppId) => ({ id, name: NAMES[id], icon_url: null })
const LOSE_IT = { id: "297368629", name: "Lose It!", icon_url: null }
export const CARD_STATES: CardState[] = ["open", "approved", "replaced", "dismissed", "outdated", "loop_deleted"]

export const plan = (more: Partial<PlanCardData> = {}): PlanCardData => ({
  card_id: "c_7f3a", kind: "plan", state: "open", name: "Language learning apps", category: "Education", apps: ALL.map(planApp),
  limits: LIMITS, estimate_usd: 1.8, schedule: "off", loop_id: null, run_id: null, ...more,
})
export const change = (more: Partial<ChangeCardData> = {}): ChangeCardData => ({
  card_id: "c_91be", kind: "change", state: "open", loop_id: 5, base_revision: 12, name: "Calorie tracker apps", add: [], remove: [],
  limits: null, schedule: null, new_name: null, new_category: null, total_apps: 8, run_scope: "none", estimate_usd: null,
  schedule_estimate_usd: null, run_id: null, ...more,
})
export const CHANGES = {
  add: change({ add: [LOSE_IT] }),
  addAndRead: change({ add: [LOSE_IT], run_scope: "added", estimate_usd: 0.8 }),
  remove: change({ remove: [LOSE_IT], total_apps: 6 }),
  limits: change({ limits: { ...LIMITS, max_age_days: 365, max_reviews_per_app: null } }),
  rename: change({ new_name: "Food diary apps" }),
  scheduleOn: change({ schedule: "weekly", schedule_estimate_usd: 2.3 }),
  scheduleOff: change({ schedule: "off", schedule_from: "weekly" }),
  /** It was every month. */
  scheduleMore: change({ schedule: "weekly", schedule_from: "monthly", schedule_estimate_usd: 2.3 }),
  run: change({ run_scope: "full", estimate_usd: 2.3 }),
  readAndRename: change({ add: [LOSE_IT], new_name: "Food diary apps", run_scope: "added", estimate_usd: 0.8 }),
  runAndRename: change({ add: [LOSE_IT], new_name: "Food diary apps", run_scope: "full", estimate_usd: 2.55 }),
  readAndSchedule: change({ add: [LOSE_IT], schedule: "weekly", run_scope: "added", estimate_usd: 0.8, schedule_estimate_usd: 2.55 }),
  several: change({ add: [LOSE_IT], new_name: "Food diary apps", schedule: "monthly", schedule_estimate_usd: 2.55 }),
} satisfies Record<string, ChangeCardData>

// ── Choices, turns and refusals ──────────────────────────────────────────────

const choice = (label: string, kind: Choice["kind"], price_usd: number | null = null, used = false): Choice => (
  { action_id: `a_${label}`, label, kind, price_usd, used }
)
export const CHOICES = {
  reply: [choice("Language learning", "reply"), choice("Learning to code", "reply"), choice("Math for kids", "reply")],
  readNow: [choice("Read now", "run", 0.8), choice("Not now", "dismiss")],
  answered: [choice("Read now", "run", 0.8, true), choice("Not now", "dismiss")],
  retry: [choice("Retry both", "retry", 1.05)],
  regroup: [choice("Try sorting again", "regroup", 0.55)],
  both: [choice("Read the other 3", "retry", 1.3), choice("Sort findings", "regroup", 0.55)],
} satisfies Record<string, Choice[]>

type AssistantTurn = Extract<Turn, { role: "assistant" }>
const says = (text: string, more: Partial<AssistantTurn> = {}): AssistantTurn => (
  { role: "assistant", status: "done", error: null, searched_apps: null, text, cards: [], choices: [], ...more }
)
export const REPLIES = {
  done: says("Your calorie loop watches seven apps."),
  searched: says("I put five language learning apps in a new loop.", { searched_apps: 5 }),
  searchedOne: says("Added. Do you want me to read its reviews now?", { searched_apps: 1, choices: CHOICES.readNow }),
  pending: says("", { status: "pending" }),
  pendingSearched: says("", { status: "pending", searched_apps: 4 }),
  failed: says("", { status: "failed", error: { code: "claude", message: "Claude was overloaded. Send that again." } }),
} satisfies Record<string, AssistantTurn>

/** Two plans approved in one chat, each with the run it started. */
export const TURNS: Turn[] = [
  { role: "user", text: "Find unmet needs in language learning apps" },
  { ...REPLIES.searched, cards: [plan({ state: "approved", loop_id: 9, run_id: RUNS.gapsEmpty.id })] },
  { role: "user", text: "Start loop", action_id: "c_7f3a" },
  { role: "run", run_id: RUNS.gapsEmpty.id },
  { role: "result", run_id: RUNS.gapsEmpty.id, choices: CHOICES.retry },
  { role: "user", text: "Make another one with only the big three" },
  says("I put three apps in a new loop.", {
    cards: [plan({
      card_id: "c_2b10", state: "approved", name: "Big language apps", apps: RUNS.finished.apps.map(a => planApp(a.app_id as AppId)),
      estimate_usd: 1.3, loop_id: 10, run_id: RUNS.finished.id,
    })],
  }),
  { role: "user", text: "Start loop", action_id: "c_2b10" },
  { role: "run", run_id: RUNS.finished.id },
  { role: "result", run_id: RUNS.finished.id, choices: [] },
]

export const REFUSED: Refusal = {
  code: "another_run", message: "Baby sleep apps is running. Start this when it’s done.", loop_id: 5, run_id: "2026-12-23T11:50:00+00:00",
}
