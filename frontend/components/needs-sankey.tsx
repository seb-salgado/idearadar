"use client"

import { useId, useMemo, useRef, useState, type ReactNode } from "react"
import { AppIcon } from "@/components/app-icon"
import { ChartSection } from "@/components/chart-section"
import { tipData, tipProps, type TipFacts } from "@/components/chart-tip"
import { FluidHoverHighlight } from "@/components/fluid-hover-highlight"
import { useFluidHover, useRegisterFluidHoverItem } from "@/hooks/use-fluid-hover"
import { needLabel, TOPICS, type FlowApp, type Need } from "@/lib/charts"
import { focusRingGroup, focusRingInset } from "@/lib/focus-ring"
import { fontWeights } from "@/lib/font-weight"
import { plural, titleCase } from "@/lib/format"
import {
  needsSankey, percent, REST, ribbonCount, ribbonPath, touches, type Ribbon, type SankeyNode, type Trace,
} from "@/lib/needs-sankey"
import { scoreLabel } from "@/lib/opportunity-score"
import { typeClass } from "@/lib/type-scale"
import type { ChartData, Finding } from "@/lib/types"
import { cn } from "@/lib/utils"

/**
 * A Sankey diagram: every app's reviews, what they're about, and the needs
 * that several apps share.
 *
 * All three columns read the same way: a name, its number of
 * reviews, and a block as tall as that number. Nothing is written in the
 * blocks, and the share of all reviews is on hover. Not percentages up front:
 * a need has 5 to 17 reviews, and "1%" would say less.
 *
 * Pointing at a block or a band lights the whole path of its reviews, through
 * all three columns, and fades the rest, as ECharts' "trajectory" does. A click
 * on a block keeps it lit, until a click on it again, beside the blocks, or
 * Escape. On a need it opens the side panel.
 */

const caption = cn(typeClass("caption"), "text-muted-foreground tabular-nums")
const body = typeClass("body")
const topicOf = (key: string) => TOPICS.find(t => t.key === key)
const topicColor = (key: string) => topicOf(key === REST ? "other" : key)?.color
/** A block's width: the w-10 of its column. */
const BLOCK = 40
const RADIUS = 6
/** A band runs this far under its blocks, so their round corners have the band
 *  behind them, not the page. The width of RADIUS. */
const UNDER = "-mx-1.5"
const fade = "transition-opacity duration-80"

function Bands({ ribbons, from, height, trace, colorBy, traceOf, onLight }: {
  ribbons: Ribbon[]
  from: SankeyNode[]
  height: number
  trace?: Trace
  /** Whose topic colors the bands: the end that is one, or neither (blue). */
  colorBy: "from" | "to" | null
  /** The path a band is on. */
  traceOf: (ribbon: Ribbon) => Trace
  onLight: (trace?: Trace) => void
}) {
  const color = (r: Ribbon) => topicColor(r.to === REST ? REST : colorBy ? r[colorBy] : "keep")
  const tip = (r: Ribbon) => {
    const a = from.find(n => n.id === r.from)
    const n = ribbonCount(r)
    return a && tipData({ stats: [[String(n), n === 1 ? "review" : "reviews"], [percent(n, a.count), `of ${a.label}`]] })
  }
  return (
    <svg aria-hidden className="block size-full" viewBox={`0 0 100 ${height}`} preserveAspectRatio="none">
      {ribbons.map(r => {
        const thin = ribbonCount(r) * r.pieces[0].unit < 2.5
        return (
          <path
            key={r.key} d={ribbonPath(r)} fill={color(r)} opacity={trace ? 0.07 : thin ? 0.45 : 0.2} className={fade}
            // A band a pixel or two thick is still easy to point at.
            {...(thin && { stroke: "transparent", strokeWidth: 6, vectorEffect: "non-scaling-stroke", pointerEvents: "all" })}
            onPointerEnter={e => { if (e.pointerType !== "touch") onLight(traceOf(r)) }} onPointerLeave={() => onLight()}
            {...tip(r)}
          />
        )
      })}
      {/* No outline: it made the bands taller than their block and drew a dark
          line where two touch. Faded as one shape per color, so a review in two
          needs, which is drawn twice, doesn't show as a darker line either. */}
      {trace && [...new Set(ribbons.map(color))].map(fill => (
        <g key={fill} fill={fill} opacity={0.55} pointerEvents="none">
          {ribbons.filter(r => color(r) === fill).map(r => <path key={r.key} d={ribbonPath(r, trace)} />)}
        </g>
      ))}
    </svg>
  )
}

