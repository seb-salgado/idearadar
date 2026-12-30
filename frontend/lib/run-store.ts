/**
 * Every run the app knows. One poll for the whole app follows the run that's
 * going; the rest are read once and kept. Plain logic with the server handed
 * in, so it also runs under plain `node` (tests/). lib/runs.ts is its hook.
 */
import { problemOf, type Problem } from "./refused.ts"
import { isLive } from "./run-text.ts"
import type { RunRecord } from "./types.ts"

export interface RunState {
  /** The run going now, in any loop. */
  live: RunRecord | null
  /** The last poll got no answer, so `live` is the last that's known. */
  unreachable: boolean
  /** The run going now, or the last one that ended while the app was open. */
  latest: RunRecord | null
  /** By id. Null when it was deleted. */
  known: Record<string, RunRecord | null>
  /** Why a run couldn't be read. It's tried again by itself. */
  problems: Record<string, Problem>
}

interface Server {
  /** The run going now, or null. */
  live: () => Promise<RunRecord | null>
  /** Null when it was deleted. */
  run: (id: string) => Promise<RunRecord | null>
}

// The demo's runs are sped up, and answered in the browser.
const LIVE_MS = process.env.NEXT_PUBLIC_DEMO === "1" ? 400 : 2000
const IDLE_MS = 10_000
const SLOWEST_RETRY_MS = 30_000

export function createRunStore(server: Server) {
  let state: RunState = { live: null, unreachable: false, latest: null, known: {}, problems: {} }
  let liveId: string | null = null
  let latestId: string | null = null
  const listeners = new Set<() => void>()
  let onPoll: (news: boolean) => void = () => {}

  // Answers don't come in the order they were asked for, so each has the moment
  // it was asked, and only a newer one replaces what's here.
  let clock = 0
  const at: Record<string, number> = {}
  let liveAt = 0

  let visible = false
  let polling = false
  let again = false
  /** The next poll is news whatever it says: the tab was away. */
  let resumed = false
  let timer: ReturnType<typeof setTimeout> | undefined
  const reading = new Set<string>()
  const tries: Record<string, number> = {}

  function set(change: Partial<Pick<RunState, "unreachable" | "known" | "problems">>) {
    const next = { ...state, ...change }
    // Both come from `known`, so no two places on screen disagree about a run.
    const live = liveId === null ? null : next.known[liveId] ?? null
    state = { ...next, live: live && isLive(live) ? live : null, latest: latestId === null ? null : next.known[latestId] ?? null }
    listeners.forEach(l => l())
  }

  /** Whether the answer is newer than what's here. */
  function accept(id: string, run: RunRecord | null, asked: number): boolean {
    const now = state.known[id]
    if (asked <= (at[id] ?? 0) || now === null) return false
    // What ended doesn't start again.
    if (now && run && !isLive(now) && isLive(run)) return false
    at[id] = asked
    delete tries[id]
    const problems = { ...state.problems }
    delete problems[id]
    set({ known: { ...state.known, [id]: run }, problems })
    return true
  }

  async function read(id: string) {
    const asked = ++clock
    reading.add(id)
    try {
      accept(id, await server.run(id), asked)
    } catch (err) {
      const n = tries[id] = (tries[id] ?? 0) + 1
      if (state.known[id] === undefined) set({ problems: { ...state.problems, [id]: problemOf(err) } })
      // Hidden, it waits for the tab to be looked at again.
      setTimeout(() => { if (visible && tries[id] === n) read(id) }, Math.min(1000 * 2 ** n, SLOWEST_RETRY_MS))
    } finally {
      reading.delete(id)
    }
  }
  const readFailed = () => { for (const id of Object.keys(tries)) if (!reading.has(id)) read(id) }

  function schedule() {
    clearTimeout(timer)
    if (visible) timer = setTimeout(poll, again ? 0 : state.live || state.unreachable ? LIVE_MS : IDLE_MS)
  }

  async function poll() {
    if (!visible) return
    if (polling) { again = true; return }
    clearTimeout(timer)
    polling = true
    again = false
    const asked = ++clock
    const before = liveId
    const answer = await server.live().catch(() => undefined)
    if (answer === undefined) {
      // Only an answer clears the run.
      set({ unreachable: true })
    } else {
      // How the ones that aren't going any more ended, so their end is on
      // screen in one go.
      const over = Object.values(state.known).flatMap(r => (r && isLive(r) && r.id !== answer?.id && at[r.id] < asked ? [r.id] : []))
      await Promise.all(over.map(read))
      const back = state.unreachable
      // One was started here meanwhile, which this answer can't know about.
      const old = liveAt > asked
      if (old) again = true
      else liveId = answer?.id ?? null
      if (answer) {
        if (!old) latestId = answer.id
        accept(answer.id, answer, asked)
      }
      const news = back || resumed || over.length > 0 || liveId !== before
      resumed = false
      set({ unreachable: false })
      if (back) readFailed()
      onPoll(news)
    }
    polling = false
    schedule()
  }

  return {
    get: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    /** `news`: a run began or ended, or the server or the tab was away. */
    listen(listener: (news: boolean) => void) { onPoll = listener },
    /** Nothing is asked while the tab is hidden. */
    setVisible(next: boolean) {
      if (next === visible) return
      visible = next
      if (!visible) return clearTimeout(timer)
      if (clock) resumed = true
      readFailed()
      poll()
    },
    /** Look now. */
    poll,
    /** Read these, unless they're known. */
    need(ids: string[]) {
      for (const id of ids) if (state.known[id] === undefined && !reading.has(id) && !tries[id]) read(id)
    },
    /** The server's answer to starting or stopping one. */
    put(run: RunRecord) {
      const began = state.known[run.id] === undefined
      if (began) {
        latestId = run.id
        if (isLive(run)) { liveId = run.id; liveAt = ++clock }
      }
      accept(run.id, run, ++clock)
      if (began) onPoll(true)
      poll()
    },
  }
}
