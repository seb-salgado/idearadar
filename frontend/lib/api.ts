import { Idea, IdeaFilters, Theme, SchedulerSettings, Finding, GroupingStatus, AgentState, AppStatus, Activity, StoreApp, SuggestedApp, Loop, LoopUpdate, ChatRecord, Limits, PlanEdit, RunRecord, ChartData, RowRating, SearchFinding, SearchResults } from "./types"
import type { NewLoop } from "./new-loop"
import { DEMO } from "./demo/config"
import { isGone, refusedBy } from "./refused"

// Overridable so a second checkout (a git worktree with its own DB copy) can
// point its dashboard at its own backend without touching the main one.
const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"

/** The demo has no server, and answers these itself (lib/demo/server.ts). */
const send: (url: string, init?: RequestInit) => Promise<Response> = DEMO
  ? async (url, init) => (await import("./demo/fetch")).demoFetch(url.slice(BASE_URL.length), init)
  : (url, init) => fetch(url, init)

// Append loop_id to a URLSearchParams when a loop is selected.
function withLoop(params: URLSearchParams, loopId?: number): URLSearchParams {
  if (loopId != null) params.append("loop_id", String(loopId))
  return params
}

/** Throws what the server said was wrong, since the app shows it. A request that
 *  gets no answer at all fails like one to a server that's away. */
async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await send(`${BASE_URL}/api${path}`, {
    method,
    signal: AbortSignal.timeout(20_000),
    ...(body !== undefined && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  }).catch(err => { throw new TypeError("No answer", { cause: err }) })
  if (!res.ok) throw refusedBy(res.status, await res.json().catch(() => null))
  return res.status === 204 ? (undefined as T) : res.json()
}

// ── Loops ──────────────────────────────────────────────────────────────────

export const fetchLoops = () => request<Loop[]>("/loops")
export const updateLoop = (id: number, patch: LoopUpdate) => request<Loop>(`/loops/${id}`, "PATCH", patch)
/** What a new loop's runs read, unless it's changed. */
export const fetchDefaultLimits = () => request<{ limits: Limits }>("/loops/defaults").then(r => r.limits)
/** Makes a loop and starts its first run, or neither. This spends: one that
 *  would cost more than `price`, which is what the button said, is refused. */
export const startLoop = (loop: NewLoop, price: number) => request<RunRecord>("/loops/start", "POST", { ...loop, price_usd: price })
/** Its results were looked at. */
export const markLoopSeen = (id: number) => request<unknown>(`/loops/${id}/seen`, "POST")
/** With its findings, reviews and runs. A run that's going is stopped first,
 *  but the loop is gone from the list at once. */
export const deleteLoop = (id: number) => request<unknown>(`/loops/${id}`, "DELETE")

// ── Runs ─────────────────────────────────────────────────────────────────────

/** The run going now, in any loop. */
export const fetchLiveRun = () => request<{ run: RunRecord | null }>("/runs/live").then(r => r.run)
/** Null when it was deleted with its loop. */
export const fetchRun = (id: string) => request<RunRecord>(`/runs/${encodeURIComponent(id)}`).catch(goneAsNull)
/** Newest first. */
export const fetchLoopRuns = (loopId: number) => request<{ runs: RunRecord[] }>(`/loops/${loopId}/runs`).then(r => r.runs)
/** Reads every app of the loop, or tries a run's missing ones again. This
 *  spends: a run that would cost more than `price`, which is what the button
 *  said, is refused. */
export const startRun = (loopId: number, price: number, retry?: { app_ids: string[]; retry_of: string }) =>
  request<RunRecord>(`/loops/${loopId}/run`, "POST", { app_ids: null, retry_of: null, ...retry, price_usd: price })
/** Sorts a run's saved findings into the table. This spends too. */
export const regroupRun = (id: string, price: number) =>
  request<RunRecord>(`/runs/${encodeURIComponent(id)}/regroup`, "POST", { price_usd: price })
export const stopRun = (id: string) => request<RunRecord>(`/runs/${encodeURIComponent(id)}/stop`, "POST")

// ── Chats ────────────────────────────────────────────────────────────────────

export const fetchChats = () => request<ChatRecord[]>("/chats")
/** Null when it was deleted. */
export const fetchChat = (id: number) => request<ChatRecord>(`/chats/${id}`).catch(goneAsNull)
/** Send a message: one small Claude call. The chat comes back `replying`. */
export const writeInChat = (id: number | null, text: string) =>
  request<ChatRecord>(id === null ? "/chats" : `/chats/${id}/messages`, "POST", { text })
