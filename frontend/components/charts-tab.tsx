"use client"

import { useLayoutEffect, useMemo, useRef, useState, type ComponentProps, type CSSProperties, type ReactNode } from "react"
import type { ChartApp, ChartData, Finding } from "@/lib/types"
import { AppIcon } from "@/components/app-icon"
import { ChartSection, Nothing } from "@/components/chart-section"
import { ChartTip, tipData, tipProps, type TipFacts } from "@/components/chart-tip"
import { NeedsSankey } from "@/components/needs-sankey"
import { TabsSubtle, TabsSubtleItem, TabsSubtlePanel } from "@/components/ui/tabs-subtle"
import { axisTicks, blockKey, flowApps, sharedNeeds, TOPICS, type ChartBlock } from "@/lib/charts"
import { focusRing } from "@/lib/focus-ring"
import { fontWeights } from "@/lib/font-weight"
import { plural } from "@/lib/format"
import { percent } from "@/lib/needs-sankey"
import { shortAppName } from "@/lib/search"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/**
 * The Insights tab (plan section 8): the unmet needs that show up in more than
 * one app, strongest first, then what each app's reviews are about.
 *
 * Titles only, no captions: the charts have to read on their own. A click on a need or a block opens the side panel and never
 * leads to another tab. Everything draws at rest, with no entrance.
 */

const semibold = { fontVariationSettings: fontWeights.semibold }

// ── Shared pieces ────────────────────────────────────────────────────────────

/** One part of a column. The focus ring stands off it by a gap in the page's
 *  color, or it would be lost against the fill. Outlined while the side panel shows its
 *  reviews: a gap in the page's color, then a line, so it reads on any fill. */
function Block({
  tip, spoken, color, selected, onClick, className, style, children,
}: {
  /** Shown on hover. */
  tip: TipFacts
  /** The same in words, for screen readers. */
  spoken: string
  color: string
  selected: boolean
  onClick: () => void
  className?: string
  style?: CSSProperties
  children?: ReactNode
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      {...tipProps(tip, spoken)}
      className={cn(
        "relative block cursor-pointer transition-[filter] duration-80 hover:brightness-95 dark:hover:brightness-110",
        focusRing, "focus-visible:z-[2] focus-visible:ring-offset-2 focus-visible:ring-offset-surface-2",
        selected && "z-[2] shadow-[0_0_0_2px_var(--surface-2),0_0_0_4px_var(--foreground)]",
        className,
      )}
      style={{ background: color, ...style }}
    >
      {children}
    </button>
  )
}

interface BlockProps {
  /** The open block's key (lib/charts.ts), or null. */
  openKey: string | null
  onBlock: (block: ChartBlock) => void
}

// ── Review topics by app ─────────────────────────────────────────────────────

const PLOT_HEIGHT = 260

const SCALES = ["Count", "Share"]
const SCALE_ID = "topics-scale"

/** Underline tabs, as the loop's own tabs: one way to
 *  switch a view across the app. No line under the pair: it isn't a bar, so
 *  only the selected tab has one. */
function ScaleTabs({ selected, onSelect }: { selected: number; onSelect: (index: number) => void }) {
  return (
    <div className="flex h-8 shrink-0 items-stretch">
      <TabsSubtle
        variant="line"
        selectedIndex={selected}
        onSelect={onSelect}
        idPrefix={SCALE_ID}
        aria-label="Scale"
      >
        {SCALES.map((label, i) => <TabsSubtleItem key={label} index={i} label={label} />)}
      </TabsSubtle>
    </div>
  )
}

function Legend() {
  return (
    <ul className={cn(typeClass("body"), "mb-3.5 flex flex-wrap gap-x-4 gap-y-1.5 text-muted-foreground")}>
      {TOPICS.map(t => (
        <li key={t.key} className="flex items-center gap-1.5">
          <span aria-hidden className="size-2 shrink-0 rounded-[2px]" style={{ background: t.color }} />
          {t.label}
        </li>
      ))}
    </ul>
  )
}

