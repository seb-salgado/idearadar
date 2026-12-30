"use client"

import { RunLog } from "@/components/activity-log"
import { CARD, CARD_HEADER, Settled } from "@/components/chat-card"
import { PlanRows } from "@/components/plan-card"
import { ProblemLine } from "@/components/problem-line"
import { LiveSteps, StopButton, useRunSeconds } from "@/components/run-steps"
import { fontWeights } from "@/lib/font-weight"
import { UNREACHABLE } from "@/lib/refused"
import { logOf } from "@/lib/run-log"
import { clock, isLive, runLabel } from "@/lib/run-text"
import { typeClass } from "@/lib/type-scale"
import type { PlanCardData, RunRecord } from "@/lib/types"
import { useAction } from "@/lib/use-action"
import { useRunActivity } from "@/lib/use-run-activity"
import { cn } from "@/lib/utils"

/** A run in a chat: a log that fills in while it's going, then one line that
 *  opens to all of it. */
export function RunCard({ run, plan, unreachable = false, onStop }: {
  run: RunRecord
  /** The plan that started it. */
  plan?: PlanCardData
  /** The last poll got no answer, so this is the last that's known. */
  unreachable?: boolean
  /** Rejects when the server refuses it. */
  onStop: () => Promise<unknown> | void
}) {
  const { busy, problem, act } = useAction()
  const seconds = useRunSeconds(run, unreachable)
  const activity = useRunActivity(run)

  if (!isLive(run)) {
    const steps = logOf(run, activity)
    return (
      <div data-card="run" className="-my-2 w-full max-w-130">
        {steps.length ? (
          <RunLog steps={steps} duration={clock(seconds)}>
            {plan && <div className="pt-3"><Settled line="Plan"><PlanRows plan={plan} /></Settled></div>}
          </RunLog>
        ) : (
          // An old run that recorded no steps.
          <p className={cn(typeClass("body"), "py-2 text-muted-foreground")}>{runLabel(run)}</p>
        )}
      </div>
    )
  }
  return (
    <div data-card="run" className="flex w-full max-w-130 flex-col gap-3">
      <div className={cn(CARD, typeClass("body"))}>
        <div className={CARD_HEADER}>
          <span style={{ fontVariationSettings: fontWeights.semibold }}>Run log</span>
          <span className="flex-1 tabular-nums text-muted-foreground">{clock(seconds)}</span>
          <StopButton stopping={busy !== null || run.state === "stopping"} onStop={() => act("stop", onStop)} />
        </div>
        <LiveSteps run={run} />
      </div>
      <ProblemLine problem={unreachable ? { text: UNREACHABLE, loopId: null } : problem} />
    </div>
  )
}
