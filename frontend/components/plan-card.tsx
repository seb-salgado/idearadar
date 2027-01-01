"use client"

import { useEffect, useState } from "react"
import { IconChevronDown } from "@tabler/icons-react"
import { AddApp } from "@/components/add-app"
import { AppsRow, CardRow, ChatCard, Settled, SETTLED } from "@/components/chat-card"
import { CountryChips, CountryField } from "@/components/country-field"
import { ProblemLine } from "@/components/problem-line"
import { StarRange } from "@/components/star-range"
import { StarSlider } from "@/components/star-slider"
import { Button } from "@/components/ui/button"
import { DropdownContent, DropdownMenu, DropdownTrigger } from "@/components/ui/dropdown"
import { MenuItem } from "@/components/ui/menu-item"
import { useAction } from "@/lib/use-action"
import { seedIconCache } from "@/lib/app-icons"
import { fontWeights } from "@/lib/font-weight"
import { countriesOf, withCountries } from "@/lib/countries"
import { capOptions, dollars, offerOf, periodLabel, periodOptions, reviewsLabel, starsOf, withStarsOf } from "@/lib/limits"
import { SCHEDULES } from "@/lib/schedules"
import { typeClass } from "@/lib/type-scale"
import { MAX_APPS, watchedBy } from "@/lib/new-loop"
import type { Limits, Loop, PlanApp, PlanCardData, PlanEdit, RepeatValue } from "@/lib/types"

export const scheduleLabel = (value: RepeatValue) => SCHEDULES.find(s => s.value === value)?.label ?? "Off"

/** A value that can be changed, unless `locked`: the top bar's schedule button, with its words
 *  where the plain values have theirs. */
export function Pick<T extends string | number | null>({ name, value, options, label, locked, onPick }: {
  name: string
  value: T
  options: T[]
  label: (value: T) => string
  locked: boolean
  onPick: (value: T) => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <DropdownMenu open={open && !locked} onOpenChange={o => setOpen(o && !locked)} size="compact">
      <DropdownTrigger
        render={
          <Button
            // Not `disabled`, which would drop the cursor while a pick is saved.
            aria-disabled={locked || undefined}
            variant="tertiary" size="compact" active={open && !locked} trailingIcon={IconChevronDown} aria-label={`${name}: ${label(value)}`}
            className="aria-disabled:cursor-default aria-disabled:opacity-50"
          >
            <span className={typeClass("body")} style={{ fontVariationSettings: fontWeights.normal }}>{label(value)}</span>
          </Button>
        }
      />
      <DropdownContent align="start" checkedIndex={options.indexOf(value)} className="w-44">
        {options.map((v, n) => <MenuItem key={label(v)} index={n} label={label(v)} checked={v === value} onSelect={() => onPick(v)} />)}
      </DropdownContent>
    </DropdownMenu>
  )
}

const NO_LOOPS: Loop[] = []

/** `onLimits` makes the countries, the ratings, the period and the reviews
 *  editable, and `onApps` the apps. */
