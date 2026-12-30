import { useEffect, useMemo, useState, useSyncExternalStore } from "react"
import * as api from "@/lib/api"
import { createRunStore, type RunState } from "@/lib/run-store"
import type { RunRecord } from "@/lib/types"

const onVisibility = (changed: () => void) => {
  document.addEventListener("visibilitychange", changed)
  return () => document.removeEventListener("visibilitychange", changed)
}
/** The browser tab is being looked at. */
export const useVisible = () =>
  useSyncExternalStore(onVisibility, () => document.visibilityState === "visible", () => true)

export interface Runs extends RunState {
  /** Undefined until it's known, null when it was deleted. */
  get: (id: string) => RunRecord | null | undefined
  need: (ids: string[]) => void
  poll: () => void
  put: (run: RunRecord) => void
}

/** Every run the app shows (lib/run-store.ts). `onPoll`: the server answered,
 *  and whether there's news. */
export function useRuns(onPoll: (news: boolean) => void): Runs {
  const [store] = useState(() => createRunStore({ live: api.fetchLiveRun, run: api.fetchRun }))
  const state = useSyncExternalStore(store.subscribe, store.get, store.get)
  const visible = useVisible()
  useEffect(() => { store.listen(onPoll) }, [store, onPoll])
  useEffect(() => {
    store.setVisible(visible)
    return () => store.setVisible(false)
  }, [store, visible])
  return useMemo(() => ({
    ...state, get: (id: string) => state.known[id], need: store.need, poll: store.poll, put: store.put,
  }), [state, store])
}
