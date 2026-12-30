/**
 * Saved chats. The server keeps them and writes every turn (backend/chat.py);
 * this holds the copy on screen and follows a reply until it's in. Plain logic
 * with the server handed in, so it also runs under plain `node` (tests/).
 * lib/chats.ts is its hook.
 *
 * A chat isn't part of a loop: it can start one and change several.
 */
import { isGone, Refused } from "./refused.ts"
import type { ChatRecord } from "./types.ts"

interface Server {
  chats: () => Promise<ChatRecord[]>
  /** Null when it was deleted. */
  chat: (id: number) => Promise<ChatRecord | null>
  remove: (id: number) => Promise<unknown>
  seen: (id: number) => Promise<unknown>
}

const REPLY_MS = 700
const AWAY_MS = 2000

export function createChatStore(server: Server) {
  /** The one last written in first. Null until they're loaded. */
  let chats: ChatRecord[] | null = null
  const listeners = new Set<() => void>()

  // Answers don't come in the order they were asked for, so each has the moment
  // it was asked, and only a newer one replaces what's here.
  let clock = 0
  const at = new Map<number, number>()
  /** Deleted. An id is never used again. */
  const gone = new Set<number>()

  let visible = false
  let listing: Promise<void> | null = null
  let listAgain = false
  let following = false
  let timer: ReturnType<typeof setTimeout> | undefined

  function set(next: ChatRecord[] | null) {
    chats = next && next.toSorted((a, b) => b.updated_at.localeCompare(a.updated_at))
    listeners.forEach(l => l())
    follow()
  }
  const isNewer = (id: number, asked: number) => !gone.has(id) && asked > (at.get(id) ?? 0)
  function accept(chat: ChatRecord, asked: number) {
    if (!isNewer(chat.id, asked)) return
    at.set(chat.id, asked)
    set([chat, ...(chats ?? []).filter(c => c.id !== chat.id)])
  }
  function drop(id: number) {
    gone.add(id)
    set(chats && chats.filter(c => c.id !== id))
  }

  /** False when the server is away. */
  async function read(id: number): Promise<boolean> {
    const asked = ++clock
    try {
      const chat = await server.chat(id)
      if (chat) accept(chat, asked)
      else drop(id)
      return true
    } catch {
      return false
    }
  }

  // The reply is written on the server, so it gets there even if the page was
  // closed in between. Here it's only waited for.
  function follow(wait = REPLY_MS) {
    if (following) return
    clearTimeout(timer)
    if (!visible || !chats?.some(c => c.replying)) return
    timer = setTimeout(async () => {
      following = true
      const answers = await Promise.all((chats ?? []).filter(c => c.replying).map(c => read(c.id)))
      following = false
      follow(answers.every(Boolean) ? REPLY_MS : AWAY_MS)
    }, wait)
  }

  async function list() {
    do {
      listAgain = false
      const asked = ++clock
      const found = await server.chats().catch(() => null)
      if (!found) continue   // The server is away: what's here stays.
      const kept = (chats ?? []).filter(c => !isNewer(c.id, asked))
      const fresh = found.filter(c => isNewer(c.id, asked))
      fresh.forEach(c => at.set(c.id, asked))
      set([...kept, ...fresh])
    } while (listAgain)
  }
  function refresh(): Promise<void> {
    if (listing) listAgain = true
    else listing = list().finally(() => { listing = null })
    return listing!
  }

  return {
    get: () => chats,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    setVisible(next: boolean) {
      visible = next
      follow()
    },
    refresh,
    /** Change a chat on the server. The answer is the chat as it is then, and a
     *  refusal can bring it too. */
    async write(id: number | null, what: () => Promise<ChatRecord>): Promise<ChatRecord> {
      const asked = ++clock
      const settle = (chat: ChatRecord) => {
        // Whatever was asked meanwhile can be from before or after this, so
        // nothing asked until now counts, and it's asked once more.
        const unsure = clock !== asked
        if (isNewer(chat.id, asked)) accept(chat, ++clock)
        if (unsure) read(chat.id)
      }
      try {
        const chat = await what()
        settle(chat)
        return chat
      } catch (err) {
        if (err instanceof Refused && err.detail.chat) settle(err.detail.chat)
        else if (id !== null && isGone(err)) read(id)
        throw err
      }
    },
    markSeen(id: number) {
      set(chats && chats.map(c => (c.id === id ? { ...c, unread: false } : c)))
      // Not saved: the next refresh brings the mark back, and this tries again.
      server.seen(id).catch(() => {})
    },
    async remove(id: number) {
      await server.remove(id).catch(err => { if (!isGone(err)) throw err })
      drop(id)
    },
  }
}