/** Approve a card or use a choice. One that starts a run spends, and takes the
 *  price it shows. */
export const doInChat = (id: number, actionId: string, body: { price_usd?: number; limits?: Limits }) =>
  request<ChatRecord>(`/chats/${id}/actions/${actionId}`, "POST", body)
/** Change what an open plan's card has: its apps or its limits. */
export const saveCard = (id: number, cardId: string, change: PlanEdit) =>
  request<ChatRecord>(`/chats/${id}/cards/${cardId}`, "PATCH", change)
export const markChatSeen = (id: number) => request<unknown>(`/chats/${id}/seen`, "POST")
export const deleteChat = (id: number) => request<unknown>(`/chats/${id}`, "DELETE")

function goneAsNull(err: unknown): null {
  if (isGone(err)) return null
  throw err
}

export async function fetchIdeas(filters: IdeaFilters = {}): Promise<Idea[]> {
  const params = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      params.append(key, String(value))
    }
  })
  const res = await send(`${BASE_URL}/api/ideas?${params}`)
  if (!res.ok) throw new Error("Failed to fetch ideas")
  return res.json()
}

export async function fetchIdea(id: number): Promise<Idea> {
  const res = await send(`${BASE_URL}/api/ideas/${id}`)
  if (!res.ok) throw new Error("Idea not found")
  return res.json()
}

export async function toggleBookmark(id: number, bookmarked: boolean): Promise<void> {
  await send(`${BASE_URL}/api/ideas/${id}/bookmark`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ bookmarked }),
  })
}

export async function saveNotes(id: number, notes: string): Promise<void> {
  await send(`${BASE_URL}/api/ideas/${id}/notes`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ notes }),
  })
}

export async function fetchThemes(): Promise<Theme[]> {
  const res = await send(`${BASE_URL}/api/themes`)
  if (!res.ok) throw new Error("Failed to fetch themes")
  return res.json()
}

export async function fetchSchedulerSettings(loopId?: number): Promise<SchedulerSettings> {
  const params = withLoop(new URLSearchParams(), loopId)
  const res = await send(`${BASE_URL}/api/scheduler?${params}`)
  if (!res.ok) throw new Error("Failed to fetch scheduler settings")
  return res.json()
}

