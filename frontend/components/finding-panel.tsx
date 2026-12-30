"use client"

/*
 * The finding panel (chats 2026-12-16 and 2026-12-18), whose pieces the
 * Insights tab's panel (chart-reviews.tsx) is built from: a top row with Close
 * on the left and Rate and Export on the right, the title with the details
 * right under it as icon-labelled rows, then the Description and App Store
 * reviews sections, each under a quiet title.
 *
 * Type comes from Fluid's roles only (body 13/20, caption 12/16, title
 * 16/22): nothing under 12px, no uppercase, no letter-spacing.
 * Icons are Tabler at 1.75 stroke, and hover never thickens them.
 * Dividers: only the line under the top row runs the panel's full width.
 * Every other one is an inset break on the content's 20px margins, between
 * sections, never between reviews.
 *
 * Spacing, one step per level (chat 2026-12-17): 4px inside an item, 8px
 * under a heading (a section title, the need's title), 16px between the
 * items or blocks of a section, 24px around a section break and at the
 * panel's top and bottom. Details rows sit on Fluid's 36px row.
 */

import {
  createContext, useContext, useEffect, useRef, useState,
  type ReactElement, type ReactNode, type RefObject,
} from "react"
import { Popover as PopoverPrimitive } from "@base-ui/react/popover"
import {
  IconChartBarPopular,
  IconClock,
  IconDeviceMobile,
  IconX,
} from "@tabler/icons-react"
import type { IconComponent } from "@/lib/icon-context"
import type { Finding, FoundIn, RowRating as RowRatingValue } from "@/lib/types"
import { AppChip } from "@/components/app-chip"
import { AppIcon } from "@/components/app-icon"
import { OpportunityPotentialBadge } from "@/components/opportunity-potential-badge"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { Tooltip } from "@/components/ui/tooltip"
import { DatePickerPopupFrame } from "@/components/ui/date-picker-core"
import { ExportMenu, type ExportDoc } from "@/components/export-menu"
import { RowRating } from "@/components/row-rating"
import { ReviewList, UnmatchedQuotes, unmatchedQuotes } from "@/components/source-reviews"
import { focusRing } from "@/lib/focus-ring"
import { fontWeights } from "@/lib/font-weight"
import { spring, exitFallbackMs } from "@/lib/springs"
import { typeClass } from "@/lib/type-scale"
import { scoreLabel } from "@/lib/opportunity-score"
import { scoreReason } from "@/lib/score-reason"
import { displayName } from "@/lib/format"
import { shortAppName } from "@/lib/search"
import { cn } from "@/lib/utils"
import { SectionTitle } from "@/components/section-title"

/** What the panel gets from FindingDetail. */
export interface FindingPanelProps {
  row: Finding
  exportDoc: ExportDoc
  /** The title, focused when the row swaps in place. */
  titleRef: RefObject<HTMLHeadingElement | null>
  onClose: () => void
  /** An app's chip: the Findings table, filtered to that app. */
  onShowApp: (appName: string) => void
  /** Leave it out for a finding that can't be rated: no Rate button then. */
  onRated?: (rowId: number, rating: RowRatingValue | null) => void
}

const semibold = { fontVariationSettings: fontWeights.semibold }

/** The panel's contents. FindingDetail keys it by row, so each row starts
 *  scrolled to the top with its rating closed. */
