"use client"

import { useEffect, useRef, useState } from "react"
import { CardHeader, CardRows, CARD_TITLE } from "@/components/chat-card"
import { PlanRows } from "@/components/plan-card"
import { ProblemLine } from "@/components/problem-line"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { ScrollArea } from "@/components/ui/scroll-area"
import { estimate } from "@/lib/limits"
import { editOf, type LoopEdit } from "@/lib/loop-edit"
import { repeatOf } from "@/lib/schedules"
import type { Loop, PlanApp, PlanEdit, RunRecord } from "@/lib/types"
import { useAction } from "@/lib/use-action"
import { cn } from "@/lib/utils"

/** The chat's card for a watchlist, before it runs: what it reads and what that
 *  costs. Changes are saved by Run. Mounted anew for each opening, so it always
 *  starts with the watchlist as it is. */
export function RunDialog({ open, loop, apps: saved, loops, other, onClose, onRun, onOpenLoop }: {
  open: boolean
  loop: Loop
  /** The loop's apps, by name. */
  apps: PlanApp[]
  /** To say which other watchlist already has an app that's searched for. */
  loops: Loop[]
  /** Another loop's run, which this one has to wait for. */
  other: RunRecord | null
  onClose: () => void
  /** Saves the edit first. Rejects when the server refuses either. */
  onRun: (price: number, edit: LoopEdit | null) => Promise<unknown>
  onOpenLoop: (loopId: number) => void
}) {
  const [picked, setPicked] = useState<PlanEdit>({})
  const { busy, problem, act } = useAction()
  const cancel = useRef<HTMLButtonElement>(null)
  // The first button in it would be the one that removes an app.
  useEffect(() => {
    const frame = requestAnimationFrame(() => cancel.current?.focus({ preventScroll: true }))
    return () => cancelAnimationFrame(frame)
  }, [])

  const { apps, limits } = { apps: saved, limits: loop.limits, ...picked }
  const edit = editOf(loop, apps, limits)
  const price = edit ? estimate(apps.length, limits) : loop.full_run_estimate_usd
  const locked = busy !== null
  // What's on its way stays what the card shows.
  const pick = (change: PlanEdit) => { if (!locked) setPicked(prev => ({ ...prev, ...change })) }
  const openOther = (id: number) => { onClose(); onOpenLoop(id) }

  return (
    <Dialog open={open} onOpenChange={next => { if (!next && !locked) onClose() }} disablePointerDismissal={!other && edit !== null}>
      {other ? (
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{other.loop_name ?? "Another watchlist"} is running</DialogTitle>
            <DialogDescription>Only one watchlist runs at a time. Start this when it’s done.</DialogDescription>
          </DialogHeader>
          <DialogFooter><DialogClose render={<Button variant="ghost">Close</Button>} /></DialogFooter>
        </DialogContent>
      ) : (
        // top-2.5 centres the 28px X in the 48px header.
        <DialogContent size="lg" className="flex max-h-[min(720px,calc(100dvh-4rem))] flex-col p-0 [&>button]:top-2.5">
          <CardHeader className="shrink-0"><DialogTitle className={cn(CARD_TITLE, "pr-8")}>{loop.name}</DialogTitle></CardHeader>
          <ScrollArea
            className="flex min-h-0 flex-1 flex-col"
            // A long name is cut instead of making the rows wider.
            viewportClassName="min-h-0 flex-1 !h-auto scroll-fade [&>div[style]]:!min-w-0"
          >
            <div className="p-4">
              <CardRows>
                <PlanRows
                  plan={{ apps, limits, estimate_usd: price, schedule: repeatOf(loop) }} locked={locked} loops={loops.filter(l => l.id !== loop.id)}
                  onApps={apps => pick({ apps })} onLimits={limits => pick({ limits })}
                />
              </CardRows>
            </div>
          </ScrollArea>
          <div className="flex shrink-0 flex-col gap-3 px-4 pb-4">
            <ProblemLine problem={problem} onOpenLoop={openOther} />
            <DialogFooter className="mt-0">
              <DialogClose ref={cancel} render={<Button variant="ghost" disabled={locked}>Cancel</Button>} />
              <Button loading={locked} onClick={() => act("run", async () => { await onRun(price, edit); onClose() }, false)}>Run</Button>
            </DialogFooter>
          </div>
        </DialogContent>
      )}
    </Dialog>
  )
}
