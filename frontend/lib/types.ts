export interface Idea {
  id: number
  source_id: string
  platform: "hackernews" | "appstore"
  source_type: "post" | "comment" | "review"
  parent_title: string | null
  title: string | null
  body: string
  url: string
  channel: string | null
  upvotes: number | null
  post_created_at: string
  scraped_at: string
  category: string | null
  signal_strength: "high" | "medium" | "low" | null
  summary: string | null
  star_rating: number | null
  theme: string | null
  app_rating_count: number | null
  developer_reply_text: string | null
  developer_replied_at: string | null
  bookmarked: number
  notes: string | null
}

export interface IdeaFilters {
  signal_strength?: string
  source_type?: string
  search?: string
  bookmarked?: boolean
  platform?: string
  theme?: string
}

export interface Theme {
  theme: string
  count: number
}

export interface SchedulerSettings {
  enabled: boolean
  interval: "weekly" | "biweekly" | "monthly"
}

// The analyzer's hard_to_fix tests (backend/analyzer.py, HARD_TO_FIX_TESTS).
export type HardToFixTest = "business_model" | "data_ops" | "cross_app" | "different_user" | "none"

// The reasons behind an opportunity score, parsed by the API from
// findings.opportunity_signals or, for a finding merged from several,
// opportunities.signals (as SharedSignals). Quote values look like `"quote" [6]`.
export interface OpportunitySignals {
  user: string | null
  hard_to_fix: { test: HardToFixTest; why: string } | null
  workaround: string | null
  pay_or_switch: string | null
  intensity: string | null
  counter_evidence: string | null
}

// A merged finding's signals have no `user`: its name already says who
// (backend/matcher.py, SIGNAL_KEYS).
export type SharedSignals = Omit<OpportunitySignals, "user">

// A review a finding cites, from raw_reviews via finding_reviews.
export interface SourceReview {
  source_id: string
  star_rating: number | null
  title: string | null
  body: string
  post_created_at: string
  /** The App Store it was written in. Null for older ones, all from the US. */
  country?: string | null
  /** Only on a review written in another language: its own words. Then
   *  `title` and `body` are the English. */
  original?: { title: string | null; body: string }
}

// ── Grouping (spec 2026-10-03) ──────────────────────────────────────────────

/** The user's call on a finding's opportunity potential, kept as ground truth for the evals. */
export interface RowRating {
  verdict: "agree" | "disagree"
  /** What the user says it is: 1 Very low … 5 Very high, 0 not an opportunity. */
  level: number
  /** Claude's level at rating time. */
  claude_score: number | null
  note: string | null
  created_at: string
  updated_at: string
}

/** One app a finding was found in, with its own reviews. */
export interface FoundIn {
  app_id: string
  /** The app's newest App Store name. */
  app_name: string
  icon_url: string | null
  review_count: number
  /** Every run's reviews in this app, once each, newest first. */
  source_reviews: SourceReview[]
  evidence_quotes: string[]
}

/** One unmet need, whichever apps it was found in: a row of the Findings table
 *  (GET /api/people). Ones scored 0 (by Claude, or by the user's rating) never reach
 *  the dashboard. */
export interface Finding {
  id: number
  /** Short unmet-need statement, shared across the table and detail panel. */
  name: string
  description: string
  /** The level it shows: the user's once rated (0 hides it), else Claude's. */
  score: number | null
  /** 1–5. Claude's level across every app and run; 5 is High (4) in two or more apps. */
  claude_score: number | null
  /** The user's agree / disagree, or null when it isn't rated. */
  rating: RowRating | null
  rationale: string | null
  /** Without a `user` when the finding was merged from several. */
  signals: OpportunitySignals | SharedSignals | null
  /** What `claude_score` rests on, from when the need was last scored. `signals` can be older. */
  score_signals: SharedSignals | null
  /** Most reviews first. */
  apps: FoundIn[]
  /** Distinct reviews, in all its apps. */
  review_count: number
  /** When a run last added to it. */
  updated_at: string | null
  /** New reviews since the user last opened it (or never opened). */
  is_new: boolean
}

/** Findings not sorted yet aren't in the Findings table or the Insights tab. */
export interface GroupingStatus {
  ungrouped: number
  /** Sorting them now, from the loop's last run. Null when none are left. */
  regroup?: { run_id: string; estimate_usd: number } | null
}

export interface AppStatus {
  app_id: string
  app_name: string
  status: "active" | "queued" | "excluded"
  weak_signal: boolean
  last_scraped: string | null
  findings_this_run: number
  icon_url?: string | null
}