/** A block's color, or the colors its bands leave it in. */
interface Part { color?: string; count: number; lit: boolean }

/** One block, its name and its count.
 *
 *  The block is drawn as SVG at the same fractions of a pixel as its bands: a
 *  <div> would snap to whole pixels and leave a sliver between the two. */
function Node({ node, stats, spoken, trace, pressed, isNew, needId, icon, labelClass, parts, onLight, onClick }: {
  node: SankeyNode
  /** Shown on hover. */
  stats: TipFacts["stats"]
  /** For screen readers: the name, the count and everything on hover. */
  spoken: string
  trace: Trace
  pressed: boolean
  isNew?: boolean
  needId?: number
  icon?: ReactNode
  labelClass: string
  parts: Part[]
  onLight: (trace?: Trace) => void
  onClick: () => void
}) {
  const clip = useId()
  const lit = parts.some(p => p.lit)
  const top = Math.floor(node.top)
  const total = parts.reduce((n, p) => n + p.count, 0)
  const rects = parts.map((part, i) => {
    const before = parts.slice(0, i).reduce((n, p) => n + p.count, 0)
    return { ...part, y: node.top - top + before / total * node.size, height: part.count / total * node.size }
  })
  const height = Math.ceil(node.top + node.size) - top
  return (
    <button
      type="button" data-need-id={needId} aria-pressed={pressed} onClick={onClick}
      {...tipProps({ name: { text: needId === undefined ? node.label : titleCase(node.label) }, stats, printed: true }, spoken)}
      onPointerEnter={e => { if (e.pointerType !== "touch") onLight(trace) }} onPointerLeave={() => onLight()}
      onFocus={e => { if (e.currentTarget.matches(":focus-visible")) onLight(trace) }} onBlur={() => onLight()}
      style={{ top, height }}
      // Only the block and the name take the pointer, not the bands around the name.
      className="group pointer-events-none absolute left-0 z-1 flex w-max cursor-pointer scroll-my-6 items-center gap-2 outline-none *:pointer-events-auto"
    >
      <span
        className={cn(
          body, "relative order-1 flex h-6 items-center gap-1.5", labelClass,
          // The button's focus ring, drawn round the name: a block can be 5px tall.
          focusRingGroup, "after:-inset-x-1 after:inset-y-0 after:rounded-sm",
        )}
      >
        {icon && <span className={cn("shrink-0", fade, !lit && "opacity-40")}>{icon}</span>}
        <span
          className={cn("truncate transition-colors duration-80", needId !== undefined && "capitalize", !lit && "text-muted-foreground")}
          // Unread is the whole name's weight, as in the Findings table.
          style={{ fontVariationSettings: isNew ? fontWeights.semibold : fontWeights.normal }}
        >
          {node.label}
        </span>
        <span className={caption}>{node.count}</span>
      </span>
      <svg aria-hidden className="block shrink-0" width={BLOCK} height={height}>
        <clipPath id={clip}>
          <rect width={BLOCK} y={node.top - top} height={node.size} rx={Math.min(RADIUS, node.size / 2)} />
        </clipPath>
        <g clipPath={`url(#${clip})`}>
          {/* The page behind a faded block, or the bands under it would show through. */}
          <rect width={BLOCK} height={height} fill="var(--surface-2)" />
          {rects.map(({ color, lit: on, y, height: h }, k) => (
            <rect key={k} width={BLOCK} y={y} height={h} fill={color} opacity={on ? 1 : 0.25} className={fade} />
          ))}
        </g>
      </svg>
    </button>
  )
}

/** The needs without their column: the tab is too narrow for a third one, or
 *  the chart couldn't be drawn. */
function NeedRows({ needs, newIds, openId, rest, onNeed }: Pick<NeedsSankeyProps, "needs" | "newIds" | "openId" | "onNeed"> & {
  rest?: SankeyNode
}) {
  const list = useRef<HTMLUListElement>(null)
  const hover = useFluidHover(list, { axis: "y" })
  return (
    <ul ref={list} {...hover.handlers} className="relative">
      {/* The open need is lit already, so it takes no hover. */}
      <FluidHoverHighlight hover={hover} hidden={hover.activeIndex !== null && needs[hover.activeIndex]?.id === openId} className="rounded-lg" />
      {needs.map((need, i) => (
        <NeedRow
          key={need.id} need={need} isNew={newIds.has(need.id)} open={need.id === openId}
          index={i} registerItem={hover.registerItem} onOpen={() => onNeed(need.id)}
        />
      ))}
      {rest && (
        <li className={cn(body, "flex min-h-9 items-center justify-between gap-3 py-1.5 text-muted-foreground")}>
          {rest.label}<span className={caption}>{rest.count}</span>
        </li>
      )}
    </ul>
  )
}

