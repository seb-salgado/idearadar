"use client"

import { useEffect, useRef, useState } from "react"
import { IconChevronDown } from "@tabler/icons-react"
import type { Loop, RepeatValue, RunRecord } from "@/lib/types"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { MenuItem } from "@/components/ui/menu-item"
import { DropdownMenu, DropdownTrigger, DropdownContent } from "@/components/ui/dropdown"
import { CardRow } from "@/components/chat-card"
import { CollapsedSidebarToggle } from "@/components/sidebar-toggle"
import { ProblemLine } from "@/components/problem-line"
import { RunSpinner, StopButton } from "@/components/run-steps"
import { Tooltip } from "@/components/ui/tooltip"
import { EVERY } from "@/lib/activity"
import { fontWeights } from "@/lib/font-weight"
import { plural } from "@/lib/format"
import { dollars, priced } from "@/lib/limits"
import { UNREACHABLE } from "@/lib/refused"
import { activityOf, runLabel, usualTimeOf } from "@/lib/run-text"
import { SCHEDULES } from "@/lib/schedules"
import { typeClass } from "@/lib/type-scale"
import { useAction } from "@/lib/use-action"
import { cn } from "@/lib/utils"

/** "off" or an interval. One control for whether and how often a loop repeats. */
export type { RepeatValue }

export function repeatValue(loop: Loop): RepeatValue {
  if (!loop.schedule_enabled) return "off"
  return (loop.schedule_interval as RepeatValue | null) ?? "weekly"
}

interface AppTopbarProps {
  loop: Loop
  /** The run going now, in any loop. */
  live: RunRecord | null
  /** The server is away, so `live` is the last that's known. */
  unreachable: boolean
  /** Rejects when the server refuses it. */
  onRun: () => Promise<unknown>
  onStop: () => Promise<unknown>
  /** `price` when it turns the schedule on or up: what each run costs. Rejects when
   *  the server refuses that. */
  onRepeatChange: (repeat: RepeatValue, price?: number) => Promise<unknown>
  /** Opens Activity, where the run's steps are. */
  onShowRun: () => void
  onOpenLoop: (loopId: number) => void
}

export function AppTopbar({ loop, live, unreachable, onRun, onStop, onRepeatChange, onShowRun, onOpenLoop }: AppTopbarProps) {
  const run = live?.loop_id === loop.id ? live : null
  const { busy, act } = useAction()
  // Run and Stop take each other's place, so the keyboard goes from the one that
  // was pressed to the one that replaced it, once the dialog is out of the way.
  const slot = useRef<HTMLDivElement>(null)
  const pressed = useRef(false)
  const going = run !== null
  useEffect(() => {
    if (!pressed.current) return
    pressed.current = false
    const timer = setTimeout(() => {
      if (document.activeElement === document.body) slot.current?.querySelector("button")?.focus({ preventScroll: true })
    }, 300)
    return () => clearTimeout(timer)
  }, [going])
  const press = (what: () => Promise<unknown>) => { pressed.current = true; return what() }
  const label = run && (unreachable ? `${UNREACHABLE} ${activityOf(run)}` : runLabel(run))
  return (
    // Exactly 48px: h-12 with box-sizing border-box, so the border-b sits
    // inside it. The right side holds only this loop's own actions; the
    // collapse toggle lives in the sidebar's header and the theme switch in
    // its footer (chat 2026-12-17).
    <header className="h-12 shrink-0 px-4 border-b border-border flex items-center gap-2">
      {/* Only while the sidebar is closed. -ml-2 puts the glyph's
          edge (8px inside its 32px box) on the 16px gutter. */}
      <CollapsedSidebarToggle className="-ml-2" />

      <div className="flex min-w-0 flex-1 items-center gap-1">
        <h2 className={cn(typeClass("body"), "min-w-0 truncate")} style={{ fontVariationSettings: fontWeights.semibold }}>{loop.name}</h2>
        {/* Only that it's going: what it's doing is in Activity. */}
        {run && (
          <Tooltip content={label} side="right">
            <Button variant="ghost" size="icon-compact" aria-label={`${label}. Open Activity`} onClick={onShowRun} className="shrink-0">
              <RunSpinner />
            </Button>
          </Tooltip>
        )}
      </div>

      <Schedule loop={loop} onChange={onRepeatChange} />

      <div ref={slot} className="shrink-0">
        {run
          ? <StopButton stopping={busy !== null || run.state === "stopping"} onStop={() => act("stop", () => press(onStop))} />
          : <RunButton loop={loop} other={live} onRun={() => press(onRun)} onOpenLoop={onOpenLoop} />}
      </div>
    </header>
  )
}

