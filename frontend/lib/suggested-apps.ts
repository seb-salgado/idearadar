"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { addApp, declineApp, fetchSuggestedApps, undoAppChange } from "@/lib/api"
import { isGone } from "@/lib/refused"
import { shortAppName } from "@/lib/search"
import type { Loop, SuggestedApp } from "@/lib/types"

/** The last answer, for Undo. */
interface Answer { changeId: number; name: string; added: boolean }

export type Suggestions = ReturnType<typeof useSuggestedApps>

/** The apps the agent suggests for a loop, and what the user can answer. `onProblem`
 *  gets what the server refused, and null once something else is tried. */
export function useSuggestedApps(loop: Loop, onChanged: () => void, onProblem: (err: unknown | null) => void) {
  const loopId = loop.id
  const [apps, setApps] = useState<SuggestedApp[]>([])
  const [last, setLast] = useState<Answer | null>(null)
  const [busy, setBusy] = useState(false)
  // Loads can overlap; only the newest one's answer counts.
  const request = useRef(0)
  const load = useCallback(() => {
    const req = ++request.current
    return fetchSuggestedApps(loopId)
      .then(next => { if (req === request.current) setApps(next) })
      // Deleted: the list of loops closes its page. Else what's on screen stays.
      .catch(err => { if (!isGone(err)) console.error("Loading the suggested apps failed", err) })
  }, [loopId])
  // A run's end and every change to the loop's apps raise its revision.
  useEffect(() => { void load() }, [load, loop.revision, loop.latest_run?.id, loop.latest_run?.state])

  // One at a time: a second click would act on a list that's about to change.
  async function act(change: () => Promise<number | null>, app: SuggestedApp | null, added = false) {
    if (busy) return
    setBusy(true)
    onProblem(null)
    try {
      const changeId = await change()
      setLast(app && changeId !== null ? { changeId, name: shortAppName(app.name), added } : null)
    } catch (err) {
      setLast(null)
      onProblem(err)
    }
    await load()
    onChanged()
    setBusy(false)
  }
  return {
    apps, last, busy,
    add: (app: SuggestedApp) => act(() => addApp(loopId, app.app_id, app.name), app, true),
    dismiss: (app: SuggestedApp) => act(() => declineApp(loopId, app.app_id), app),
    undo: () => { if (last) void act(() => undoAppChange(loopId, last.changeId), null) },
  }
}
