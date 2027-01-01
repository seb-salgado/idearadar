/**
 * The demo's stand-in for the server. It answers the same requests as
 * backend/api.py, from files saved out of a real one (backend/export_demo.py).
 *
 * Ratings and read marks work and last until the page is reloaded. The recorded
 * chats play again, run and all. Anything else that would spend money or change
 * a watchlist is refused with the code "demo". Plain logic with the files and
 * the clock handed in, so it also runs under plain `node` (tests/).
 */
import { plural } from "../format.ts"
import { matchesAnywhere, shortAppName } from "../search.ts"
import { messageOf } from "../watch-ideas.ts"
import { DEMO_IDEAS, ideaIn, type DemoIdea } from "./ideas.ts"
import type {
  Activity, AppResult, AppStatus, ChartData, ChatRecord, Choice, Finding, GroupingStatus, Limits, Loop,
  PlanCardData, RowRating, RunRecord, SearchResults, StepKey, StoreApp, SuggestedApp, Turn,
} from "../types.ts"

export interface DemoBase { loops: Loop[]; chats: ChatRecord[]; defaults: { limits: Limits } }
export interface DemoLoop {
  findings: Finding[]
  charts: ChartData
  activity: Activity
  runs: RunRecord[]
  grouping: GroupingStatus
  apps: AppStatus[]
  suggested: SuggestedApp[]
}
export interface Answer { status: number; body?: unknown }

type Reply = Extract<Turn, { role: "assistant" }>
/** A saved chat, cut into what's said back and forth and the run it started. */
export interface Recording { prompt: string; title: string; label: string; said: Array<{ text: string; reply: Reply }>; run: RunRecord | null }

interface Replay {
  id: number
  recording: Recording
  /** What was in the chat before it began to play. */
  before: Turn[]
  startedAt: number
  approvedAt: number | null
  approvedCard: string | null
  runId: string | null
  stoppedAt: number | null
}

// ── How fast a recording plays ───────────────────────────────────────────────

const THINKING_MS = 1600
const READING_MS = 2400
const START_MS = 600
const FETCH_MS = 500
const READ_MS = 1700
const SORT_MS = 2200
const FINISH_MS = 900

const ok = (body?: unknown): Answer => ({ status: 200, body })
const refuse = (status: number, code: string, message: string, more: object = {}): Answer =>
  ({ status, body: { detail: { code, message, loop_id: null, run_id: null, ...more } } })
const NOT_IN_DEMO = refuse(403, "demo", "This is a demo.")
const GONE = refuse(404, "not_found", "It doesn’t exist any more.")

const FREE_TEXT = "This demo covers only these topics. Pick one to try it."

/** The saved chats that can play again: ones that end in a run that worked, or
 *  that only ask something. */
export function recordingsOf(chats: ChatRecord[], runs: RunRecord[]): Recording[] {
  return chats.flatMap(chat => {
    const said: Recording["said"] = []
    let run: RunRecord | null = null
    for (let i = 0; i < chat.turns.length; i++) {
      const turn = chat.turns[i]
      if (turn.role === "run") {
        run = runs.find(r => r.id === turn.run_id) ?? null
        break
      }
      if (turn.role !== "user" || turn.action_id) continue
      const reply = chat.turns[i + 1]
      if (reply?.role !== "assistant" || reply.status !== "done") return []
      said.push({ text: turn.text, reply })
    }
    if (!said.length) return []
    const plan = said.at(-1)!.reply.cards.find((c): c is PlanCardData => c.kind === "plan")
    if (plan ? run?.result?.grouping !== "done" : run || said.some(s => s.reply.cards.length)) return []
    return [{ prompt: said[0].text, title: chat.title, label: plan?.name ?? said[0].text, said, run }]
  })
}

/** The recording as the answer to a short message. What was said was about a longer
 *  one, so this goes straight to the last card, with words that only say what's on it. */
function answering(recording: Recording, text: string): Recording {
  const { reply } = recording.said.at(-1)!
  const plan = reply.cards.find((c): c is PlanCardData => c.kind === "plan")
  if (!plan) return recording
  const words = `I’ve set up a watchlist called ${plan.name} with ${plural(plan.apps.length, "app")}. Start it when you’re ready.`
  return { ...recording, said: [{ text, reply: { ...reply, text: words } }] }
}

