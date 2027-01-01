"use client"

import { useEffect, useRef, useState, type ComponentProps } from "react"
import { IconChevronDown } from "@tabler/icons-react"
import type { Loop, PlanApp, RepeatValue, RunRecord } from "@/lib/types"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogClose, DialogContent, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { MenuItem } from "@/components/ui/menu-item"
import { DropdownMenu, DropdownTrigger, DropdownContent } from "@/components/ui/dropdown"
import { CardRow } from "@/components/chat-card"
import { preloadOn, preloadRun, RunDialog } from "@/components/lazy-parts"
import { CollapsedSidebarToggle } from "@/components/sidebar-toggle"
import { ProblemLine } from "@/components/problem-line"
import { RunSpinner, StopButton } from "@/components/run-steps"
import { Tooltip } from "@/components/ui/tooltip"
import { EVERY } from "@/lib/activity"
import { fontWeights } from "@/lib/font-weight"
import { dollars } from "@/lib/limits"
import type { LoopEdit } from "@/lib/loop-edit"
import { UNREACHABLE } from "@/lib/refused"
import { activityOf, runLabel } from "@/lib/run-text"
import { repeatOf, SCHEDULES } from "@/lib/schedules"
import { typeClass } from "@/lib/type-scale"
import { useAction } from "@/lib/use-action"
import { cn } from "@/lib/utils"

interface AppTopbarProps {
  loop: Loop
  /** The loop's apps, by name. */
  apps: PlanApp[]
  loops: Loop[]
  /** The run going now, in any loop. */
  live: RunRecord | null
  /** The server is away, so `live` is the last that's known. */
  unreachable: boolean
  /** Saves the edit, then runs at that price. Rejects when the server refuses either. */
  onRun: (price: number, edit: LoopEdit | null) => Promise<unknown>
  onStop: () => Promise<unknown>
  /** `price` when it turns the schedule on or up: what each run costs. Rejects when
   *  the server refuses that. */
  onRepeatChange: (repeat: RepeatValue, price?: number) => Promise<unknown>
  /** Opens Activity, where the run's steps are. */
  onShowRun: () => void
  onOpenLoop: (loopId: number) => void
}

export function AppTopbar({ loop, apps, loops, live, unreachable, onRun, onStop, onRepeatChange, onShowRun, onOpenLoop }: AppTopbarProps) {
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
          : <RunButton loop={loop} apps={apps} loops={loops} other={live} onRun={(price, edit) => press(() => onRun(price, edit))} onOpenLoop={onOpenLoop} />}
      </div>
    </header>
  )
}

/** Run, which first shows what it reads and costs. */
function RunButton(props: Omit<ComponentProps<typeof RunDialog>, "open" | "onClose">) {
  /** Each opening is a new one (`n`). */
  const [dialog, setDialog] = useState({ open: false, n: 0 })
  return (
    <>
      <Button size="compact" disabled={!props.loop.curated_apps.length} {...preloadOn(preloadRun)} onClick={() => setDialog(prev => ({ open: true, n: prev.n + 1 }))}>Run</Button>
      {dialog.n > 0 && <RunDialog key={dialog.n} open={dialog.open} onClose={() => setDialog(prev => ({ ...prev, open: false }))} {...props} />}
    </>
  )
}

/** Whether and how often it repeats. Turning it on, or up, spends more from then on,
 *  so that asks first, with what each run costs. */
function Schedule({ loop, onChange }: { loop: Loop; onChange: AppTopbarProps["onRepeatChange"] }) {
  const value = repeatOf(loop)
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
