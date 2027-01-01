"use client"

import { useEffect, useRef, useState, type ReactElement, type ReactNode } from "react"
import { Popover } from "@base-ui/react/popover"
import { IconCurrencyDollar, IconDeviceMobile, IconX } from "@tabler/icons-react"
import { AppIcon } from "@/components/app-icon"
import { DetailRow, InsetDivider, PanelTop } from "@/components/finding-panel"
import { FoundInIcons } from "@/components/found-in"
import { SectionTitle } from "@/components/section-title"
import { ReviewList } from "@/components/source-reviews"
import { Button } from "@/components/ui/button"
import { DatePickerPopupFrame } from "@/components/ui/date-picker-frame"
import { Tooltip } from "@/components/ui/tooltip"
import { focusRing, focusRingInset } from "@/lib/focus-ring"
import { fontWeights } from "@/lib/font-weight"
import { plural } from "@/lib/format"
import { dollars, estimate } from "@/lib/limits"
import { MAX_APPS } from "@/lib/new-loop"
import { shortAppName } from "@/lib/search"
import { exitFallbackMs, spring } from "@/lib/springs"
import type { Suggestions } from "@/lib/suggested-apps"
import { typeClass } from "@/lib/type-scale"
import type { Loop, SuggestedApp } from "@/lib/types"
import { cn } from "@/lib/utils"

const body = typeClass("body")
const muted = cn(body, "text-muted-foreground")
const semibold = { fontVariationSettings: fontWeights.semibold }

interface Props {
  loop: Loop
  suggestions: Suggestions
  /** Opens the reviews that name it, in the side panel. */
  onReviews: (appId: string) => void
}

/** Room for one more app. */
const full = (loop: Loop) => loop.curated_apps.length >= MAX_APPS

/** The watched apps whose reviews name it, once each. */
const namedIn = (app: SuggestedApp) => [...new Map(app.reviews.map(r => [r.app_id, { app_id: r.app_id, app_name: r.app_name }])).values()]
/** What one more app adds to a run. */
const pricePerRun = ({ curated_apps: { length: n }, limits }: Loop) => `~${dollars(estimate(n + 1, limits) - estimate(n, limits))}`

// ── Shared pieces ───────────────────────────────────────────────────────────────

/** Which of an app's two answers was pressed, until the server has it. */
function useAnswer(app: SuggestedApp, { add, dismiss, busy }: Suggestions) {
  const [going, setGoing] = useState<"add" | "dismiss" | null>(null)
  const answer = (which: "add" | "dismiss") => ({
    loading: busy && going === which, disabled: busy,
    onClick: () => {
      setGoing(which)
      void (which === "add" ? add : dismiss)(app).then(() => setGoing(null))
    },
  })
  return { adding: answer("add"), dismissing: answer("dismiss") }
}

function Answers({ app, loop, suggestions }: { app: SuggestedApp; loop: Loop; suggestions: Suggestions }) {
  const { adding, dismissing } = useAnswer(app, suggestions)
  return (
    <div className="flex shrink-0 items-center gap-1">
      <Button size="compact" variant="primary" {...adding} disabled={adding.disabled || full(loop)} aria-label={`Add ${shortAppName(app.name)}`}>Add</Button>
      <Button size="compact" variant="ghost" {...dismissing} aria-label={`Dismiss ${shortAppName(app.name)}`}>Dismiss</Button>
    </div>
  )
}

/** What was just answered, until the next answer. */
function Answered({ suggestions: { last, undo, busy } }: { suggestions: Suggestions }) {
  return (
    <div role="status" className="flex min-w-0 items-center gap-1 empty:hidden">
      {last && <>
        <span className={cn(muted, "truncate")}>{last.name} {last.added ? "added" : "dismissed"}</span>
        <Undo key={last.changeId} busy={busy} onUndo={undo} />
      </>}
    </div>
  )
}

function Undo({ busy, onUndo }: { busy: boolean; onUndo: () => void }) {
  const [going, setGoing] = useState(false)
  return <Button size="compact" variant="ghost" loading={busy && going} disabled={busy} onClick={() => { setGoing(true); onUndo() }}>Undo</Button>
}