/** The recorded run, as it was `ms` after it began, sped up. */
export function runAt(recorded: RunRecord, id: string, startedAt: number, ms: number, stopped = false): RunRecord {
  const n = recorded.apps.length
  const read = START_MS + n * FETCH_MS
  const sort = read + n * READ_MS
  const finish = sort + SORT_MS
  const end = finish + FINISH_MS
  const began = new Date(startedAt).toISOString()
  if (ms >= end) {
    // As long as it really took.
    const took = recorded.ended_at ? Date.parse(recorded.ended_at) - Date.parse(recorded.started_at) : end
    return { ...recorded, id, started_at: began, ended_at: new Date(startedAt + took).toISOString() }
  }
  const step: StepKey = ms < read ? "get_reviews" : ms < sort ? "read_reviews" : ms < finish ? "group_findings" : "finish_up"
  const order: StepKey[] = ["get_reviews", "read_reviews", "group_findings", "finish_up"]
  const apps = recorded.apps.map((app, i): AppResult => {
    const fetchedAt = START_MS + (i + 1) * FETCH_MS
    const readAt = read + (i + 1) * READ_MS
    if (ms >= readAt) return app
    const blank = { ...app, findings: null, partial: false, can_retry: false, cut_short_at: null }
    if (stopped) return { ...blank, reviews: null, state: "not_reached" }
    if (ms >= readAt - READ_MS) return { ...blank, state: "reading" }
    if (ms >= fetchedAt) return { ...blank, state: "fetched" }
    return { ...blank, reviews: null, state: ms >= fetchedAt - FETCH_MS && ms >= START_MS ? "fetching" : "waiting" }
  })
  const steps = order.map(key => {
    const at = order.indexOf(key) - order.indexOf(step)
    return { key, state: at < 0 ? "done" as const : at > 0 ? stopped ? "skipped" as const : "waiting" as const : stopped ? "stopped" as const : "now" as const }
  })
  const done = apps.filter(a => a.state === "read" || a.state === "nothing_found")
  const findings = done.reduce((sum, a) => sum + (a.findings ?? 0), 0)
  return {
    ...recorded, id, apps, steps, started_at: began, error: null,
    state: stopped ? "stopped" : ms < START_MS ? "starting" : "running",
    step: stopped ? null : step,
    ended_at: stopped ? new Date(startedAt + ms).toISOString() : null,
    result: stopped ? {
      apps_read: done.length, reviews_read: done.reduce((sum, a) => sum + (a.reviews ?? 0), 0), findings, earlier_findings: 0,
      unmet_needs: 0, strongest: null, grouping: "stopped", claude_was_called: done.length > 0, ungrouped_findings: findings, retry: null, regroup: null,
    } : null,
  }
}

/** `body` from the start of the sentence with the match, or shortly before it. */
function snippet(body: string, at: number): string {
  const start = Math.max(-1, ...[". ", "! ", "? ", "\n"].map(mark => at ? body.lastIndexOf(mark, at - 1) : -1)) + 1
  if (at - start <= 60) return body.slice(start).trim()
  const word = body.indexOf(" ", at - 60)
  return `…${body.slice(word >= 0 && word < at ? word + 1 : at).trim()}`
}

