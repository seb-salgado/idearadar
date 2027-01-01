"use client"

import { useEffect, useState, type ComponentType } from "react"

/** Between two looks at whether the server is back. */
const RETRY_MS = 3000
/** A reload that didn't help isn't tried again for this long. */
const RELOAD_EVERY_MS = 15_000
const RELOADED_KEY = "idearadar:reloaded-for-part"

/** Gets a part that didn't arrive, by loading the page again: the bundler never
 *  asks twice for a file that failed. Every tab and chat has its own address, so
 *  it comes back to the same place. Not before the server answers. */
async function reload() {
  if (Date.now() - Number(sessionStorage.getItem(RELOADED_KEY)) < RELOAD_EVERY_MS) return
  const page = await fetch(window.location.href, { method: "HEAD", cache: "no-store" }).catch(() => null)
  if (!page?.ok) return
  sessionStorage.setItem(RELOADED_KEY, String(Date.now()))
  window.location.reload()
}

/**
 * A part of the app that loads apart from the page. `preload` fetches it ahead
 * of time. Once it's here it draws at once, without the empty frame that
 * React.lazy and next/dynamic show even then, so a tab never flickers.
 */
export function lazyPart<P extends object>(load: () => Promise<ComponentType<P>>) {
  let part: ComponentType<P> | null = null
  let coming: Promise<void> | null = null

  const preload = () => {
    coming ??= load().then(loaded => { part = loaded })
    return coming
  }

  function Part(props: P) {
    const [Loaded, setLoaded] = useState<ComponentType<P> | null>(() => part)
    useEffect(() => {
      if (Loaded) return
      let gone = false
      let timer: ReturnType<typeof setInterval> | undefined
      preload().then(() => { if (!gone) setLoaded(() => part) }, () => {
        if (gone) return
        reload()
        timer = setInterval(reload, RETRY_MS)
      })
      return () => { gone = true; clearInterval(timer) }
    }, [Loaded])
    return Loaded && <Loaded {...props} />
  }

  return [Part, () => { preload().catch(() => {}) }] as const
}
