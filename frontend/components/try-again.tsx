"use client"

import { useState } from "react"
import { Choices } from "@/components/chat-choices"
import { regroupRun, startRun } from "@/lib/api"
import { Refused } from "@/lib/refused"
import { regroupLabel, retryLabel } from "@/lib/run-text"
import type { Choice, RunRecord } from "@/lib/types"

/** Reads what a run missed, or sorts what it left. A run started here or by the
 *  schedule has no chat to do that in. */
export function TryAgain({ run, sort, onStarted, onStale, onOpenLoop }: {
  run: RunRecord
  /** Only sorts, at this price. */
  sort?: { estimate_usd: number }
  onStarted: (run: RunRecord) => void
  /** What there is to try again isn't what this shows any more. */
  onStale: () => void
  onOpenLoop: (loopId: number) => void
}) {
  const { retry, regroup } = sort ? { retry: null, regroup: sort } : run.result ?? {}
  // A refusal says the new price before the run is read again.
  const [now, setNow] = useState<Partial<Record<string, number>>>({})
  const choice = (kind: "retry" | "regroup", label: string, price: number): Choice =>
    ({ action_id: kind, kind, label, price_usd: now[kind] ?? price, used: false })
  const choices = [
    ...(retry ? [choice("retry", retryLabel(run), retry.estimate_usd)] : []),
    ...(regroup ? [choice("regroup", regroupLabel(run), regroup.estimate_usd)] : []),
  ]
  async function start({ kind, price_usd }: Choice) {
    const price = price_usd ?? 0
    try {
      onStarted(await (kind === "retry" ? startRun(run.loop_id, price, { app_ids: retry!.app_ids, retry_of: run.id }) : regroupRun(run.id, price)))
    } catch (err) {
      const { code, price_usd: dearer } = err instanceof Refused ? err.detail : {}
      if (code === "price_changed" && dearer !== undefined) setNow(prev => ({ ...prev, [kind]: dearer }))
      if (code === "card_outdated" || code === "nothing_to_retry" || code === "nothing_to_group") {
        setNow({})
        onStale()
      }
      throw err
    }
  }
  return choices.length > 0 && <Choices quiet choices={choices} onChoose={start} onOpenLoop={onOpenLoop} />
}