export function createDemoServer(files: { base: () => Promise<DemoBase>; loop: (id: number) => Promise<DemoLoop> }, now: () => number = Date.now) {
  let base: DemoBase | null = null
  const loops = new Map<number, DemoLoop>()
  const chats = new Map<number, ChatRecord>()
  const replays = new Map<number, Replay>()
  let recordings: Recording[] = []
  let nextChat = 1

  // Asked for by many requests at once, and read once.
  const reading = new Map<number, Promise<DemoLoop>>()
  function loopOf(id: number): Promise<DemoLoop> {
    const known = reading.get(id)
    if (known) return known
    const asked = files.loop(id).then(found => {
      const mine = structuredClone(found)
      loops.set(id, mine)
      return mine
    })
    reading.set(id, asked)
    asked.catch(() => reading.delete(id))
    return asked
  }
  let starting: Promise<DemoBase> | null = null
  function start(): Promise<DemoBase> {
    starting ??= files.base().then(found => {
      base = structuredClone(found)
      for (const chat of base.chats) {
        // Reading an app again takes the real app, so the demo doesn't offer it.
        const turns = chat.turns.map(t => t.role !== "result" ? t : { ...t, choices: t.choices.filter(c => c.kind !== "retry" && c.kind !== "regroup") })
        chats.set(chat.id, { ...chat, turns })
      }
      nextChat = Math.max(0, ...chats.keys()) + 1
      return base
    })
    starting.catch(() => { starting = null })
    return starting
  }
  let completing: Promise<void> | null = null
  /** Every loop, which is most of what the demo downloads. */
  function everyLoop(): Promise<void> {
    completing ??= start().then(async all => {
      const found = await Promise.all(all.loops.map(l => loopOf(l.id)))
      recordings = recordingsOf(all.chats, found.flatMap(l => l.runs))
    })
    completing.catch(() => { completing = null })
    return completing
  }
  /** Waits for what an answer is made of and no more, so the page that's opened
   *  shows before the other loops are in. */
  async function ready(all: DemoBase, method: string, [what, second, third]: string[], loopId: number): Promise<unknown> {
    if (method !== "GET") return everyLoop()
    const one = (id: number | undefined) => id !== undefined && all.loops.some(l => l.id === id) ? loopOf(id) : undefined
    if (what === "chats" || (what === "runs" && second === "live")) return
    if (what === "loops") return third === "runs" ? one(Number(second)) : undefined
    if (what === "runs") return one(all.loops.find(l => l.latest_run?.id === second)?.id) ?? everyLoop()
    return one(loopId) ?? everyLoop()
  }

  // ── Recorded chats, playing ────────────────────────────────────────────────

  function replayRun(r: Replay): RunRecord | null {
    if (!r.runId || r.approvedAt === null || !r.recording.run) return null
    const run = runAt(r.recording.run, r.runId, r.approvedAt, (r.stoppedAt ?? now()) - r.approvedAt, r.stoppedAt !== null)
    return { ...run, chat: { chat_id: r.id, card_id: r.approvedCard ?? "" }, retry_of: null }
  }
  const isLive = (run: RunRecord | null) => !!run && run.ended_at === null
  const liveRun = () => [...replays.values()].map(replayRun).find(isLive) ?? null
  const replayedRuns = () => [...replays.values()].flatMap(r => replayRun(r) ?? [])

  function chatAt(id: number): ChatRecord | null {
    const chat = chats.get(id)
    const r = replays.get(id)
    if (!chat || !r) return chat ?? null
    const { said } = r.recording
    const turns: Turn[] = [...r.before]
    let left = now() - r.startedAt
    let replying = false
    for (const [i, { text, reply }] of said.entries()) {
      const isLast = i === said.length - 1
      turns.push({ role: "user", text })
      if (left < THINKING_MS) {
        turns.push({ role: "assistant", status: "pending", error: null, searched_apps: null, text: "", cards: [], choices: [] })
        replying = true
        break
      }
      left -= THINKING_MS
      const next = !isLast && left >= READING_MS
      turns.push({
        // An answer can point at its buttons. A plan's card has its own.
        ...reply, choices: reply.cards.length ? [] : reply.choices.map(c => ({ ...c, used: false })),
        cards: reply.cards.map(card => card.kind !== "plan" ? card
          : r.approvedCard === card.card_id ? { ...card, state: "approved", run_id: r.runId }
          : { ...card, state: next ? "replaced" : "open", run_id: null, loop_id: null }),
      })
      if (isLast) break
      if (!next) {
        // The next message is on its way.
        replying = true
        break
      }
      left -= READING_MS
    }
    const run = replayRun(r)
    if (run && r.approvedCard) {
      turns.push({ role: "user", text: "Start watchlist", action_id: r.approvedCard }, { role: "run", run_id: run.id })
      if (!isLive(run)) turns.push({ role: "result", run_id: run.id, choices: [] })
    }
    return { ...chat, turns, replying }
  }

  const recordingOf = (idea: DemoIdea | undefined) => idea && recordings.find(r => r.label === idea.watchlist)
  const asChoices = (): Choice[] =>
    DEMO_IDEAS.filter(recordingOf).map(({ label }) => ({ action_id: `demo_${label}`, label, kind: "reply", price_usd: null, used: false }))
  /** What was on screen, for good: a chat only plays one recording at a time. */
  function settle(id: number): Turn[] {
    const turns = chatAt(id)?.turns ?? []
    const r = replays.get(id)
    if (r) {
      const run = replayRun(r)
      if (run) loops.get(run.loop_id)?.runs.unshift(run)
      replays.delete(id)
    }
    return turns.map(t => t.role !== "assistant" ? t
      : { ...t, cards: t.cards.map(c => (c.state === "open" ? { ...c, state: "replaced" as const } : c)) })
  }
  const stamp = () => new Date(now()).toISOString()

  function play(id: number, recording: Recording): Answer {
    const before = settle(id)
    chats.set(id, { id, title: before.length ? chats.get(id)!.title : recording.title, updated_at: stamp(), turns: before, replying: true, unread: false, recorded: true })
    replays.set(id, { id, recording, before, startedAt: now(), approvedAt: null, approvedCard: null, runId: null, stoppedAt: null })
    return ok(chatAt(id))
  }

  function write(id: number | null, text: string): Answer {
    if (id !== null && !chats.has(id)) return GONE
    const chatId = id ?? nextChat++
    const words = text.trim()
    const asked = recordingOf(ideaIn(words))
    const recording = asked ? answering(asked, words) : recordings.find(r => r.prompt === words)
    if (recording) return play(chatId, recording)
    if (isLive(replays.has(chatId) ? replayRun(replays.get(chatId)!) : null)) return NOT_IN_DEMO
    const before = id === null ? [] : settle(chatId)
    chats.set(chatId, {
      ...(chats.get(chatId) ?? { id: chatId, title: words.slice(0, 40), replying: false, unread: false }), updated_at: stamp(),
      turns: [...before, { role: "user", text }, {
        role: "assistant", status: "done", error: null, searched_apps: null, text: FREE_TEXT, cards: [], choices: asChoices(),
      }],
    })
    return ok(chatAt(chatId))
  }

  function act(id: number, actionId: string): Answer {
    const chat = chatAt(id)
    if (!chat) return GONE
    const idea = DEMO_IDEAS.find(i => actionId === `demo_${i.label}`)
    const recording = recordingOf(idea)
    if (idea && recording) return play(id, answering(recording, messageOf(idea, [])))
    const r = replays.get(id)
    const open = chat.turns.some(t => t.role === "assistant" && t.cards.some(c => c.card_id === actionId && c.state === "open"))
    if (!r || !open || chat.replying || !r.recording.run) return NOT_IN_DEMO
    const other = liveRun()
    if (other) return refuse(409, "another_run", `${other.loop_name ?? "Another watchlist"} is running. Start this once it’s done.`, { loop_id: other.loop_id, run_id: other.id })
    Object.assign(r, { approvedAt: now(), approvedCard: actionId, runId: stamp() })
    chats.set(id, { ...chats.get(id)!, updated_at: stamp() })
    return ok(chatAt(id))
  }

  // ── Findings ───────────────────────────────────────────────────────────────

  const shown = (found: DemoLoop) => found.findings.filter(f => f.score !== 0)
  function find(id: number): Finding | undefined {
    for (const l of loops.values()) {
      const found = l.findings.find(f => f.id === id)
      if (found) return found
    }
  }

  function rate(id: number, body: { verdict?: RowRating["verdict"]; level?: number; note?: string | null }): Answer {
    const finding = find(id)
    if (!finding) return GONE
    const level = body.verdict === "agree" ? finding.claude_score : body.level
    if (level == null) return { status: 422, body: { detail: "Say which level it should be." } }
    finding.rating = {
      verdict: body.verdict!, level, claude_score: finding.claude_score, note: body.note?.trim() || null,
      created_at: finding.rating?.created_at ?? stamp(), updated_at: stamp(),
    }
    finding.score = level
    return ok(finding.rating)
  }

  function search(words: string, all: DemoBase): SearchResults {
    const q = words.trim().toLowerCase()
    const result: SearchResults = { total: 0, findings: [], quotes: [], apps: [], loops: [] }
    if (!q) return result
    const cited = new Set<string>()
    for (const loop of all.loops) {
      const found = loops.get(loop.id)!
      const findings = shown(found)
      if (loop.name.toLowerCase().includes(q)) result.loops.push({ id: loop.id, name: loop.name })
      for (const f of findings) {
        if (matchesAnywhere(f, q)) result.total++
        if (f.name.toLowerCase().includes(q)) result.findings.push({ id: f.id, loop_id: loop.id, name: f.name, score: f.score })
        for (const review of f.apps.flatMap(a => a.source_reviews)) {
          const body = review.body ?? ""
          const at = body.toLowerCase().indexOf(q)
          if (at < 0 || cited.has(review.source_id)) continue
          cited.add(review.source_id)
          result.quotes.push({ source_id: review.source_id, loop_id: loop.id, finding_id: f.id, text: snippet(body, at) })
        }
      }
      for (const app of found.apps.filter(a => a.status === "active")) {
        if (shortAppName(app.app_name).toLowerCase().includes(q)) {
          result.apps.push({ app_id: app.app_id, app_name: app.app_name, loop_id: loop.id, icon_url: app.icon_url ?? null })
        }
      }
    }
    return result
  }

  /** Only the apps the demo has: asking Apple is the server's work. */
  function appStore(words: string): StoreApp[] {
    const q = words.trim().toLowerCase()
    const apps = new Map([...loops.values()].flatMap(l => l.apps).map(a => [a.app_id, a]))
    return [...apps.values()].filter(a => q && a.app_name.toLowerCase().includes(q))
      .map(a => ({ id: a.app_id, name: a.app_name, maker: null, icon_url: a.icon_url ?? null, genre: null }))
  }

  // ── Every request ──────────────────────────────────────────────────────────

  async function handle(method: string, url: string, body?: unknown): Promise<Answer> {
    const all = await start()
    const { pathname, searchParams } = new URL(url, "http://demo")
    const parts = pathname.replace(/^\/api\//, "").split("/").map(decodeURIComponent)
    const [what, second, third, fourth] = parts
    const id = Number(second)
    const loopId = Number(searchParams.get("loop_id"))
    await ready(all, method, parts, loopId)

    if (method === "GET") {
      const loop = loops.get(loopId)
      switch (what) {
        case "loops": {
          if (second === undefined) {
            const live = replayedRuns()
            return ok(all.loops.map(l => {
              const run = live.findLast(r => r.loop_id === l.id)
              return run ? { ...l, latest_run: { id: run.id, state: run.state } } : l
            }))
          }
          if (second === "defaults") return ok(all.defaults)
          const row = all.loops.find(l => l.id === id)
          if (!row) return GONE
          return third === "runs" ? ok({ runs: [...replayedRuns().filter(r => r.loop_id === id).reverse(), ...loops.get(id)!.runs] }) : ok(row)
        }
        case "runs": {
          if (second === "live") return ok({ run: liveRun() })
          const run = replayedRuns().find(r => r.id === second) ?? [...loops.values()].flatMap(l => l.runs).find(r => r.id === second)
          return run ? ok(run) : GONE
        }
        case "chats": {
          if (second === undefined) return ok([...chats.keys()].map(chatAt))
          const chat = chatAt(id)
          return chat ? ok(chat) : GONE
        }
        case "people":
          if (second === "brief") {
            return ok((searchParams.get("ids") ?? "").split(",").flatMap(n => {
              for (const [loopId, l] of loops) {
                const f = shown(l).find(f => f.id === Number(n))
                if (f) return [{ id: f.id, loop_id: loopId, name: f.name, score: f.score }]
              }
              return []
            }))
          }
          return loop ? ok(shown(loop)) : GONE
        case "charts": return loop ? ok(loop.charts) : GONE
        case "activity": return loop ? ok(loop.activity) : GONE
        case "grouping": return loop ? ok(loop.grouping) : GONE
        case "apps": return loop ? ok(second === "suggested" ? loop.suggested : loop.apps) : GONE
        case "search": return ok(search(searchParams.get("q") ?? "", all))
        case "appstore": return ok(appStore(searchParams.get("q") ?? ""))
      }
      return GONE
    }

    if (what === "loops" && third === "seen") return ok({})
    if (what === "people") {
      if (second === "seen") {
        const { ids, seen } = body as { ids: number[]; seen: boolean }
        for (const f of ids.map(find)) if (f) f.is_new = !seen
        return ok({ updated: ids.length })
      }
      const finding = find(id)
      if (!finding) return GONE
      if (third === "seen") {
        finding.is_new = false
        return ok({ id })
      }
      if (third === "rating") {
        if (method === "DELETE") {
          finding.rating = null
          finding.score = finding.claude_score
          return ok({ id })
        }
        if (fourth !== "note") return rate(id, body as Parameters<typeof rate>[1])
        if (!finding.rating) return GONE
        finding.rating = { ...finding.rating, note: (body as { note: string }).note.trim() || null, updated_at: stamp() }
        return ok(finding.rating)
      }
    }
    if (what === "chats") {
      if (second === undefined) return write(null, (body as { text: string }).text)
      if (third === "messages") return write(id, (body as { text: string }).text)
      if (third === "seen") return ok({})
      if (third === "actions") return act(id, fourth)
      // Only here, and only until the page is reloaded.
      if (method === "DELETE" && !isLive(replays.has(id) ? replayRun(replays.get(id)!) : null)) {
        replays.delete(id)
        chats.delete(id)
        return ok({})
      }
    }
    if (what === "runs" && third === "stop") {
      const r = [...replays.values()].find(r => r.runId === second)
      if (r && isLive(replayRun(r))) r.stoppedAt = now()
      return r ? ok(replayRun(r)) : GONE
    }
    return NOT_IN_DEMO
  }
  return Object.assign(handle, { everyLoop })
}
