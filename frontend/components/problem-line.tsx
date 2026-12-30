"use client"

import { useContext, useEffect } from "react"
import { Button } from "@/components/ui/button"
import type { Problem } from "@/lib/refused"
import { RunsOver } from "@/lib/runs-over"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** Why the button above it did nothing. A run that was in the way is one only
 *  until it ends. */
export function ProblemLine({ problem, onOpenLoop, className }: {
  problem: Problem | null
  onOpenLoop?: (loopId: number) => void
  className?: string
}) {
  const { isOver, need } = useContext(RunsOver)
  const runId = problem?.runId ?? null
  useEffect(() => { if (runId) need([runId]) }, [runId, need])
  if (!problem?.text || (runId && isOver(runId))) return null
  const { loopId } = problem
  return (
    <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-2", className)}>
      <p role="alert" className={cn(typeClass("body"), "text-pretty text-muted-foreground")}>{problem.text}</p>
      {loopId !== null && onOpenLoop && <Button variant="secondary" size="compact" onClick={() => onOpenLoop(loopId)}>Open watchlist</Button>}
    </div>
  )
}
