/**
 * App icon URLs by App Store app id, shared by every icon on the page.
 *
 * Icons saved in the database are seeded in; any other app is looked up on
 * Apple's public iTunes API. When an icon arrives, every listener is told, not
 * just the caller that asked for it. An icon asked for twice (React's test
 * mode runs every effect twice, and the same app shows in many rows) used to
 * stay a letter tile, because only the first asker was told and its effect
 * had already been cleaned up.
 *
 * Pure, with no imports, so it also runs under plain `node` (tests/). The
 * fetch is passed in for the same reason.
 */

type Fetcher = (url: string) => Promise<{ ok: boolean; json(): Promise<unknown> }>

interface LookupResult {
  trackId: number
  artworkUrl100?: string
  artworkUrl512?: string
}

export function createIconStore(fetcher: Fetcher) {
  const urls = new Map<string, string>()
  // Asked of Apple once per page load, whatever the answer: a miss or a
  // failure keeps the letter tile rather than asking again on every render.
  const requested = new Set<string>()
  const pending = new Set<string>()
  const listeners = new Set<() => void>()
  let version = 0
  let scheduled = false

  // Every listener is told even if one throws; the error is logged, not lost.
  function notify() {
    version++
    for (const listener of listeners) {
      try {
        listener()
      } catch (err) {
        console.error("An app icon listener failed", err)
      }
    }
  }

  // Everything asked for in the same moment (all the icons one render
  // mounts) goes in one lookup. Apps seeded in the meantime are skipped.
  async function flush() {
    scheduled = false
    const ids = [...pending].filter(id => !urls.has(id))
    pending.clear()
    if (!ids.length) return
    let changed = false
    try {
      const res = await fetcher(`https://itunes.apple.com/lookup?id=${ids.join(",")}`)
      if (!res.ok) return
      const data = (await res.json()) as { results?: LookupResult[] }
      for (const r of data.results ?? []) {
        const id = String(r.trackId)
        const url = r.artworkUrl100 ?? r.artworkUrl512
        // An icon seeded while the lookup was out is the saved one: keep it.
        if (url && !urls.has(id)) {
          urls.set(id, url)
          changed = true
        }
      }
    } catch {
      // Network or CORS failure: the letter tile stays.
    }
    if (changed) notify()
  }

  return {
    get: (appId: string): string | null => urls.get(appId) ?? null,
    /** Changes whenever an icon arrives; React reads it to know when to redraw. */
    version: (): number => version,
    subscribe(listener: () => void): () => void {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    /** Icons saved in the database. A real URL wins over anything else; an
     *  empty one is ignored, so the app can still be looked up. */
    seed(seeds: Record<string, string | null>) {
      let changed = false
      for (const [id, url] of Object.entries(seeds)) {
        if (url && urls.get(id) !== url) {
          urls.set(id, url)
          changed = true
        }
      }
      if (changed) notify()
    },
    request(appIds: string[]) {
      for (const id of appIds) {
        if (!id || urls.has(id) || requested.has(id)) continue
        requested.add(id)
        pending.add(id)
      }
      if (pending.size && !scheduled) {
        scheduled = true
        queueMicrotask(flush)
      }
    },
  }
}
