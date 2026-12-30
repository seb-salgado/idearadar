"use client"

import { useState } from "react"
import { CountryField } from "@/components/country-field"
import { Choose, Field } from "@/components/form-field"
import { ProblemLine } from "@/components/problem-line"
import { StarSlider } from "@/components/star-slider"
import { updateLoop } from "@/lib/api"
import { countriesOf, withCountries } from "@/lib/countries"
import { capLabel, capOptions, dollars, estimate, periodLabel, periodOptions, starsOf, withStarsOf } from "@/lib/limits"
import { typeClass } from "@/lib/type-scale"
import type { Limits, Loop } from "@/lib/types"
import { useAction } from "@/lib/use-action"
import { cn } from "@/lib/utils"

/** The settings under the apps: which reviews the loop's runs read, as set when
 *  it was made. A change counts from the next run, so the price of one is last. */
export function ActivitySettings({ loop, onChanged }: { loop: Loop; onChanged: () => void }) {
  // What was picked, until the loop itself has it.
  const [picked, setPicked] = useState<{ limits: Limits; revision: number } | null>(null)
  const { busy, problem, act } = useAction()
  const limits = picked?.revision === loop.revision ? picked.limits : loop.limits
  const { max_age_days: days, max_reviews_per_app: cap } = limits
  const locked = busy !== null
  const save = (next: Limits) => void act("limits", async () => {
    setPicked({ limits: next, revision: loop.revision })
    try {
      await updateLoop(loop.id, { limits: next })
      onChanged()
    } catch (err) {
      setPicked(null)
      throw err
    }
  }, false)
  return (
    // The New watchlist dialog's fields, one to a line: the column is too
    // narrow for a label beside its control.
    <div className="mt-5 flex flex-col gap-4">
      {/* As wide as the apps above, so its plus is under theirs. */}
      <CountryField add="title" title="App Store countries" countries={countriesOf(limits)} disabled={locked} onChange={codes => save(withCountries(limits, codes))} />
      <div className="flex max-w-sm flex-col gap-4">
        <Field label="Ratings"><StarSlider value={starsOf(limits)} onChange={stars => save(withStarsOf(limits, stars))} className="min-h-6" /></Field>
        <Field label="Period">
          <Choose name="Period" disabled={locked} value={days} options={periodOptions(days)} label={periodLabel} onChange={v => save({ ...limits, max_age_days: v })} />
        </Field>
        <Field label="Reviews per app">
          <Choose name="Reviews per app" disabled={locked} value={cap} options={capOptions(cap)} label={capLabel} onChange={v => save({ ...limits, max_reviews_per_app: v })} />
        </Field>
        {/* Only to read, but stacked like the fields above it. */}
        <Field label="Price per run">
          <span aria-live="polite" className={cn(typeClass("body"), "tabular-nums")}>~{dollars(estimate(loop.curated_apps.length, limits))}</span>
        </Field>
        <ProblemLine problem={problem} />
      </div>
    </div>
  )
}