export function FindingPanel({
  row, titleRef, exportDoc, onClose, onShowApp, onRated,
}: FindingPanelProps) {
  return (
    <>
      <PanelTop onClose={onClose}>
        {onRated && <RatingPopover row={row} onRated={onRated} trigger={<RateButton rated={!!row.rating} />} />}
        <ExportMenu doc={exportDoc} variant="secondary" />
      </PanelTop>
      <div className="flex-1 min-h-0 overflow-y-auto">
        <section className="flex flex-col gap-2 px-5 py-6">
          <NeedTitle row={row} titleRef={titleRef} />
          <DetailsRows row={row} onShowApp={onShowApp} />
        </section>
        <InsetDivider />
        <section className="flex flex-col gap-2 px-5 py-6">
          <SectionTitle>Description</SectionTitle>
          <p className={cn(typeClass("body"), "break-words")}>{row.description}</p>
        </section>
        {hasReviews(row) && (
          <>
            <InsetDivider />
            <section className="flex flex-col gap-2 px-5 py-6">
              <SectionTitle count={row.review_count}>App Store reviews</SectionTitle>
              <FindingReviews row={row} />
            </section>
          </>
        )}
      </div>
    </>
  )
}

// ---------------------------------------------------------------------------
// The panel's top row
// ---------------------------------------------------------------------------

/** Close on the left, then `children` (Rate, Export) on the right. The
 *  line under it is the panel's only full-width divider. -ml-1.5 lines the
 *  X itself up with the content's 20px edge rather than the button's
 *  invisible bounds; on the right, Export's visible frame ends on it. */
export function PanelTop({ onClose, children }: { onClose: () => void; children?: ReactNode }) {
  return (
    <div className="shrink-0 flex items-center gap-2 pl-4 pr-5 h-12 border-b border-border">
      <Tooltip content="Close" shortcut="Esc" side="bottom">
        <Button variant="ghost" size="icon-compact" onClick={onClose} aria-label="Close panel" className="-ml-1.5">
          <IconX strokeWidth={1.75} />
        </Button>
      </Tooltip>
      <div className="ml-auto flex items-center gap-2">{children}</div>
    </div>
  )
}

/** Rate as a Fluid Button, the same variant and size as Export beside it,
 *  and text only: "Rate", or "Rated" once there's a rating. */
function RateButton({ rated, ...props }: { rated: boolean } & React.ComponentProps<typeof Button>) {
  return (
    <Button variant="secondary" size="compact" {...props}>
      {rated ? "Rated" : "Rate"}
    </Button>
  )
}

// ---------------------------------------------------------------------------
// The panel, as the rating popover's limits
// ---------------------------------------------------------------------------

/** The panel's element, so a popover opened inside it stays inside it. */
export const PanelBoundary = createContext<HTMLElement | null>(null)

// ---------------------------------------------------------------------------
// Text and layout pieces
// ---------------------------------------------------------------------------

/** The unmet need, cased like the table's Unmet need column. Title size
 *  (16/22) at the app's heaviest weight, 550. */
function NeedTitle({ row, titleRef }: { row: Finding; titleRef: RefObject<HTMLHeadingElement | null> }) {
  return (
    <h2
      ref={titleRef}
      tabIndex={-1}
      className={cn(typeClass("title"), "capitalize outline-none break-words")}
      style={semibold}
    >
      {displayName(row.name)}
    </h2>
  )
}

function Muted({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn(typeClass("body"), "text-muted-foreground", className)}>{children}</p>
}

/** A break between two sections: Fluid's Separator, on the content's 20px
 *  margins rather than the panel's full width. */
export function InsetDivider({ className }: { className?: string }) {
  return <Separator data-divider="inset" className={cn("mx-5 data-horizontal:w-auto", className)} />
}

/** Apps as chips, wrapping onto more lines when they don't fit. 4px above and
 *  below a 28px chip make one line the 36px of every other row. */