export interface AgentState {
  loop_id: number | null
  loop_name: string | null
  last_run: string | null
  active_domain: string | null
  observations: string | null
  apps_to_try_next: Array<{ id: string; name: string }>
  excluded_apps: string[]
  weak_signal_apps: Array<{ id: string; name: string; count: number }>
}

export interface Loop {
  id: number
  name: string
  category: string
  schedule_enabled: number   // 0 | 1 — the on/off switch (0 = never autoruns)
  schedule_interval: string | null
  /** When it next runs by itself (ISO date), null while the schedule is off. In the
   *  past: the run was missed and starts within a minute, or after the one going now. */
  next_run_at: string | null
  curated_apps: string[]
  app_names: Record<string, string>
  agent_state: Record<string, unknown>
  created_at: string
  /** Goes up with every change the user can see. */
  revision: number
  /** What a run reads now. */
  limits: Limits
  /** What the Run button costs, at most. */
  full_run_estimate_usd: number
  /** The newest one, going or over. */
  latest_run: { state: RunState; id: string } | null
  /** Results came in since it was last opened. */
  unread: boolean
  /** By app id: whether this loop has read any of its reviews. */
  has_been_read: Record<string, boolean>
  /** By app id: what came of it in the last run that included it. */
  last_outcome?: Record<string, { state: AppState; run_id: string } | null>
}

/** An app in a loop plan, as the App Store names it. */
export interface PlanApp {
  id: string
  name: string
  icon_url: string | null
}

/** The plan kept with a loop made in a chat before chats were saved. */
export interface LoopPlan {
  name: string
  category: string
  apps: PlanApp[]
  /** Roughly the most the first run costs, in dollars. */
  estimate_usd: number
  /** Which reviews a run reads (config.yaml). */
  reads: { min_stars?: number; max_stars: number; max_age_days: number | null; max_reviews_per_app: number | null; countries?: string[] }
}

export interface SetupMessage {
  role: "user" | "assistant"
  content: string
  /** The plan an assistant turn proposed, if any. */
  plan?: LoopPlan | null
}

/** How often a loop runs by itself. */
export type RepeatValue = "off" | "weekly" | "biweekly" | "monthly"

/** Kept on a loop (agent_state.setup) made in a chat before chats were saved. */
export interface LoopSetup {
  request: string
  messages: SetupMessage[]
  plan: LoopPlan
  started_at: string | null
}

// Fields the PATCH /api/loops/{id} endpoint accepts. Booleans here map to the
// 0/1 columns server-side, so they are looser than the Loop row shape.
export interface LoopUpdate {
  name?: string
  category?: string
  schedule_enabled?: boolean
  schedule_interval?: string | null
  curated_apps?: string[]
  app_names?: Record<string, string>
  limits?: Limits
  /** What each run costs, as it was shown. Turning a schedule on needs it. */
  price_usd?: number
}


// ── Insights tab (plan section 8) ──────────────────────────────────────────────

/** What a 1–3★ review is about, as the AI filter sorted it. */
export type TopicKey = "keep" | "bug" | "pricing" | "support" | "other"

/** One app's reviews, newest first, each under the one topic it counts for. */
export interface ChartApp {
  app_id: string
  app_name: string
  review_count: number
  topics: Record<TopicKey, SourceReview[]>
}

/** GET /api/charts. Most reviews first. */
export interface ChartData {
  apps: ChartApp[]
}


// ── ⌘K search (chat 2026-10-29) ──────────────────────────────────────────────

/** A row of the Findings table in any loop, as the palette lists it. */
export interface SearchFinding {
  id: number
  loop_id: number
  name: string
  score: number | null
}

/** A review a shown finding cites, from the sentence the match is in. */
export interface SearchQuote {
  source_id: string
  loop_id: number
  /** The finding that cites it, which opening the quote opens. */
  finding_id: number
  text: string
}

export interface SearchApp {
  app_id: string
  app_name: string
  loop_id: number
  icon_url: string | null
}

/** GET /api/search: every loop, each match in a name or quote the palette
 *  shows. */
export interface SearchResults {
  /** How many findings the search results page lists for the same words. */
  total: number
  findings: SearchFinding[]
  quotes: SearchQuote[]
  apps: SearchApp[]
  loops: Array<{ id: number; name: string }>
}


// ── Activity tab (chat 2026-12-19) ───────────────────────────────────────────

