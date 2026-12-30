"use client"

import { useEffect, useState } from "react"
import { IconAlertCircle, IconCheck, IconCircleDashed, IconPlayerStopFilled } from "@tabler/icons-react"
import { Button } from "@/components/ui/button"
import { liveSteps } from "@/lib/run-log"
import { isLive, sayOnce, type Said } from "@/lib/run-text"
import type { RunRecord } from "@/lib/types"
import { cn } from "@/lib/utils"

/** Something is going: a step, a row in the sidebar, the loop page's title. An
 *  even ring, since Fluid's button spinner shrinks into two dots, which read as
 *  punctuation next to a name. */
export function RunSpinner({ size = 14, className }: { size?: number; className?: string }) {
  return (
    // Tabler's own circle (24px box, radius 9), so it is the size of its icons.
    <svg aria-hidden width={size} height={size} viewBox="0 0 24 24" fill="none" className={cn("shrink-0 animate-spin motion-reduce:animate-none", className)}>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.2" strokeWidth="1.75" />
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" pathLength="100" strokeDasharray="30 70" />
    </svg>
  )
}

/** Stops a run, in its card and on its loop's page. */
export function StopButton({ stopping, onStop, className }: { stopping: boolean; onStop: () => void; className?: string }) {
  return (
    <Button variant="secondary" size="compact" leadingIcon={IconPlayerStopFilled} loading={stopping} onClick={onStop} className={className}>
      Stop
    </Button>
  )
}

/** The rows of a run's log while it's going: what's done, where it is, and
 *  what's next. The same in a chat and in Activity. The lines between them are
 *  inset: only the one under a header reaches both edges. */
export function LiveSteps({ run }: { run: RunRecord }) {
  return (
    <ol>
      {liveSteps(run).map((s, i) => (
        <li key={s.key} className={cn("mx-4 flex min-h-10 items-center gap-2.5 border-border py-2", i > 0 && "border-t")}>
          <span className="flex size-4 shrink-0">
            {s.state === "now" ? <RunSpinner size={16} />
              : s.state === "done" ? <IconCheck aria-hidden size={16} strokeWidth={1.75} className="text-muted-foreground" />
              : s.state === "waiting" ? <IconCircleDashed aria-hidden size={16} strokeWidth={1.75} className="text-muted-foreground" />
              : <IconAlertCircle aria-hidden size={16} strokeWidth={1.75} className={s.state === "failed" ? "text-destructive" : "text-muted-foreground"} />}
          </span>
          <span className={s.state === "waiting" ? "text-muted-foreground" : "text-foreground"}>{s.label}</span>
          {s.spoken && <span className="sr-only">{s.spoken}</span>}
          {s.meta && <span className="tabular-nums text-muted-foreground">{s.meta}</span>}
        </li>
      ))}
    </ol>
  )
}

/** How long a run has been going. Stands still once it's over, and while
 *  nobody knows whether it's still going. */
export function useRunSeconds(run: RunRecord, still = false): number {
  const [now, setNow] = useState(() => Date.now())
  const going = isLive(run) && !still
  useEffect(() => {
    if (!going) return
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [going])
  const until = run.ended_at ? Date.parse(run.ended_at) : now
  return Math.max(0, Math.round((until - Date.parse(run.started_at)) / 1000))
}

/** Says each step once to a screen reader, and how the run ended. Once on a
 *  page, and always there: a status that arrives with its words isn't read. */
export function RunStatus({ run, shown }: {
  run: RunRecord | null
  /** Its loop or its chat is on screen. */
  shown: boolean
}) {
  const [said, setSaid] = useState<Said>({ key: null, words: "" })
  const next = sayOnce(said, run, shown)
  if (next !== said) setSaid(next)
  return <p role="status" className="sr-only">{next.words}</p>
}
