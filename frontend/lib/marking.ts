"use client"

import { useCallback, type Dispatch, type SetStateAction } from "react"
import { markPeopleSeen, markPersonSeen } from "@/lib/api"
import { rememberOpened } from "@/lib/search"
import type { Finding } from "@/lib/types"

/** `ids` that are still in `present`. The same set when none have gone. */
export function keepOnly(ids: Set<number>, present: number[]): Set<number> {
  const here = new Set(present)
  const kept = [...ids].filter(id => here.has(id))
  return kept.length === ids.size ? ids : new Set(kept)
}

/**
 * Clears (or sets) the "new reviews since you last looked" marker of a table's
 * findings: on screen at once, saved behind. `onSaved` hears of each one saved.
 */
export function useMarking<Row extends Finding>(
  rows: Row[], setRows: Dispatch<SetStateAction<Row[]>>, reload: () => void, onSaved?: () => void,
) {
  /** One finding was opened. A failed save puts the marker back, so the screen
   *  doesn't keep showing a state that isn't stored. */
  const markOpened = useCallback((rowId: number) => {
    rememberOpened(rowId)
    if (!rows.find(r => r.id === rowId)?.is_new) return
    setRows(prev => prev.map(r => (r.id === rowId ? { ...r, is_new: false } : r)))
    markPersonSeen(rowId).then(onSaved, err => {
      console.error("Marking the row seen failed", err)
      setRows(prev => prev.map(r => (r.id === rowId ? { ...r, is_new: true } : r)))
    })
  }, [rows, setRows, onSaved])

  /** Many marked opened (or new again) at once: the batch bar's action. A failed
   *  save reloads, so the screen goes back to what is stored. */
  const markRows = useCallback((rowIds: number[], seen: boolean) => {
    const ids = new Set(rowIds)
    const changing = rows.filter(r => ids.has(r.id) && r.is_new === seen).map(r => r.id)
    if (!changing.length) return
    const now = new Set(changing)
    setRows(prev => prev.map(r => (now.has(r.id) ? { ...r, is_new: !seen } : r)))
    markPeopleSeen(changing, seen).then(onSaved, err => {
      console.error("Marking rows failed", err)
      reload()
    })
  }, [rows, setRows, reload, onSaved])

  return { markOpened, markRows }
}