function NeedRow({ need, isNew, open, index, registerItem, onOpen }: {
  need: Need
  isNew: boolean
  open: boolean
  index: number
  registerItem: (index: number, element: HTMLElement | null) => void
  onOpen: () => void
}) {
  const ref = useRef<HTMLButtonElement>(null)
  useRegisterFluidHoverItem(registerItem, index, ref)
  return (
    <li>
      <button
        ref={ref} type="button" data-need-id={need.id} aria-pressed={open} aria-label={needLabel(need, isNew)} onClick={onOpen}
        className={cn(
          body, "relative -mx-2 flex min-h-9 w-[calc(100%+1rem)] cursor-pointer items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-left",
          focusRingInset, open && "bg-active",
        )}
      >
        <span className="min-w-0 capitalize" style={{ fontVariationSettings: isNew ? fontWeights.semibold : fontWeights.normal }}>
          {need.name}
        </span>
        <span className={caption}>{need.total}</span>
      </button>
    </li>
  )
}

interface NeedsSankeyProps {
  title: string
  needs: Need[]
  findings: Finding[]
  apps: FlowApp[]
  /** Every app's 1–3★ reviews by topic. Null when it couldn't load. */
  charts: ChartData | null
  /** The needs with new reviews since the user last looked. */
  newIds: Set<number>
  /** The need whose side panel is open. */
  openId: number | null
  onNeed: (id: number) => void
}