export function PlanRows({ plan, apps = plan.apps, limits = plan.limits, price = plan.estimate_usd, locked = false, loops = NO_LOOPS, onApps, onLimits }: {
  plan: Pick<PlanCardData, "apps" | "limits" | "estimate_usd" | "schedule">
  apps?: PlanApp[]
  limits?: Limits
  price?: number
  locked?: boolean
  /** To say which watchlist already has an app that's searched for. */
  loops?: Loop[]
  onApps?: (apps: PlanApp[]) => void
  onLimits?: (limits: Limits) => void
}) {
  const { max_age_days: days, max_reviews_per_app: cap } = limits
  /** A control is 28px high, and the words in its place aren't. */
  const tall = !!onLimits
  return (
    <>
      <AppsRow
        label="Apps" apps={apps} disabled={locked} onRemove={onApps && (id => onApps(apps.filter(a => a.id !== id)))}
        add={onApps && (
          <AddApp
            trigger="chip" listed={apps.map(a => ({ app_id: a.id }))} disabled={locked || apps.length >= MAX_APPS}
            detailOf={app => watchedBy(app, loops)} onAdd={({ id, name, icon_url }) => onApps([...apps, { id, name, icon_url }])}
          />
        )}
      />
      <CardRow label="Countries" tall>
        {onLimits
          ? <CountryField add="chip" countries={countriesOf(limits)} disabled={locked} onChange={codes => onLimits(withCountries(limits, codes))} />
          : <CountryChips countries={countriesOf(limits)} />}
      </CardRow>
      <CardRow label="Ratings" tall={tall}>
        {onLimits
          ? <StarSlider value={starsOf(limits)} onChange={stars => onLimits(withStarsOf(limits, stars))} className="h-7 max-w-60" />
          : <StarRange min={starsOf(limits)[0]} max={limits.max_stars} />}
      </CardRow>
      <CardRow label="Period" tall={tall}>
        {onLimits
          ? <Pick name="Period" locked={locked} value={days} options={periodOptions(days)} label={periodLabel} onPick={v => onLimits({ ...limits, max_age_days: v })} />
          : periodLabel(days)}
      </CardRow>
      <CardRow label="Reviews" tall={tall}>
        {onLimits
          ? <Pick name="Reviews" locked={locked} value={cap} options={capOptions(cap)} label={reviewsLabel} onPick={v => onLimits({ ...limits, max_reviews_per_app: v })} />
          : reviewsLabel(cap)}
      </CardRow>
      <CardRow label="Estimated price">
        <span aria-live={onLimits && "polite"} className="tabular-nums">{dollars(price)}</span>
      </CardRow>
      <CardRow label="Schedule">{scheduleLabel(plan.schedule)}</CardRow>
    </>
  )
}

/** A new loop, as the chat proposes it. Approved, it's in the card of the run
 *  it started, so it leaves nothing here. */
export function PlanCard({ card, loops, onEdit, onStart, onOpenLoop }: {
  card: PlanCardData
  loops?: Loop[]
  /** Saves them. Resolves once `card` has the server's answer, and rejects
   *  when it refuses. */
  onEdit: (change: PlanEdit) => Promise<unknown>
  /** Rejects when the server refuses it. */
  onStart: (limits: Limits, price: number) => Promise<unknown> | void
  onOpenLoop?: (loopId: number) => void
}) {
  // On its way to the server. Only one at a time, and not during an approval,
  // so what's approved is what the card shows.
  const [picked, setPicked] = useState<PlanEdit | null>(null)
  const { apps, limits, price } = offerOf(card, picked)
  const { busy, problem, act, off } = useAction()
  const save = (next: PlanEdit) => act("edit", async () => {
    setPicked(next)
    try { await onEdit(next) } finally { setPicked(null) }
  }, false)
  useEffect(() => { seedIconCache(Object.fromEntries(card.apps.map(a => [a.id, a.icon_url]))) }, [card.apps])

  if (card.state === "approved") return card.run_id ? null : <Settled line="Approved"><PlanRows plan={card} /></Settled>
  if (card.state !== "open") return <Settled line={SETTLED[card.state].plan}><PlanRows plan={card} /></Settled>
  return (
    <ChatCard
      kind="plan" title={card.name}
      action={
        <>
          <ProblemLine problem={problem} onOpenLoop={onOpenLoop} />
          <div className="flex justify-end">
            <Button size="compact" loading={busy === "start"} disabled={off} onClick={() => act("start", () => onStart(limits, price))}>Start watchlist</Button>
          </div>
        </>
      }
    >
      <PlanRows
        plan={card} apps={apps} limits={limits} price={price} locked={off} loops={loops}
        onApps={apps => save({ apps })} onLimits={limits => save({ limits })}
      />
    </ChatCard>
  )
}