function AppChips({ apps, onShowApp }: {
  apps: Array<{ app_id: string; app_name: string }>
  onShowApp: (appName: string) => void
}) {
  return (
    <div className="flex flex-wrap gap-1.5 py-1">
      {apps.map(a => (
        <AppChip key={a.app_id} appId={a.app_id} appName={a.app_name} onClick={() => onShowApp(a.app_name)} />
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Details
// ---------------------------------------------------------------------------

/** One Details row on Fluid's 36px row: a Tabler icon at Fluid's control
 *  size (16px, 1.75 stroke, muted) and the label, then the value. Every value
 *  starts 120px in, close enough to its label to read as one line, which is
 *  why the labels are one word each. */
export function DetailRow({ icon: Icon, label, children }: { icon: IconComponent; label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[108px_minmax(0,1fr)] items-start gap-3">
      <span className={cn(typeClass("body"), "flex h-9 items-center gap-2 whitespace-nowrap text-muted-foreground")}>
        <Icon size={16} strokeWidth={1.75} className="shrink-0" />
        {label}
      </span>
      <div className={cn(typeClass("body"), "min-w-0 flex min-h-9 flex-col justify-center")}>{children}</div>
    </div>
  )
}

/** The potential's badge, with why it got that level in a tooltip. The badge
 *  alone when there's no reason to give. A button, so the keyboard reaches the
 *  tooltip too. A press holds it open: Base UI's tooltip closes on one, which
 *  would leave a click or a tap with nothing to see. */
function Potential({ row }: { row: Finding }) {
  const badge = <OpportunityPotentialBadge score={row.score} />
  const reason = scoreReason(row)
  const [held, setHeld] = useState(false)
  if (!reason) return badge
  return (
    <Tooltip
      content={reason}
      forceOpen={held || undefined}
      // Fluid's bubble as it comes, only kept from running wider than the panel.
      className="max-w-64 text-pretty"
    >
      <button
        type="button"
        aria-label={`${scoreLabel(row.score)}. ${reason}`}
        onPointerDown={() => setHeld(true)}
        onClick={() => setHeld(true)}
        // A finger "leaves" as soon as it lifts, so a tap holds until the next one elsewhere.
        onPointerLeave={e => { if (e.pointerType !== "touch") setHeld(false) }}
        onBlur={() => setHeld(false)}
        className={cn(focusRing, "flex cursor-default rounded-lg")}
      >
        {badge}
      </button>
    </Tooltip>
  )
}

/** Found in (every app, the one with most reviews first), Potential (its badge,
 *  the reason on hover), Updated. */
function DetailsRows({ row, onShowApp }: Pick<FindingPanelProps, "row" | "onShowApp">) {
  return (
    <div className="flex flex-col">
      <DetailRow icon={IconDeviceMobile} label="Found in"><AppChips apps={row.apps} onShowApp={onShowApp} /></DetailRow>
      <DetailRow icon={IconChartBarPopular} label="Potential">
        <div className="flex h-9 items-center">
          <Potential row={row} />
        </div>
      </DetailRow>
      <DetailRow icon={IconClock} label="Updated">{updatedDay(row.updated_at)}</DetailRow>
    </div>
  )
}

// ---------------------------------------------------------------------------
// The rating, in a popover
// ---------------------------------------------------------------------------

type PopupActions = { unmount: () => void; close: () => void }

/** The rating behind a click, anchored under its trigger's right edge.
 *  Base UI's Popover owns positioning, outside press, Escape and focus
 *  return; the frame is the installed DatePicker popup's (Fluid's elevated
 *  surface and spring). */
function RatingPopover({
  row, onRated, trigger,
}: {
  row: Finding
  onRated: NonNullable<FindingPanelProps["onRated"]>
  /** The trigger element. It gets `aria-expanded` and the click from Base UI. */
  trigger: ReactElement
}) {
  const [open, setOpen] = useState(false)
  const popup = useRef<HTMLDivElement>(null)
  // The panel is the popover's limit: it never sticks out over the table,
  // and at the panel's narrowest it narrows to fit with 8px either side.
  const panel = useContext(PanelBoundary)
  const [width, setWidth] = useState(320)
  // Hold the unmount until the exit spring ends, as the DatePicker does.
  const actionsRef = useRef<PopupActions | null>(null)
  useEffect(() => {
    if (open) return
    const id = setTimeout(() => actionsRef.current?.unmount(), exitFallbackMs(spring.fast))
    return () => clearTimeout(id)
  }, [open])

  return (
    <PopoverPrimitive.Root
      open={open}
      actionsRef={actionsRef}
      modal={false}
      onOpenChange={(next, details) => {
        if (!next) details.preventUnmountOnClose()
        else if (panel) setWidth(Math.min(320, panel.getBoundingClientRect().width - 16))
        setOpen(next)
      }}
    >
      <PopoverPrimitive.Trigger render={trigger} />
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Positioner
          side="bottom"
          align="end"
          sideOffset={6}
          collisionPadding={8}
          collisionBoundary={panel ?? "clipping-ancestors"}
          className="z-[var(--z-popover,60)] outline-none"
        >
          {/* The cursor starts on the popup: on the first level it would look picked. */}
          <PopoverPrimitive.Popup ref={popup} initialFocus={popup} tabIndex={-1} className="outline-none" aria-label="Your rating">
            <DatePickerPopupFrame
              open={open}
              onExitComplete={() => actionsRef.current?.unmount()}
              className="p-4 select-text"
            >
              <div style={{ width: width - 32 }}>
                <RatingContent row={row} onRated={onRated} />
              </div>
            </DatePickerPopupFrame>
          </PopoverPrimitive.Popup>
        </PopoverPrimitive.Positioner>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  )
}

/** The rating with its question. */
function RatingContent({ row, onRated }: { row: Finding; onRated: NonNullable<FindingPanelProps["onRated"]> }) {
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <p className={typeClass("body")} style={semibold}>How would you rate its potential?</p>
        <Muted>{row.claude_score != null ? `Claude rated it ${scoreLabel(row.claude_score).toLowerCase()}.` : "Claude didn’t rate it."}</Muted>
      </div>
      <RowRating row={row} onRated={onRated} />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Reviews
// ---------------------------------------------------------------------------

/** The reviews app by app, the app with most reviews first, each under its icon,
 *  name and count. The count is plain: the section's total has the badge, and
 *  two alike right under each other read as the same thing twice. A finding in one app needs no such heading: its Found in
 *  says which. */
function FindingReviews({ row }: { row: Finding }) {
  if (row.apps.length === 1) return <AppReviews app={row.apps[0]} />
  return (
    <div className="flex flex-col gap-6 pt-2">
      {row.apps.map(app => (
        <section key={app.app_id} className="flex flex-col gap-3">
          <h4 className={cn(typeClass("body"), "flex items-center gap-2")} title={app.app_name}>
            <AppIcon appId={app.app_id} appName={app.app_name} className="size-5" decorative />
            <span className="min-w-0 truncate">{shortAppName(app.app_name)}</span>
            <span className="text-muted-foreground tabular-nums">{app.review_count}</span>
          </h4>
          <AppReviews app={app} />
        </section>
      ))}
    </div>
  )
}

/** One app's reviews, then any evidence quote found word for word in none of
 *  them, so no quote silently disappears. Without stored reviews (older
 *  findings) the quotes stand alone. */
function AppReviews({ app }: { app: FoundIn }) {
  if (!app.source_reviews.length) return <UnmatchedQuotes quotes={app.evidence_quotes} title="From the reviews" />
  return (
    <div className="flex flex-col gap-6">
      <ReviewList reviews={app.source_reviews} appId={app.app_id} />
      <UnmatchedQuotes quotes={unmatchedQuotes(app.source_reviews, app.evidence_quotes)} />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

function hasReviews(row: Finding): boolean {
  return row.apps.some(a => a.source_reviews.length > 0 || a.evidence_quotes.length > 0)
}

/** "Oct 4": the day the row last changed, without a time. */
function updatedDay(iso: string | null): string {
  if (!iso) return "—"
  const d = new Date(iso)
  const sameYear = d.getFullYear() === new Date().getFullYear()
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) })
}