/** Run, and what it costs before it starts. */
function RunButton({ loop, other, onRun, onOpenLoop }: {
  loop: Loop
  /** Another loop's run, which this one has to wait for. */
  other: RunRecord | null
  onRun: () => Promise<unknown>
  onOpenLoop: (loopId: number) => void
}) {
  const [asking, setAsking] = useState(false)
  const { busy, problem, act } = useAction()
  const apps = loop.curated_apps.length
  const time = usualTimeOf(loop.limits.max_reviews_per_app)
  const start = () => act("run", async () => { await onRun(); setAsking(false) }, false)
  return (
    <>
      <Button size="compact" disabled={!apps} onClick={() => setAsking(true)}>Run</Button>
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{other ? `${other.loop_name ?? "Another watchlist"} is running` : `Run ${loop.name}?`}</DialogTitle>
            <DialogDescription>
              {other ? "Only one watchlist runs at a time. Start this when it’s done."
                : [`It reads what’s new in ${plural(apps, "app")}.`, time].filter(Boolean).join(" ")}
            </DialogDescription>
          </DialogHeader>
          {!other && <ProblemLine problem={problem} onOpenLoop={id => { setAsking(false); onOpenLoop(id) }} />}
          <DialogFooter>
            <DialogClose render={<Button variant="ghost">{other ? "Close" : "Cancel"}</Button>} />
            {!other && <Button loading={busy !== null} onClick={start}>{priced("Run", loop.full_run_estimate_usd)}</Button>}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** Whether and how often it repeats. Turning it on, or up, spends more from then on,
 *  so that asks first, with what each run costs. */
function Schedule({ loop, onChange }: { loop: Loop; onChange: AppTopbarProps["onRepeatChange"] }) {
  const value = repeatValue(loop)
  // Kept while the dialog closes, so its words don't change on the way out.
  const [asked, setAsked] = useState<{ repeat: RepeatValue; button: string }>({ repeat: "weekly", button: "Turn on" })
  const [asking, setAsking] = useState(false)
  const { busy, problem, act } = useAction()
  const price = loop.full_run_estimate_usd
  const pick = (repeat: RepeatValue) => {
    if (repeat === value) return
    const rank = (v: RepeatValue) => SCHEDULES.findIndex(s => s.value === v)
    if (repeat === "off" || (value !== "off" && rank(repeat) > rank(value))) return void onChange(repeat)
    setAsked({ repeat, button: value === "off" ? "Turn on" : "Save" })
    setAsking(true)
  }
  return (
    <>
      {/* One that's on can still be turned off. */}
      <ScheduleMenu value={value} disabled={!loop.curated_apps.length && value === "off"} onChange={pick} />
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent>
          <DialogHeader><DialogTitle>Run {EVERY[asked.repeat]}</DialogTitle></DialogHeader>
          <CardRow label="Estimated price"><span className="tabular-nums">~{dollars(price)} per run</span></CardRow>
          <ProblemLine problem={problem} />
          <DialogFooter>
            <DialogClose render={<Button variant="ghost">Cancel</Button>} />
            <Button loading={busy !== null} onClick={() => act("on", async () => { await onChange(asked.repeat, price); setAsking(false) }, false)}>
              {asked.button}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** "Schedule  Off ▾": a quiet label naming the setting and the current value
 *  after it, like a "Sort by Last updated" control (chat 2026-12-17). The
 *  button hugs its text, and the menu checks the current choice. */
function ScheduleMenu({ value, disabled, onChange }: { value: RepeatValue; disabled: boolean; onChange: (v: RepeatValue) => void }) {
  const [open, setOpen] = useState(false)
  const index = SCHEDULES.findIndex(s => s.value === value)

  return (
    <DropdownMenu open={open} onOpenChange={setOpen} size="compact" disabled={disabled}>
      <DropdownTrigger
        render={
          <Button
            variant="tertiary" size="compact" active={open} disabled={disabled} trailingIcon={IconChevronDown}
            aria-label={`Schedule: ${SCHEDULES[index].label}`}
          >
            {/* A phone shows the value alone, or the loop's name has no room. */}
            <span className="mr-1.5 hidden text-muted-foreground sm:inline">Schedule</span>
            <span style={{ fontVariationSettings: fontWeights.semibold }}>{SCHEDULES[index].label}</span>
          </Button>
        }
      />
      <DropdownContent align="end" checkedIndex={index} className="w-44">
        {SCHEDULES.map((s, n) => (
          <MenuItem
            key={s.value}
            index={n}
            label={s.label}
            checked={s.value === value}
            onSelect={() => onChange(s.value)}
          />
        ))}
      </DropdownContent>
    </DropdownMenu>
  )
}