export async function updateSchedulerSettings(settings: SchedulerSettings, loopId?: number): Promise<void> {
  const params = withLoop(new URLSearchParams(), loopId)
  await send(`${BASE_URL}/api/scheduler?${params}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  })
}

// ── Grouping ────────────────────────────────────────────────────────────────

/** The Findings table: each unmet need once, with the apps it was found in. */
export const fetchFindings = (loopId: number) => request<Finding[]>(`/people?loop_id=${loopId}`)

/** Clears a finding's "new reviews since you last looked" marker. */
export async function markPersonSeen(personId: number): Promise<void> {
  const res = await send(`${BASE_URL}/api/people/${personId}/seen`, { method: "POST" })
  if (!res.ok) throw new Error(`markPersonSeen failed: ${res.status}`)
}

/** The table's batch action: many findings marked opened (`seen` true) or new
 *  again (false) at once. */
export async function markPeopleSeen(personIds: number[], seen: boolean): Promise<void> {
  const res = await send(`${BASE_URL}/api/people/seen`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids: personIds, seen }),
  })
  if (!res.ok) throw new Error(`markPeopleSeen failed: ${res.status}`)
}

/** Saves the user's agree / disagree on a finding's level. Disagree needs the level it should be. */
export async function saveRowRating(
  personId: number, rating: { verdict: RowRating["verdict"]; level?: number; note?: string | null },
): Promise<RowRating> {
  const res = await send(`${BASE_URL}/api/people/${personId}/rating`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(rating),
  })
  if (!res.ok) throw new Error(`saveRowRating failed: ${res.status}`)
  return res.json()
}

/** Changes only a rating's note, keeping its verdict and level. */
export async function saveRowRatingNote(personId: number, note: string): Promise<RowRating> {
  const res = await send(`${BASE_URL}/api/people/${personId}/rating/note`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  })
  if (!res.ok) throw new Error(`saveRowRatingNote failed: ${res.status}`)
  return res.json()
}

/** Forgets the rating, so the finding shows Claude's level again. */
export async function clearRowRating(personId: number): Promise<void> {
  const res = await send(`${BASE_URL}/api/people/${personId}/rating`, { method: "DELETE" })
  if (!res.ok) throw new Error(`clearRowRating failed: ${res.status}`)
}


// ── ⌘K search ─────────────────────────────────────────────────────────────

export async function searchEverything(q: string, signal?: AbortSignal): Promise<SearchResults> {
  const res = await send(`${BASE_URL}/api/search?${new URLSearchParams({ q })}`, { signal })
  if (!res.ok) throw new Error(`search failed: ${res.status}`)
  return res.json()
}

/** Findings by id from any loop, in the order asked; gone or hidden ones are left out. */
export async function fetchPeopleBrief(ids: number[]): Promise<SearchFinding[]> {
  if (!ids.length) return []
  const res = await send(`${BASE_URL}/api/people/brief?${new URLSearchParams({ ids: ids.join(",") })}`)
  if (!res.ok) throw new Error(`fetchPeopleBrief failed: ${res.status}`)
  return res.json()
}

/** The Insights tab's review topics by app. The unmet needs chart is drawn from
 *  fetchFindings, which the table already loads. */
export async function fetchChartData(loopId: number): Promise<ChartData> {
  const params = withLoop(new URLSearchParams(), loopId)
  const res = await send(`${BASE_URL}/api/charts?${params}`)
  if (!res.ok) throw new Error("Failed to fetch chart data")
  return res.json()
}

/** Null when it can't be read, which callers show as no notice. */
export const fetchGroupingStatus = (loopId: number) => request<GroupingStatus>(`/grouping?loop_id=${loopId}`).catch(err => {
  // The grouping notice is the only place a pause shows, so a broken call
  // shouldn't look like "all grouped": log it instead of hiding it.
  if (!isGone(err)) console.error("fetchGroupingStatus failed", err)
  return null
})

export async function fetchAgentState(loopId?: number): Promise<AgentState | null> {
  try {
    const params = withLoop(new URLSearchParams(), loopId)
    const res = await send(`${BASE_URL}/api/agent-state?${params}`)
    if (!res.ok) return null
    return res.json()
  } catch {
    return null
  }
}

export async function fetchAppsStatus(loopId?: number): Promise<AppStatus[]> {
  try {
    const params = withLoop(new URLSearchParams(), loopId)
    const res = await send(`${BASE_URL}/api/apps/status?${params}`)
    if (!res.ok) return []
    return res.json()
  } catch {
    return []
  }
}

// ── Activity tab ───────────────────────────────────────────────────────────

export const fetchActivity = (loopId: number) => request<Activity>(`/activity?loop_id=${loopId}`)

/** The apps the agent suggests, longest waiting first. */
export const fetchSuggestedApps = (loopId: number) => request<SuggestedApp[]>(`/apps/suggested?loop_id=${loopId}`)

/** App Store apps by name, best match first. */
export async function searchAppStore(q: string, signal?: AbortSignal): Promise<StoreApp[]> {
  const res = await send(`${BASE_URL}/api/appstore/search?${new URLSearchParams({ q })}`, { signal })
  if (!res.ok) throw new Error(`searchAppStore failed: ${res.status}`)
  return res.json()
}

/** Every change to a loop's apps answers with the id Undo takes, or null when
 *  there was nothing to change. */
async function changeApps(action: string, loopId: number, body: object): Promise<number | null> {
  const params = withLoop(new URLSearchParams(), loopId)
  const res = await send(`${BASE_URL}/api/apps/${action}?${params}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(`${action} app failed: ${res.status}`)
  return (await res.json()).change_id
}

/** Adds an app, or brings it back if it was removed. */
export const addApp = (loopId: number, id: string, name: string) => changeApps("add", loopId, { id, name })
export const removeApp = (loopId: number, id: string) => changeApps("remove", loopId, { id })
export const restoreApp = (loopId: number, id: string) => changeApps("restore", loopId, { id })
/** Declines a suggested app, for good. */
export const declineApp = (loopId: number, id: string) => changeApps("dismiss", loopId, { id })
/** Takes back the loop's last change. */
export const undoAppChange = (loopId: number, changeId: number) => changeApps("undo", loopId, { change_id: changeId })