function TopicColumns({ apps, share, openKey, onBlock }: { apps: ChartApp[]; share: boolean } & BlockProps) {
  const ticks = share ? [0, 25, 50, 75, 100] : axisTicks(Math.max(...apps.map(a => a.review_count)))
  const top = ticks[ticks.length - 1]
  const at = (value: number) => `${(value / top) * 100}%`
  const columns = { gridTemplateColumns: `repeat(${apps.length}, minmax(0, 1fr))` }

  return (
    <div className="grid grid-cols-[2rem_minmax(0,1fr)] gap-x-2 pt-5">
      <div aria-hidden className={cn(typeClass("caption"), "relative text-muted-foreground tabular-nums")}>
        {ticks.map(t => (
          <span key={t} className="absolute right-0 translate-y-1/2" style={{ bottom: at(t) }}>
            {share ? `${t}%` : t}
          </span>
        ))}
      </div>

      <div className="relative" style={{ height: PLOT_HEIGHT }}>
        {ticks.map(t => (
          <div
            key={t}
            aria-hidden
            className={cn("absolute inset-x-0 h-px", t ? "bg-[var(--chart-track)]" : "bg-[var(--chart-grid)]")}
            style={{ bottom: at(t) }}
          />
        ))}
        <ul className="absolute inset-0 grid gap-2" style={columns}>
          {apps.map(app => {
            const name = shortAppName(app.app_name)
            const height = at(share ? top : app.review_count)
            return (
              <li key={app.app_id} aria-label={name} className="relative flex min-w-0 flex-col justify-end">
                {!share && (
                  <span
                    className={cn(typeClass("body"), "absolute inset-x-0 pb-1 text-center tabular-nums")}
                    style={{ bottom: height, ...semibold }}
                  >
                    {app.review_count}
                  </span>
                )}
                <div className="mx-auto flex w-full max-w-50 flex-col-reverse gap-0.5" style={{ height }}>
                  {TOPICS.filter(t => app.topics[t.key].length > 0).map(t => {
                    const n = app.topics[t.key].length
                    const part = percent(n, app.review_count)
                    const block: ChartBlock = { appId: app.app_id, topic: t.key }
                    return (
                      <Block
                        key={t.key}
                        tip={{
                          name: { text: t.label, color: t.color },
                          stats: [[String(n), n === 1 ? "review" : "reviews"], [part, `of ${name}`]],
                        }}
                        spoken={`${t.label}, ${plural(n, "review")}, ${part} of ${name}`}
                        color={t.color}
                        selected={openKey === blockKey(block)}
                        onClick={() => onBlock(block)}
                        className="min-h-0.5 w-full last:rounded-t-md"
                        style={{ flex: `${n} 1 0` }}
                      />
                    )
                  })}
                </div>
              </li>
            )
          })}
        </ul>
      </div>

      {/* Icon and name on one line, the name cut when its column is short, and
          gone under 64px, where it would be two or three letters. The number of
          reviews is on hover. */}
      <ul className={cn(typeClass("caption"), "col-start-2 mt-2.5 grid gap-2")} style={columns}>
        {apps.map(app => {
          const name = shortAppName(app.app_name)
          const reviews = plural(app.review_count, "review")
          return (
            <li key={app.app_id} className="@container min-w-0">
              <span className="sr-only">{name}, {reviews}</span>
              <span aria-hidden className="mx-auto flex w-fit max-w-full items-center gap-1.5" {...tipData({
                name: { text: name }, printed: true,
                stats: [[String(app.review_count), app.review_count === 1 ? "review" : "reviews"]],
              })}>
                <AppIcon appId={app.app_id} appName={app.app_name} className="size-5" decorative />
                <span className="hidden truncate @min-[4rem]:block">{name}</span>
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function ReviewTopics({ apps, ...blockProps }: { apps: ChartApp[] } & BlockProps) {
  const [scale, setScale] = useState(1)
  return (
    <ChartSection title="Review topics by app" aside={<ScaleTabs selected={scale} onSelect={setScale} />}>
      <Legend />
      {SCALES.map((label, i) => (
        <TabsSubtlePanel key={label} index={i} selectedIndex={scale} idPrefix={SCALE_ID}>
          <TopicColumns apps={apps} share={i === 1} {...blockProps} />
        </TabsSubtlePanel>
      ))}
    </ChartSection>
  )
}

// ── Unmet needs across apps ──────────────────────────────────────────────────

const NEEDS_TITLE = "Unmet needs across apps"

function UnmetNeeds({ order, needs, ...props }: Omit<ComponentProps<typeof NeedsSankey>, "title" | "apps"> & {
  /** The topics chart's apps, left to right. */
  order: string[]
}) {
  const apps = useMemo(() => flowApps(needs, order), [needs, order])
  if (!needs.length) return <ChartSection title={NEEDS_TITLE}><Nothing>None yet</Nothing></ChartSection>
  return <NeedsSankey {...props} title={NEEDS_TITLE} needs={needs} apps={apps} />
}

// ── Tab ──────────────────────────────────────────────────────────────────────

export function ChartsTab({
  rows, charts, oneApp, openNeedId, openBlock, onNeed, onBlock,
}: {
  /** The Findings table's findings. */
  rows: Finding[]
  /** Undefined until the loop's data is in, null when it couldn't load. */
  charts: ChartData | null | undefined
  /** The loop watches a single app, so no need can be shared. */
  oneApp: boolean
  /** The need, or the block, that the side panel shows: never both. */
  openNeedId: number | null
  openBlock: ChartBlock | null
  onNeed: (id: number) => void
  onBlock: (block: ChartBlock) => void
}) {
  const area = useRef<HTMLDivElement>(null)
  const needs = useMemo(() => sharedNeeds(rows), [rows])
  const newIds = useMemo(() => new Set(rows.filter(r => r.is_new).map(r => r.id)), [rows])
  const order = useMemo(() => charts?.apps.map(a => a.app_id) ?? [], [charts])
  const loaded = charts !== undefined

  // A need opened from another tab, ⌘K or another loop is brought into view,
  // once its data is in. It takes the focus too, so closing the panel has
  // somewhere to put it back, but not from the tab somebody just picked.
  // Before paint, so the scroll is never seen to jump.
  const shownId = useRef<number | null>(null)
  useLayoutEffect(() => {
    if (!loaded || openNeedId === shownId.current) return
    shownId.current = openNeedId
    if (openNeedId === null) return
    // A need is drawn twice, in the chart and in the narrow tab's list: the one that shows.
    const el = [...area.current?.querySelectorAll<HTMLElement>(`[data-need-id="${openNeedId}"]`) ?? []]
      .find(e => e.offsetParent)
    el?.scrollIntoView({ block: "nearest" })
    if (!document.activeElement?.closest('[role="tablist"]')) el?.focus({ preventScroll: true })
  }, [openNeedId, loaded])

  // The layout keys off the tab's own width, not the window's, since the
  // sidebar eats into it.
  // `relative` keeps the absolute sr-only labels in this scroller: without it
  // they gave <main> hidden overflow, which could push the top bar away.
  return (
    <div ref={area} className="@container relative min-w-0 flex-1 overflow-y-auto">
      {!loaded ? null : charts?.apps.length === 0 && needs.length === 0 ? (
        <Nothing>No reviews yet</Nothing>
      ) : (
        <div>
          {/* Not an empty chart when there's nothing to compare. Needs shared before the loop's other apps were
              removed still show. */}
          {(!oneApp || needs.length > 0) && (
            <UnmetNeeds
              findings={rows} needs={needs} newIds={newIds} openId={openNeedId} onNeed={onNeed}
              order={order} charts={charts}
            />
          )}
          {charts === null ? (
            <ChartSection title="Review topics by app"><Nothing>Couldn&apos;t load</Nothing></ChartSection>
          ) : charts.apps.length > 0 && (
            <ReviewTopics apps={charts.apps} openKey={openBlock && blockKey(openBlock)} onBlock={onBlock} />
          )}
        </div>
      )}
      <ChartTip area={area} />
    </div>
  )
}
