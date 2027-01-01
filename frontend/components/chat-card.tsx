"use client"

import type { ReactNode } from "react"
import { IconListSearch } from "@tabler/icons-react"
import { AppChip } from "@/components/app-chip"
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion"
import { fontWeights } from "@/lib/font-weight"
import { typeClass } from "@/lib/type-scale"
import type { CardState, PlanApp } from "@/lib/types"
import { cn } from "@/lib/utils"

/** Every card in a chat: the outline Fluid's Card draws, and no shadow, since it
 *  rests in the page. */
export const CARD = "w-full max-w-130 overflow-hidden rounded-xl border border-border/60"
/** The bar at the top of one, over a line from edge to edge. */
export const CARD_HEADER = "flex h-12 items-center gap-2 border-b border-border px-4"

/** The name in that bar. */
export const CARD_TITLE = cn(typeClass("body"), "min-w-0 flex-1 truncate")

/** That bar for a watchlist, with its icon before the name. */
export function CardHeader({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div className={cn(CARD_HEADER, className)}>
      <IconListSearch aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      {children}
    </div>
  )
}

/** A proposal: its name in the bar, then its rows with 16px around them. */
export function ChatCard({ kind, title, action, children }: { kind: string; title: string; action: ReactNode; children: ReactNode }) {
  return (
    <div data-card={kind} className={CARD}>
      <CardHeader><div className={CARD_TITLE} style={{ fontVariationSettings: fontWeights.semibold }}>{title}</div></CardHeader>
      <div className="flex flex-col gap-4 p-4">
        <CardRows>{children}</CardRows>
        <div className="flex flex-col gap-3">{action}</div>
      </div>
    </div>
  )
}

/** Rows of 28px, 8px apart: one every 36px. */
export function CardRows({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-2">{children}</div>
}

/** A label and its value, the values in one column. The labels' is wide enough
 *  for the longest, "Each scheduled run", on one line. `tall` is for a value 28px
 *  high already: words get there with 4px above and below, like the label's. */
export function CardRow({ label, tall, children }: { label: string; tall?: boolean; children: ReactNode }) {
  return (
    <div className={cn(typeClass("body"), "flex gap-3")}>
      <div className="w-32 shrink-0 py-1 text-muted-foreground">{label}</div>
      <div className={cn("min-w-0 flex-1 text-foreground", !tall && "py-1")}>{children}</div>
    </div>
  )
}

/** `onRemove` lets each app go but the last, and `add` comes after them. */
export function AppsRow({ label, apps, disabled, onRemove, add }: {
  label: string
  apps: PlanApp[]
  disabled?: boolean
  onRemove?: (id: string) => void
  add?: ReactNode
}) {
  return (
    <CardRow label={label} tall>
      <ul className="flex flex-wrap gap-1.5">
        {apps.map(a => (
          <li key={a.id} className="min-w-0">
            <AppChip appId={a.id} appName={a.name} disabled={disabled} onRemove={onRemove && apps.length > 1 ? () => onRemove(a.id) : undefined} />
          </li>
        ))}
        {add && <li>{add}</li>}
      </ul>
    </CardRow>
  )
}

/** What a card that can't be approved any more says. */
export const SETTLED: Record<Exclude<CardState, "open" | "approved">, { plan: string; change: string }> = {
  replaced: { plan: "Replaced by a newer plan", change: "Replaced by a newer change" },
  dismissed: { plan: "Cancelled", change: "Cancelled" },
  outdated: { plan: "Out of date", change: "Out of date" },
  loop_deleted: { plan: "This watchlist was deleted", change: "This watchlist was deleted" },
}

/** What a card leaves behind: one quiet line that opens to the card's rows. */
export function Settled({ line, children }: { line: string; children: ReactNode }) {
  return (
    // The row brings 12px of its own, so its words line up with the message's.
    <div className="-mx-3 -my-2 w-[calc(100%+1.5rem)] max-w-136">
      <Accordion type="multiple" className="w-full">
        <AccordionItem value="card" highlight="trigger">
          <div className="w-fit max-w-full">
            <AccordionTrigger className="[&>span:first-child]:min-w-0 [&>span:first-child]:flex-initial">
              {line}
            </AccordionTrigger>
          </div>
          <AccordionContent><CardRows>{children}</CardRows></AccordionContent>
        </AccordionItem>
      </Accordion>
    </div>
  )
}