export function NeedsSankey({ title, needs, findings, apps, charts, newIds, openId, onNeed }: NeedsSankeyProps) {
  const [hover, setHover] = useState<Trace>()
  const [picked, setPicked] = useState<Trace>()
  const chart = useMemo(() => needsSankey({ needs, findings, charts, apps }), [needs, findings, charts, apps])
  const openAt = needs.findIndex(n => n.id === openId)
  const trace = hover ?? picked ?? (openAt < 0 ? undefined : { need: openAt })
  const openNeed = (id: number) => { setPicked(undefined); onNeed(id) }
  const rows = { needs, newIds, openId, onNeed: openNeed }

  if (!chart) return <ChartSection title={title}><NeedRows {...rows} /></ChartSection>

  const full = chart.topics.length > 0
  const lit = (ribbons: Ribbon[]) => !trace || ribbons.some(r => touches(r, trace))
  const needAt = (id: string) => id === REST ? REST : needs.findIndex(n => String(n.id) === id)
  const all = full ? "of all reviews" : "of cited reviews"
  const share = (n: SankeyNode): TipFacts["stats"] => [[percent(n.count, chart.count), all]]
  const spoken = (n: SankeyNode, ...more: string[]) =>
    [n.label, `${plural(n.count, "review")}, ${percent(n.count, chart.count)} ${all}`, ...more].filter(Boolean).join(". ")
  const pick = (part: Trace, pressed: boolean) => setPicked(pressed ? undefined : part)
  const header = cn(caption, "mb-3 border-b border-border pb-2")
  const band = { height: chart.height, trace, onLight: setHover }

  return (
    <ChartSection title={title}>
      <div className="@container">
        <div className={cn("grid", full
          ? "grid-cols-[55%_1fr] @[44rem]:grid-cols-[1fr_1fr_20rem] @[60rem]:grid-cols-[1fr_1fr_25.5rem]"
          : "grid-cols-1 @[44rem]:grid-cols-[1fr_20rem] @[60rem]:grid-cols-[1fr_25.5rem]")}
          onClick={e => { if (!(e.target as Element).closest("button")) setPicked(undefined) }}
          onKeyDown={e => { if (e.key === "Escape") setPicked(undefined) }}
        >
          <div className={cn(header, !full && "hidden @[44rem]:block")}>{plural(chart.count, full ? "review" : "cited review")}</div>
          {full && <div className={header}>Review topics</div>}
          <div className={cn(header, "hidden @[44rem]:block")}>Shared needs</div>

          <div className={cn(full ? "flex" : "hidden @[44rem]:flex")} style={{ height: chart.height }}>
            <div className="relative w-10 shrink-0">
              {chart.apps.map(node => {
                const part = { appId: node.id }
                const pressed = picked?.appId === node.id
                const out = chart.first.filter(r => r.from === node.id)
                const topics = out.map(r => `${topicOf(r.to)?.label} ${ribbonCount(r)}`).join(", ")
                return (
                  <Node
                    key={node.id} node={node} stats={share(node)} trace={part} pressed={pressed}
                    spoken={spoken(node, topics)}
                    labelClass="max-w-[calc(55cqw-3.5rem)] @[44rem]:max-w-[calc(50cqw-13.25rem)] @[60rem]:max-w-[calc(50cqw-16rem)]"
                    icon={<AppIcon appId={node.id} appName={node.label} className="size-5" decorative />}
                    parts={out.length ? out.map(r => ({
                      color: topicColor(r.to), count: ribbonCount(r), lit: lit([r]),
                    })) : [{ color: topicColor("keep"), count: node.count, lit: lit(chart.last.filter(r => r.from === node.id)) }]}
                    onLight={setHover} onClick={() => pick(part, pressed)}
                  />
                )
              })}
            </div>
            <div className={cn(UNDER, "min-w-0 flex-1")}>
              {full
                ? <Bands {...band} ribbons={chart.first} from={chart.apps} colorBy="to" traceOf={r => ({ appId: r.from, topic: r.to })} />
                : <Bands {...band} ribbons={chart.last} from={chart.apps} colorBy={null} traceOf={r => ({ appId: r.from, need: needAt(r.to) })} />}
            </div>
          </div>

          {full && (
            <div className="flex" style={{ height: chart.height }}>
              <div className="relative w-10 shrink-0">
                {chart.topics.map(node => {
                  const part = { topic: node.id }
                  const pressed = picked?.topic === node.id
                  return (
                    <Node
                      key={node.id} node={node} stats={share(node)} spoken={spoken(node)} trace={part} pressed={pressed}
                      labelClass="max-w-[calc(45cqw-3rem)] @[44rem]:max-w-[calc(50cqw-13.25rem)] @[60rem]:max-w-[calc(50cqw-16rem)]" onLight={setHover} onClick={() => pick(part, pressed)}
                      parts={[{ color: topicColor(node.id), count: node.count, lit: lit([...chart.first.filter(r => r.to === node.id), ...chart.last.filter(r => r.from === node.id)]) }]}
                    />
                  )
                })}
              </div>
              <div className={cn(UNDER, "hidden min-w-0 flex-1 @[44rem]:block")}>
                <Bands {...band} ribbons={chart.last} from={chart.topics} colorBy="from" traceOf={r => ({ topic: r.from, need: needAt(r.to) })} />
              </div>
            </div>
          )}

          <div className="relative hidden @[44rem]:block" style={{ height: chart.height }}>
            {chart.needs.map((node, i) => {
              const need = needs[i]
              const part: Trace = { need: need ? i : REST }
              const pressed = need ? need.id === openId : picked?.need === REST
              return (
                <Node
                  key={node.id} node={node} trace={part} pressed={pressed} needId={need?.id} isNew={need && newIds.has(need.id)}
                  // The block's height and its lit apps show the rest; its potential is nowhere else in the chart.
                  stats={need ? [need.score == null ? [scoreLabel(null)] : [scoreLabel(need.score), "potential"]] : [["Not shared", "across apps"]]}
                  spoken={need ? needLabel(need, newIds.has(need.id)) : spoken(node, "Not shared across apps")}
                  labelClass="max-w-[17rem] @[60rem]:max-w-[22.5rem]" onLight={setHover}
                  parts={[{ color: topicColor(need ? "keep" : REST), count: node.count, lit: lit(chart.last.filter(r => r.to === node.id)) }]}
                  onClick={() => (need ? openNeed(need.id) : pick(part, pressed))}
                />
              )
            })}
          </div>
        </div>

        <div className="mt-6 @[44rem]:hidden">
          <div className={cn(header, "mb-1")}>Shared needs</div>
          <NeedRows {...rows} rest={chart.needs.find(n => n.id === REST)} />
        </div>
      </div>
    </ChartSection>
  )
}
