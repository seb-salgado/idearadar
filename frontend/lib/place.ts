/**
 * What the main area shows, and its address: /loops/5, /loops/5/activity,
 * /chats/4, /chats/new and /search?q=sync. Plain logic, so it also runs under plain `node`.
 */
export type LoopTab = "findings" | "charts" | "activity"
/** What the search results page is opened for: words, or one app. */
export interface SearchFor { words: string; appId: string | null }
/** `home` has no address of its own: it opens the loop viewed last. */
export type Place =
  | { kind: "home" }
  | { kind: "loop"; id: number; tab: LoopTab }
  | { kind: "chat"; id: number | null }
  | ({ kind: "search" } & SearchFor)

/** Findings is the loop's own address. */
const TAB_PATHS: Record<LoopTab, string> = { findings: "", charts: "/insights", activity: "/activity" }

export function pathOf(place: Place): string {
  if (place.kind === "home") return "/"
  if (place.kind === "search") {
    const query = new URLSearchParams()
    if (place.words) query.set("q", place.words)
    if (place.appId) query.set("app", place.appId)
    return query.size ? `/search?${query}` : "/search"
  }
  return place.kind === "chat" ? `/chats/${place.id ?? "new"}` : `/loops/${place.id}${TAB_PATHS[place.tab]}`
}

/** Null for an address the app doesn't have. Only search reads what follows a "?". */
export function placeOf(address: string): Place | null {
  const at = address.indexOf("?")
  const [path, query] = at < 0 ? [address, ""] : [address.slice(0, at), address.slice(at)]
  if (path === "/search") {
    const params = new URLSearchParams(query)
    return { kind: "search", words: params.get("q") ?? "", appId: params.get("app") }
  }
  if (path === "/") return { kind: "home" }
  if (path === "/chats/new") return { kind: "chat", id: null }
  const chat = path.match(/^\/chats\/(\d+)$/)
  if (chat) return { kind: "chat", id: Number(chat[1]) }
  const loop = path.match(/^\/loops\/(\d+)(\/[a-z]+)?$/)
  const tab = (Object.keys(TAB_PATHS) as LoopTab[]).find(t => TAB_PATHS[t] === (loop?.[2] ?? ""))
  return loop && tab ? { kind: "loop", id: Number(loop[1]), tab } : null
}
