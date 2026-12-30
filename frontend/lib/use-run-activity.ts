import { useEffect, useState } from "react"
import { fetchActivity } from "@/lib/api"
import { isLive } from "@/lib/run-text"
import type { ActivityRun, RunRecord } from "@/lib/types"

/** Asked for right now, so a run's card and its result ask once. */
const asking = new Map<string, Promise<ActivityRun | null>>()

function ask(run: RunRecord): Promise<ActivityRun | null> {
  const known = asking.get(run.id)
  if (known) return known
  const answer = fetchActivity(run.loop_id)
    .then(a => a.runs.find(r => r.run_id === run.id) ?? null)
    .catch(() => null)
    .finally(() => asking.delete(run.id))
  asking.set(run.id, answer)
  return answer
}

/** A run as the timeline has it, with its findings, once it's over. Undefined
 *  until it's known, null when it can't be had. */
export function useRunActivity(run: RunRecord): ActivityRun | null | undefined {
  const [got, setGot] = useState<{ id: string; activity: ActivityRun | null } | null>(null)
  const over = !isLive(run)
  useEffect(() => {
    if (!over) return
    let here = true
    ask(run).then(activity => { if (here) setGot({ id: run.id, activity }) })
    return () => { here = false }
    // The rest of the record doesn't change once it's over.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [over, run.id])
  return over && got?.id === run.id ? got.activity : undefined
}