/** A finding as the run that found it lists it. */
export interface RunFinding {
  /** Its id in the Findings table, or null when it isn't there: it isn't
   *  merged yet, or a re-read has replaced it since. */
  finding_id: number | null
  name: string
  description: string | null
  score: number | null
  /** The apps this run found it in. */
  apps: Array<{ app_id: string; app_name: string }>
  /** What its panel shows when it isn't in the table. Its id is negative, and
   *  it can't be rated. */
  detail: Finding | null
}

export interface ActivityRun {
  run_id: string
  /** "reread" went over stored reviews again: none of them are new. */
  kind: "scrape" | "reread"
  status: "done" | "error"
  started_at: string
  finished_at: string | null
  error_message: string | null
  /** Reviews the App Store returned, new or not. Null when none were asked for. */
  fetched: number | null
  /** Reviews it had to read: the new ones, or a re-read's stored ones. */
  reviews: number
  /** As many as `findings`, or what the run counted when those are gone. */
  findings_count: number
  findings: RunFinding[]
  /** Most findings first. `fetched` is null when the run didn't record it per
   *  app (before 2026-12-20). `found` is `findings` before merging, as the log
   *  counts them. `failed`: its reviews couldn't be read. */
  apps: Array<{ app_id: string; name: string; fetched: number | null; reviews: number; findings: number; found: number; failed: boolean }>
  /** The findings it merged by person, when it did. */
  grouped: number | null
  grouping_problem: "resumed" | "failed" | "paused" | null
  /** How the agent's notes on the run open. */
  notes: string | null
  /** The log as the run wrote it. They have no times. */
  log_lines: string[]
}

export interface ActivityApp {
  app_id: string
  name: string
  icon_url: string | null
  /** How many of the table's findings were found in it. */
  findings: number
}

/** An app the agent suggests adding. */
export interface SuggestedApp {
  app_id: string
  name: string
  /** One sentence, from the run that suggested it. Null for ones from before runs saved it. */
  reason: string | null
  /** The watched apps' reviews that name it, newest first. */
  reviews: Array<SourceReview & {
    app_id: string
    app_name: string
    /** The app's name as the review's body has it. Null when only its title does. */
    named: string | null
  }>
}

/** Something the user did to the loop's apps. */
export interface AppChange {
  id: number
  what: "added" | "restored" | "removed" | "declined"
  app_id: string
  app_name: string
  at: string
  /** The chat it was approved in, if any. */
  chat_id?: number | null
}

/** Something the user did to a loop besides its apps. */
export interface LoopEvent {
  id: number
  at: string
  what: "schedule" | "name" | "category" | "run" | "created"
  /** What it was changed to. */
  value: string | null
  chat_id: number | null
}

/** GET /api/activity. */
export interface Activity {
  /** The ones giving the most findings first. */
  apps: ActivityApp[]
  removed: ActivityApp[]
  /** How many apps a loop can watch. */
  app_limit: number
  /** Newest first, like the runs. */
  changes: AppChange[]
  events: LoopEvent[]
  runs: ActivityRun[]
}

/** An App Store search result. */
export interface StoreApp {
  id: string
  name: string
  maker: string | null
  icon_url: string | null
  /** Apple's, like "Games". */
  genre: string | null
}

// ── Runs, cards and choices ──────────────────────────────────────────────────

export interface Limits {
  /** Left out when it's 1. */
  min_stars?: number
  max_stars: number
  /** Null for all time. */
  max_age_days: number | null
  /** App Store countries, by code. Left out when it's only the US. */
  countries?: string[]
  /** Null for all Apple gives. */
  max_reviews_per_app: number | null
}

export type RunState =
  | "starting" | "running" | "stopping"
  | "finished" | "finished_with_gaps" | "stopped" | "failed" | "interrupted"
export type StepKey = "get_reviews" | "read_reviews" | "group_findings" | "finish_up"
export type StepState = "waiting" | "now" | "done" | "failed" | "stopped" | "skipped"

export type AppState =
  | "waiting" | "fetching" | "fetched" | "reading" | "read" | "nothing_found" | "no_new_reviews" | "no_recent_reviews"
  | "nothing_usable" | "empty" | "fetch_failed" | "read_failed" | "not_reached" | "not_recorded"

export interface AppResult {
  app_id: string
  name: string
  icon_url: string | null
  state: AppState
  /** Null in an old run that never recorded it, like findings. */
  reviews: number | null
  findings: number | null
  /** Some pages failed, and others gave reviews. */
  partial: boolean
  /** The reviews Claude was given. */
  oldest_review_at: string | null
  newest_review_at: string | null
  /** Apple's feed ended here, before the loop's period did. Null: it didn't, or it isn't known. */
  cut_short_at: string | null
  can_retry: boolean
}

