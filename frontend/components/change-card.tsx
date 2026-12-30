"use client"

import { useEffect } from "react"
import { AppsRow, CardRow, ChatCard, Settled, SETTLED } from "@/components/chat-card"
import { CountryChips } from "@/components/country-field"
import { scheduleLabel } from "@/components/plan-card"
import { ProblemLine } from "@/components/problem-line"
import { Button } from "@/components/ui/button"
import { useAction } from "@/lib/use-action"
import { seedIconCache } from "@/lib/app-icons"
import { countriesOf } from "@/lib/countries"
import { dollars, periodLabel, priced, reviewsLabel } from "@/lib/limits"
import { approveLabel, readsNow } from "@/lib/run-text"
import type { ChangeCardData } from "@/lib/types"

/** Only what changes. */
function ChangeRows({ card }: { card: ChangeCardData }) {
  const { add, remove, limits, schedule } = card
  const reads = readsNow(card)
  return (
    <>
      {card.new_name && <CardRow label="New name">{card.new_name}</CardRow>}
      {card.new_category && <CardRow label="Category">{card.new_category}</CardRow>}
      {add.length > 0 && <AppsRow label={add.length === 1 ? "New app" : "New apps"} apps={add} />}
      {remove.length > 0 && <AppsRow label="Remove" apps={remove} />}
      {add.length + remove.length > 0 && <CardRow label="Total apps">{card.total_apps}</CardRow>}
      {limits && <CardRow label="Countries" tall><CountryChips countries={countriesOf(limits)} /></CardRow>}
      {limits && <CardRow label="Period">{periodLabel(limits.max_age_days)}</CardRow>}
      {limits && <CardRow label="Reviews">{reviewsLabel(limits.max_reviews_per_app)}</CardRow>}
      {schedule && <CardRow label="Schedule">{scheduleLabel(schedule)}</CardRow>}
      {card.schedule_estimate_usd !== null && <CardRow label="Each scheduled run">~{dollars(card.schedule_estimate_usd)}</CardRow>}
      {reads && <CardRow label="Reads now">{reads}</CardRow>}
    </>
  )
}

/** A change to one loop, as the chat proposes it. Approved, the user's own message
 *  and the reply say so, and it leaves nothing here. */
export function ChangeCard({ card, unsaid = false, onApprove, onOpenLoop }: {
  card: ChangeCardData
  /** Approved in an old chat, which kept no message about it. */
  unsaid?: boolean
  /** Rejects when the server refuses it. */
  onApprove: () => Promise<unknown> | void
  onOpenLoop?: (loopId: number) => void
}) {
  const { busy, problem, act, off } = useAction()
  useEffect(() => { seedIconCache(Object.fromEntries([...card.add, ...card.remove].map(a => [a.id, a.icon_url]))) }, [card.add, card.remove])

  if (card.state === "approved") return unsaid ? <Settled line="Approved"><ChangeRows card={card} /></Settled> : null
  if (card.state !== "open") return <Settled line={SETTLED[card.state].change}><ChangeRows card={card} /></Settled>
  return (
    <ChatCard
      kind="change" title={card.name}
      action={
        <>
          <ProblemLine problem={problem} onOpenLoop={onOpenLoop} />
          <div className="flex justify-end">
            <Button size="compact" loading={busy !== null} disabled={off} onClick={() => act("approve", onApprove)}>{priced(approveLabel(card), card.estimate_usd)}</Button>
          </div>
        </>
      }
    >
      <ChangeRows card={card} />
    </ChatCard>
  )
}
