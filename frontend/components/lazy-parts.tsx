"use client"

import { useEffect } from "react"
import { lazyPart } from "@/lib/lazy-part"

// What the first screen doesn't need. Each loads when what opens it is pointed
// at or focused, and the rest once the page is up, so the keys, a tap and a
// quick click find it there too.

export const [Chat, preloadChat] = lazyPart(() => import("@/components/chat").then(m => m.Chat))
export const [ChartsTab, preloadCharts] = lazyPart(() => import("@/components/charts-tab").then(m => m.ChartsTab))
export const [ActivityTab, preloadActivity] = lazyPart(() => import("@/components/activity-tab").then(m => m.ActivityTab))
export const [CommandPalette, preloadPalette] = lazyPart(() => import("@/components/command-palette").then(m => m.CommandPalette))
export const [SearchPage, preloadSearch] = lazyPart(() => import("@/components/search-page").then(m => m.SearchPage))
export const [NewLoopDialog, preloadNewLoop] = lazyPart(() => import("@/components/new-loop-dialog").then(m => m.NewLoopDialog))
export const [RunDialog, preloadRun] = lazyPart(() => import("@/components/run-dialog").then(m => m.RunDialog))

/** For whatever opens a part: gets it while the pointer or focus is on the way. */
export const preloadOn = (...preloads: Array<() => void>) => {
  const all = () => preloads.forEach(preload => preload())
  return { onPointerEnter: all, onFocus: all }
}

/** Gets every part once the page has what it opened for, and nothing else to do. */
export function usePreloadRest(ready: boolean) {
  useEffect(() => {
    if (!ready) return
    const all = () => [preloadChat, preloadCharts, preloadActivity, preloadPalette, preloadSearch, preloadNewLoop, preloadRun].forEach(preload => preload())
    // Safari has no requestIdleCallback.
    if (!window.requestIdleCallback) {
      const timer = setTimeout(all, 1000)
      return () => clearTimeout(timer)
    }
    const idle = window.requestIdleCallback(all)
    return () => window.cancelIdleCallback(idle)
  }, [ready])
}