export interface RunResult {
  apps_read: number
  reviews_read: number
  findings: number
  /** Ones from earlier runs that this one sorted. Null in old runs. */
  earlier_findings?: number | null
  /** The table's rows this run added to. */
  unmet_needs: number
  strongest: string | null
  grouping: "done" | "failed" | "paused" | "stopped" | "skipped"
  /** False only when nothing was sent to Claude. */
  claude_was_called: boolean
  ungrouped_findings: number
  retry: { app_ids: string[]; estimate_usd: number } | null
  regroup: { estimate_usd: number } | null
}

/** A run as every screen reads it. In an old one (`legacy`) what was never
 *  recorded is null. */
export interface RunRecord {
  id: string
  loop_id: number
  /** Null in some old runs, like the scope. */
  loop_name: string | null
  trigger: "chat" | "button" | "schedule" | null
  scope: "full" | "subset" | "regroup" | null
  chat: { chat_id: number; card_id: string } | null
  retry_of: string | null
  /** When the loop's last run before this one ended. */
  previous_run_at: string | null
  legacy: boolean
  state: RunState
  step: StepKey | null
  steps: Array<{ key: StepKey; state: StepState }> | null
  limits: Limits | null
  started_at: string
  ended_at: string | null
  apps: AppResult[]
  /** Null while it's going, then never changed. */
  result: RunResult | null
  error: { code: string; message: string; step: StepKey | null } | null
}

export type CardState = "open" | "approved" | "replaced" | "dismissed" | "outdated" | "loop_deleted"

export interface PlanCardData {
  card_id: string
  kind: "plan"
  state: CardState
  name: string
  category: string
  apps: PlanApp[]
  limits: Limits
  estimate_usd: number
  schedule: RepeatValue
  loop_id: number | null
  run_id: string | null
}

/** What can be changed on a plan's card, one or both. */
export type PlanEdit = Partial<Pick<PlanCardData, "apps" | "limits">>

/** Null or an empty list is "not changed". */
export interface ChangeCardData {
  card_id: string
  kind: "change"
  state: CardState
  loop_id: number
  base_revision: number
  name: string
  add: PlanApp[]
  remove: PlanApp[]
  limits: Limits | null
  schedule: RepeatValue | null
  /** What it was when the change was proposed. */
  schedule_from?: RepeatValue
  new_name: string | null
  new_category: string | null
  /** How many there are afterwards. */
  total_apps: number
  /** What approving also runs, and what that costs. */
  run_scope: "none" | "added" | "full"
  estimate_usd: number | null
  /** What each scheduled run costs, when this turns one on or adds to it. */
  schedule_estimate_usd: number | null
  run_id: string | null
}

export type CardData = PlanCardData | ChangeCardData

export interface Choice {
  action_id: string
  label: string
  kind: "reply" | "run" | "retry" | "regroup" | "dismiss"
  price_usd: number | null
  used: boolean
}

export type Turn =
  | { role: "user"; text: string; action_id?: string | null }
  | {
    role: "assistant"
    /** No text yet while it's pending. */
    status: "pending" | "done" | "failed"
    error: { code: string; message: string } | null
    /** What it's doing, while it's pending. */
    doing?: string
    /** How many apps it checked in the App Store. */
    searched_apps: number | null
    text: string
    cards: CardData[]
    choices: Choice[]
  }
  | { role: "run"; run_id: string }
  | { role: "result"; run_id: string; choices: Choice[] }

/** A saved chat. */
export interface ChatRecord {
  id: number
  title: string
  /** When something was last said. */
  updated_at: string
  turns: Turn[]
  /** Claude is answering. */
  replying: boolean
  /** Results came in since it was last opened. */
  unread: boolean
  /** In the demo: it plays a chat that was saved from the real app. */
  recorded?: boolean
}

/** Every refused request's `detail`. */
export interface Refusal {
  code:
    | "already_running" | "another_run" | "name_taken" | "loop_full" | "card_outdated" | "nothing_to_group"
    | "nothing_to_retry" | "card_not_open" | "loop_deleted" | "no_apps" | "invalid_limits" | "not_found"
    | "price_changed" | "demo" | "invalid_price" | "invalid_schedule" | "invalid_loop"
  message: string
  loop_id: number | null
  run_id: string | null
  /** What it would cost now, with `price_changed`. */
  price_usd?: number
  /** The chat as it is now, with `card_outdated`. */
  chat?: ChatRecord
}
