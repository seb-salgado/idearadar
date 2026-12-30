"use client"

import { useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { AddApp } from "@/components/add-app"
import { AppChip } from "@/components/app-chip"
import { CountryField } from "@/components/country-field"
import { Choose, Field } from "@/components/form-field"
import { scheduleLabel } from "@/components/plan-card"
import { ProblemLine } from "@/components/problem-line"
import { StarSlider } from "@/components/star-slider"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { InputField, InputGroup } from "@/components/ui/input-group"
import { ScrollArea } from "@/components/ui/scroll-area"
import { fetchDefaultLimits } from "@/lib/api"
import { countriesOf, withCountries } from "@/lib/countries"
import { capLabel, capOptions, estimate, periodLabel, periodOptions, priced, starsOf, withStarsOf } from "@/lib/limits"
import { canStart, isTaken, MAX_APPS, newLoopOf, suggestName, watchedBy, type NewLoop } from "@/lib/new-loop"
import { problemOf, Refused, type Problem } from "@/lib/refused"
import { RunsOver } from "@/lib/runs-over"
import { SCHEDULES } from "@/lib/schedules"
import { typeClass } from "@/lib/type-scale"
import type { Limits, Loop, RepeatValue, RunRecord, StoreApp } from "@/lib/types"
import { useAction } from "@/lib/use-action"
import { cn } from "@/lib/utils"

const NO_LOOPS: Loop[] = []
/** Until the default limits are asked for again. */
const RETRY_MS = 3000

/** Makes a loop and starts it, without the chat. Mounted anew for each opening,
 *  so it always starts empty. */
export function NewLoopDialog({ open, loops: known, live, unreachable, unsure, onClose, onStart }: {
  open: boolean
  /** Null until they're loaded. */
  loops: Loop[] | null
  /** The run going now, which this one has to wait for. */
  live: RunRecord | null
  /** The server is away. */
  unreachable: boolean
  /** The last press of Start got no answer, and may have made the loop. */
  unsure: boolean
  onClose: () => void
  /** Opens the loop once it's made. Rejects when it wasn't. */
  onStart: (loop: NewLoop, price: number) => Promise<void>
}) {
  const loops = known ?? NO_LOOPS
  const [apps, setApps] = useState<StoreApp[]>([])
  // Null follows the apps.
  const [typedName, setTypedName] = useState<string | null>(null)
  const [limits, setLimits] = useState<Limits | null>(null)
  const [schedule, setSchedule] = useState<RepeatValue>("off")
  /** The name on its way to the server, or made. It's what's shown while the loop
   *  itself comes into the list, where its name would count as taken. */
  const [sent, setSent] = useState<string | null>(null)
  /** What the server refused, until something in it changes. */
  const [refused, setRefused] = useState<{ key: string; code?: string } | null>(null)
  /** The price it gave instead, for as many apps and reviews. */
  const [quote, setQuote] = useState<{ apps: number; cap: number | null; countries: string; usd: number } | null>(null)
  const startButton = useRef<HTMLButtonElement>(null)
  const { problem, act } = useAction()
  const { isOver } = useContext(RunsOver)

  // Asked again until they're here, and at once when the server is back.
  const [failed, setFailed] = useState<Problem | null>(null)
  const loaded = limits !== null
  useEffect(() => {
    if (loaded || unreachable || !open) return
    let over = false
    let again: ReturnType<typeof setTimeout> | undefined
    const ask = () => void fetchDefaultLimits().then(
      limits => { if (!over) setLimits(limits) },
      err => {
        if (over) return
        setFailed(problemOf(err))
        again = setTimeout(ask, RETRY_MS)
      },
    )
    ask()
    return () => { over = true; clearTimeout(again) }
  }, [loaded, unreachable, open])

  const locked = sent !== null
  const suggested = suggestName(apps, loops)
  const name = sent ?? (typedName?.trim() || suggested)
  const key = JSON.stringify([name, apps, limits, schedule])
  const cap = limits?.max_reviews_per_app ?? null
  const price = !limits ? 0 : quote?.apps === apps.length && quote.cap === cap && quote.countries === countriesOf(limits).join() ? quote.usd : estimate(apps.length, limits)

  const refusal = problem && refused?.key === key ? { ...problem, code: refused.code } : null
  const nameTaken = open && !locked && (isTaken(name, loops) || refusal?.code === "name_taken")
  const waiting = live !== null || (!!refusal?.runId && !isOver(refusal.runId))
  const line: Problem | null = locked || !open ? null
    : live ? { text: `${live.loop_name ?? "Another watchlist"} is running. Start this when it’s done.`, loopId: null }
    : unsure ? problem ?? problemOf(null)
    : !limits || !known ? (unreachable ? problemOf(null) : failed)
    : refusal?.code === "name_taken" ? null : refusal

  async function start() {
    if (!limits) return
    setSent(name)
    let worked = true
    await act("start", async () => {
      try {
        await onStart(newLoopOf(apps, { name, limits, schedule }), price)
        onClose()
      } catch (err) {
        worked = false
        const detail = err instanceof Refused ? err.detail : null
        // Without an answer it may have been made after all, and under the same
        // name the server won't make it twice. A taken one stays to be changed,
        // now that the suggestion has moved on.
        if (!detail || detail.code === "name_taken") setTypedName(name)
        if (detail?.price_usd !== undefined) setQuote({ apps: apps.length, cap, countries: countriesOf(limits).join(), usd: detail.price_usd })
        setRefused({ key, code: detail?.code })
        setSent(null)
        throw err
      }
    }, false)
    if (worked) return
    // The button was off meanwhile, and the dialog itself can have taken the cursor.
    requestAnimationFrame(() => {
      if (document.activeElement?.matches("body, [role=dialog]")) startButton.current?.focus({ preventScroll: true })
    })
  }

  return (
    <Dialog open={open} onOpenChange={next => { if (!next && !locked) onClose() }} disablePointerDismissal={apps.length > 0}>
      {/* top-2.5 centres the 28px X in the 48px header. */}
      <DialogContent size="lg" className="flex max-h-[min(720px,calc(100dvh-4rem))] flex-col p-0 [&>button]:top-2.5">
        <DialogHeader className="mb-0 h-12 shrink-0 justify-center border-b border-border px-6"><DialogTitle>New watchlist</DialogTitle></DialogHeader>
        <ScrollArea
          className="flex min-h-0 flex-1 flex-col"
          // A long name is cut instead of making the rows wider.
          viewportClassName="min-h-0 flex-1 !h-auto scroll-fade [&>div[style]]:!min-w-0"
        >
          <div className="flex flex-col gap-4 px-6 pt-6 pb-5">
            <InputGroup className="w-full">
              {/* On a wrapper: the field's own onBlur draws its ring. */}
              <FirstField onBlur={() => { if (!typedName?.trim()) setTypedName(null) }}>
                <InputField
                  index={0} label="Name" placeholder="Sleep apps" autoComplete="off" disabled={locked}
                  value={sent ?? typedName ?? suggested} onChange={setTypedName}
                  error={nameTaken ? "A watchlist already has that name." : undefined}
                />
              </FirstField>
            </InputGroup>
            <AppsField apps={apps} loops={loops} locked={locked} onChange={setApps} />
            {/* Until they're loaded, the defaults' place is kept. */}
            <Field label="App Store countries">
              <div className="min-h-7">
                {limits && <CountryField countries={countriesOf(limits)} disabled={locked} onChange={codes => setLimits(withCountries(limits, codes))} />}
              </div>
            </Field>
            <Field label="Ratings">
              <div className="min-h-6">
                {limits && <StarSlider value={starsOf(limits)} disabled={locked} onChange={stars => setLimits(withStarsOf(limits, stars))} />}
              </div>
            </Field>
            <div className="grid grid-cols-2 gap-4">
              <Field label="Period">
                <div className="min-h-9">
                  {limits && (
                    <Choose
                      name="Period" disabled={locked} value={limits.max_age_days} options={periodOptions(limits.max_age_days)}
                      label={periodLabel} onChange={v => setLimits({ ...limits, max_age_days: v })}
                    />
                  )}
                </div>
              </Field>
              <Field label="Reviews per app">
                <div className="min-h-9">
                  {limits && (
                    <Choose
                      name="Reviews per app" disabled={locked} value={cap} options={capOptions(cap)}
                      label={capLabel} onChange={v => setLimits({ ...limits, max_reviews_per_app: v })}
                    />
                  )}
                </div>
              </Field>
            </div>
            <Field label="Schedule">
              <Choose<RepeatValue>
                name="Schedule" disabled={locked} value={schedule} options={SCHEDULES.map(s => s.value)} label={scheduleLabel} onChange={setSchedule}
              />
            </Field>
          </div>
        </ScrollArea>
        <div className="shrink-0 px-6 pt-1 pb-6">
          <ProblemLine problem={line} />
          <DialogFooter className={line ? "mt-4" : "mt-0"}>
            <DialogClose render={<Button variant="ghost" disabled={locked}>Cancel</Button>} />
            <Button
              ref={startButton} loading={locked} onClick={start}
              disabled={waiting || !known || !canStart({ apps, name, limits, unsure })}
            >
              {priced("Start watchlist", apps.length > 0 && limits ? price : null)}
            </Button>
          </DialogFooter>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** Around the field that has the cursor when the dialog opens. */
function FirstField({ onBlur, children }: { onBlur: () => void; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    // Before the dialog's own frame, which would pick the scroll area in a low window.
    const frame = requestAnimationFrame(() => box.current?.querySelector("input")?.focus({ preventScroll: true }))
    return () => cancelAnimationFrame(frame)
  }, [])
  return <div ref={box} onBlur={onBlur}>{children}</div>
}

/** The picked apps and Add app. */
function AppsField({ apps, loops, locked, onChange }: {
  apps: StoreApp[]
  loops: Loop[]
  locked: boolean
  onChange: (apps: StoreApp[]) => void
}) {
  const list = useRef<HTMLUListElement>(null)
  /** Which button gets the cursor next. They're one for each app, then Add app. */
  const next = useRef<number | null>(null)
  const focus = (n: number) => list.current?.querySelectorAll("button")[n]?.focus({ preventScroll: true })
  // Before the paint: a removed button would drop the cursor to the dialog.
  useLayoutEffect(() => {
    if (next.current === null) return
    focus(next.current)
    next.current = null
  }, [apps])
  const full = apps.length >= MAX_APPS

  function add(app: StoreApp) {
    // The menu gives the cursor back to Add app, unless that's now off.
    if (apps.length + 1 >= MAX_APPS) next.current = apps.length
    onChange([...apps, app])
  }
  function remove(n: number) {
    next.current = n
    onChange(apps.filter((_, i) => i !== n))
  }
  return (
    <Field label="Apps">
      <ul ref={list} className="flex flex-wrap gap-1.5">
        {apps.map((app, n) => (
          <li key={app.id} className="min-w-0"><AppChip appId={app.id} appName={app.name} disabled={locked} onRemove={() => remove(n)} /></li>
        ))}
        <li key="add">
          <AddApp
            trigger="labelled" listed={apps.map(a => ({ app_id: a.id }))} disabled={full || locked}
            detailOf={app => watchedBy(app, loops)} onAdd={add}
          />
        </li>
      </ul>
      {full && <p className={cn(typeClass("body"), "mt-2 text-muted-foreground")}>{MAX_APPS} apps is the most a watchlist can hold.</p>}
    </Field>
  )
}