function Pop({ trigger, label, hover = false, align = "start", children }: {
  trigger: ReactElement; label: string; hover?: boolean; align?: "start" | "end"; children: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const popup = useRef<HTMLDivElement>(null)
  // Holds the unmount until the exit ends, as the rating's popover does.
  const actions = useRef<{ unmount: () => void; close: () => void } | null>(null)
  useEffect(() => {
    if (open) return
    const id = setTimeout(() => actions.current?.unmount(), exitFallbackMs(spring.fast))
    return () => clearTimeout(id)
  }, [open])
  return (
    <Popover.Root open={open} actionsRef={actions} onOpenChange={(next, details) => { if (!next) details.preventUnmountOnClose(); setOpen(next) }}>
      <Popover.Trigger render={trigger} openOnHover={hover} delay={200} closeDelay={150} />
      <Popover.Portal>
        <Popover.Positioner side="bottom" align={align} sideOffset={6} collisionPadding={8} className="z-[var(--z-popover,60)] outline-none">
          <Popover.Popup ref={popup} initialFocus={popup} tabIndex={-1} aria-label={label} className="outline-none">
            <DatePickerPopupFrame open={open} onExitComplete={() => actions.current?.unmount()} className="p-4 select-text">
              {children}
            </DatePickerPopupFrame>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div className="flex min-h-6 items-center gap-3"><span className={cn(muted, "w-24 shrink-0")}>{label}</span><span className={cn(body, "flex min-w-0 items-center gap-2 tabular-nums")}>{children}</span></div>
}

/** Why it's suggested, then the answer: Linear's hover card. */
function Why({ app, loop, suggestions, onReviews }: Props & { app: SuggestedApp }) {
  return (
    <div className="flex w-72 flex-col gap-3">
      <div className="flex items-center gap-2">
        <AppIcon appId={app.app_id} appName={app.name} decorative className="size-5" />
        <p className={cn(body, "min-w-0 truncate")} style={semibold}>{shortAppName(app.name)}</p>
      </div>
      {app.reason && <p className={cn(body, "text-pretty")}>{app.reason}</p>}
      <div className="flex flex-col gap-1">
        {app.reviews.length > 0 && (
          <Fact label="Named in">
            <FoundInIcons apps={namedIn(app)} />
            {/* Closes the card, so the panel isn't opened under it. */}
            <Popover.Close render={<Button size="compact" variant="secondary" onClick={() => onReviews(app.app_id)}>{plural(app.reviews.length, "review")}</Button>} />
          </Fact>
        )}
        {full(loop) ? <Fact label="Watching">{loop.curated_apps.length} of {MAX_APPS} apps</Fact>
          : <Fact label="Adds per run">{pricePerRun(loop)}</Fact>}
      </div>
      <div className="-ml-0.5"><Answers app={app} loop={loop} suggestions={suggestions} /></div>
    </div>
  )
}

// ── Above the tabs ──────────────────────────────────────────────────────────────

/** Apps to add, over the findings and insights until each is answered. Hovering
 *  or pressing one says why. No
 *  line under it: it's a strip, not a bar. */
export function SuggestedApps({ loop, suggestions, onReviews }: Props) {
  if (!suggestions.apps.length && !suggestions.last) return null
  return (
    <section aria-label="Apps to add" className="flex min-h-12 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 px-4 pt-3 pb-1">
      {suggestions.apps.length > 0 && <span className={cn(muted, "shrink-0")}>Apps to add</span>}
      {suggestions.apps.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {suggestions.apps.map(app => (
            <li key={app.app_id}>
              <Pop
                hover label={`Why ${shortAppName(app.name)} is suggested`}
                trigger={
                  // Dashed: a filled chip is an app the watchlist already has.
                  <button type="button" className={cn("flex h-7 cursor-pointer items-center gap-1.5 rounded-lg border border-dashed border-foreground/25 pl-1 pr-2.5 transition-colors duration-80 hover:bg-hover data-popup-open:bg-active", focusRing)}>
                    <AppIcon appId={app.app_id} appName={app.name} decorative className="size-5" />
                    <span className={typeClass("caption")}>{shortAppName(app.name)}</span>
                  </button>
                }
              >
                <Why app={app} loop={loop} suggestions={suggestions} onReviews={onReviews} />
              </Pop>
            </li>
          ))}
        </ul>
      )}
      <Answered suggestions={suggestions} />
    </section>
  )
}

// ── In the settings ─────────────────────────────────────────────────────────────

/** Under the watched apps, as rows of the same list that aren't in it yet. */
export function SuggestedInSettings({ loop, suggestions, onReviews }: Props) {
  if (!suggestions.apps.length && !suggestions.last) return null
  return (
    <div className="mt-4">
      <div className="flex min-h-7 items-center justify-between gap-2">
        <SectionTitle as="h4" count={suggestions.apps.length}>Apps to add</SectionTitle>
        <Answered suggestions={suggestions} />
      </div>
      <ul className="-mx-2 mt-1">
        {suggestions.apps.map(app => <SuggestedRow key={app.app_id} app={app} loop={loop} suggestions={suggestions} onReviews={onReviews} />)}
      </ul>
    </div>
  )
}

function SuggestedRow({ app, loop, suggestions, onReviews }: Props & { app: SuggestedApp }) {
  const { adding, dismissing } = useAnswer(app, suggestions)
  return (
    <li className="flex items-center gap-1">
      <Pop
        hover label={`Why ${shortAppName(app.name)} is suggested`}
        trigger={
          <button type="button" className={cn("flex h-9 min-w-0 flex-1 cursor-pointer items-center gap-3 rounded-lg px-2 text-left transition-colors duration-80 hover:bg-hover data-popup-open:bg-active", focusRingInset)}>
            <AppIcon appId={app.app_id} appName={app.name} decorative className="size-5" />
            <span className={cn(typeClass("subtitle"), "truncate text-muted-foreground")}>{shortAppName(app.name)}</span>
          </button>
        }
      >
        <Why app={app} loop={loop} suggestions={suggestions} onReviews={onReviews} />
      </Pop>
      <Button size="compact" variant="secondary" {...adding} disabled={adding.disabled || full(loop)} aria-label={`Add ${shortAppName(app.name)}`}>Add</Button>
      <Tooltip content="Dismiss" side="left">
        {/* The glyph sits on the column's edge, as the + over the apps does. */}
        <Button size="icon-compact" variant="ghost" {...dismissing} aria-label={`Dismiss ${shortAppName(app.name)}`} className="-mr-0.5"><IconX strokeWidth={1.75} /></Button>
      </Tooltip>
    </li>
  )
}

// ── The reviews ─────────────────────────────────────────────────────────────────

/** One suggestion with the reviews behind it. */
export function SuggestedAppPanel({ loop, suggestions, app, onShow, onClose }: Omit<Props, "onReviews"> & {
  app: SuggestedApp
  /** Another suggestion. */
  onShow: (appId: string) => void
  onClose: () => void
}) {
  const { apps } = suggestions
  const at = apps.indexOf(app)
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <PanelTop onClose={onClose}>
        {apps.length > 1 && <>
          <span className={cn(muted, "tabular-nums")}>{at + 1} of {apps.length}</span>
          <Button size="compact" variant="secondary" onClick={() => onShow(apps[(at + 1) % apps.length].app_id)}>Next</Button>
        </>}
      </PanelTop>
      <div key={app.app_id} className="min-h-0 flex-1 overflow-y-auto">
        <section className="flex flex-col gap-2 px-5 py-6">
          <div className="flex items-center gap-2">
            <AppIcon appId={app.app_id} appName={app.name} className="size-6" decorative />
            <h2 className={cn(typeClass("title"), "min-w-0 break-words")} style={semibold}>{shortAppName(app.name)}</h2>
          </div>
          {app.reason && <p className={cn(body, "text-pretty")}>{app.reason}</p>}
          <div>
            <DetailRow icon={IconDeviceMobile} label="Named in"><FoundInIcons apps={namedIn(app)} /></DetailRow>
            {!full(loop) && <DetailRow icon={IconCurrencyDollar} label="Adds"><span className="tabular-nums">{pricePerRun(loop)} per run</span></DetailRow>}
          </div>
          <Answers app={app} loop={loop} suggestions={suggestions} />
        </section>
        <InsetDivider />
        <section className="flex flex-col gap-4 px-5 py-6">
          <SectionTitle count={app.reviews.length}>App Store reviews</SectionTitle>
          {namedIn(app).map(from => (
            <div key={from.app_id} className="flex flex-col gap-3">
              <div className="flex items-center gap-1.5">
                <AppIcon appId={from.app_id} appName={from.app_name} className="size-5" decorative />
                <h4 className={muted}>{shortAppName(from.app_name)}</h4>
              </div>
              <ReviewList appId={from.app_id} reviews={app.reviews.filter(r => r.app_id === from.app_id)} />
            </div>
          ))}
        </section>
      </div>
    </div>
  )
}
