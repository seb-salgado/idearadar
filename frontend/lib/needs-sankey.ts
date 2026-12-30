/**
 * Where everything in the "Unmet needs across apps" Sankey stands. Pure, and
 * worked out review by review: the topics count a review once, but a need can
 * cite one that counts under Bugs, and two needs can cite the same one, so
 * totals can't be subtracted from each other. A band is only ever the reviews
 * that really run along it.
 */
import type { ChartData, Finding, TopicKey } from "./types.ts"
import { TOPICS, type FlowApp, type Need } from "./charts.ts"
import { shortAppName } from "./search.ts"

interface Review {
  id: string
  appId: string
  /** Null without the topics: the chart then goes from the apps to the needs. */
  topic: TopicKey | null
  /** The shared needs that cite it, as places in the list of needs. */
  needs: number[]
}

/** The block for unmet needs found in one app only. */
export const REST = "none"

export interface SankeyNode {
  id: string
  label: string
  count: number
  top: number
  size: number
}
/** Reviews running from one block to another. `pieces` are side by side at both ends. */
export interface Ribbon { key: string; from: string; to: string; pieces: Piece[] }
interface Piece { y: number; unit: number; toY: number; reviews: Review[] }

/** What's pointed at or open. A review is on the path when it fits every part. */
export interface Trace { appId?: string; topic?: string; need?: number | typeof REST }

/** Whether any of a ribbon's reviews are on the path. */
export const touches = (ribbon: Ribbon, trace: Trace) => ribbon.pieces.some(p => p.reviews.some(r => onTrace(trace, r)))

function onTrace(trace: Trace, r: Review): boolean {
  return (trace.appId === undefined || r.appId === trace.appId)
    && (trace.topic === undefined || r.topic === trace.topic)
    && (trace.need === undefined || (trace.need === REST ? isRest(r) : r.needs.includes(trace.need)))
}

const isRest = (r: Review) => r.topic === "keep" && !r.needs.length

/** Each need's reviews by id, from the findings the needs were made of. Null
 *  when the two don't agree. */
function citations(needs: Need[], findings: Finding[]): Map<string, Review> | null {
  const cited = new Map<string, Review>()
  const totals = needs.map(() => 0)
  for (const finding of findings) {
    const at = needs.findIndex(n => n.id === finding.id)
    if (at < 0) continue
    for (const { app_id, source_reviews } of finding.apps) {
      for (const { source_id } of source_reviews) {
        const review = cited.get(source_id) ?? { id: source_id, appId: app_id, topic: null, needs: [] }
        cited.set(source_id, review)
        if (review.needs.includes(at)) continue
        review.needs.push(at)
        totals[at]++
      }
    }
  }
  for (const r of cited.values()) r.needs.sort((a, b) => a - b)
  return needs.every((n, i) => n.total === totals[i]) ? cited : null
}

// ── Sizes, in px ────────────────────────────────────────────────────────────

/** The least room a block gets: its name is beside it, and the names of two
 *  small blocks mustn't touch. */
const LINE = 24
const GAP = 14
/** The most the gap grows to, so a short column doesn't scatter down the chart. */
const MAX_GAP = 48
/** Any smaller and a block doesn't show. */
const MIN_BLOCK = 3
/** The height the blocks are sized to fill. Few reviews don't fill it, and the
 *  chart is then shorter. */
const FILL_HEIGHT = 600
/** The most pixels a review gets. */
const MAX_UNIT = 6

export interface Sankey {
  height: number
  /** How many reviews the first column holds. */
  count: number
  apps: SankeyNode[]
  /** Empty without the topics. */
  topics: SankeyNode[]
  /** The shared needs in order, then the rest of the unmet needs, if any. */
  needs: SankeyNode[]
  /** Pixels per review, the same for every band. */
  unit: number
  first: Ribbon[]
  last: Ribbon[]
}

const sum = (ns: number[]) => ns.reduce((a, b) => a + b, 0)

/** The chart, or null when the findings and the needs don't agree. */
export function needsSankey({ needs, findings, charts, apps: flowApps }: {
  needs: Need[]
  findings: Finding[]
  /** Every app's 1–3★ reviews by topic. Null when it couldn't load. */
  charts: ChartData | null
  apps: FlowApp[]
}): Sankey | null {
  const cited = citations(needs, findings)
  if (!cited) return null
  const byTopic = charts?.apps.length ? charts.apps : null
  const reviews: Review[] = byTopic
    ? byTopic.flatMap(app => TOPICS.flatMap(({ key }) => app.topics[key].map(r => ({
      id: r.source_id, appId: app.app_id, topic: key, needs: cited.get(r.source_id)?.needs ?? [],
    }))))
    : [...cited.values()]

  const groups = (list: Array<{ id: string; label: string }>, of: (r: Review) => string | null) =>
    list.map(n => ({ ...n, reviews: reviews.filter(r => of(r) === n.id) })).filter(g => g.reviews.length)
  const apps = groups(
    byTopic
      ? byTopic.map(a => ({ id: a.app_id, label: shortAppName(a.app_name) }))
      : flowApps.map(a => ({ id: a.appId, label: a.appName })),
    r => r.appId,
  )
  const topics = byTopic ? groups(TOPICS.map(t => ({ id: t.key, label: t.label })), r => r.topic) : []
  const rest = reviews.filter(isRest)
  // A need's own total, the one its side panel gives: a review it cites can be
  // missing from the topics, and that part of its block has no band.
  const targets = [
    ...needs.map(n => ({ id: String(n.id), label: n.name, count: n.total })),
    ...(rest.length ? [{ id: REST, label: "Other unmet needs", count: rest.length }] : []),
  ]

  // ── Columns ──
  type Item = { id: string; label: string; count: number }
  const counted = (list: Array<Omit<Item, "count"> & { reviews: Review[] }>): Item[] =>
    list.map(({ id, label, reviews: rs }) => ({ id, label, count: rs.length }))
  const columns = [counted(apps), counted(topics), targets]
  const sizeOf = (item: Item, px: number) => Math.max(MIN_BLOCK, item.count * px)
  const rowOf = (size: number) => Math.max(LINE, size)
  const heightOf = (list: Item[], px: number) => sum(list.map(i => rowOf(sizeOf(i, px)) + GAP)) - GAP
  const room = Math.ceil(Math.max(FILL_HEIGHT, ...columns.map(list => heightOf(list, 0) + 40)))
  let unit = 0, upper = MAX_UNIT
  for (let i = 0; i < 24; i++) {
    const mid = (unit + upper) / 2
    if (columns.every(list => heightOf(list, mid) <= room)) unit = mid
    else upper = mid
  }
  /** Top to bottom, with the height to spare shared out between the blocks. */
  const column = (list: Item[]): SankeyNode[] => {
    const spare = (room - heightOf(list, unit)) / Math.max(1, list.length - 1)
    const gap = Math.min(MAX_GAP, GAP + spare)
    let y = 0
    return list.map(item => {
      const size = sizeOf(item, unit)
      const row = rowOf(size)
      const node = { ...item, top: y + (row - size) / 2, size }
      y += row + gap
      return node
    })
  }
  const [appNodes, topicNodes, needNodes] = columns.map(column)
  // Where the lowest block or name ends, not the room there was: with few
  // reviews, both the blocks and the gaps stop growing before they fill it.
  const height = Math.ceil(Math.max(...[...appNodes, ...topicNodes, ...needNodes]
    .map(n => n.top + (n.size + rowOf(n.size)) / 2)))
  /** Where a block's bands start: centered on one drawn taller than they are. */
  const inset = (node: SankeyNode) => node.top + (node.size - node.count * unit) / 2

  // ── Bands ──
  const appAt = (r: Review) => apps.findIndex(a => a.id === r.appId)
  const LAST = needs.length
  /** Reviews of one need together, and those it shares with the next at its end. */
  const byNeed = (a: Review, b: Review) =>
    (a.needs[0] ?? LAST) - (b.needs[0] ?? LAST) || (a.needs[1] ?? -1) - (b.needs[1] ?? -1) || appAt(a) - appAt(b)

  const first: Ribbon[] = []
  const into = topics.map(() => 0)
  apps.forEach((app, i) => {
    let out = 0
    topics.forEach((topic, j) => {
      const rs = app.reviews.filter(r => r.topic === topic.id).sort(byNeed)
      if (!rs.length) return
      first.push({
        key: `${app.id}:${topic.id}`, from: app.id, to: topic.id,
        pieces: [{ y: inset(appNodes[i]) + out * unit, unit, toY: inset(topicNodes[j]) + into[j] * unit, reviews: rs }],
      })
      out += rs.length
      into[j] += rs.length
    })
  })

  const last: Ribbon[] = []
  const sources = (byTopic ? topics : apps).map((g, i) => ({
    id: g.id, top: inset((byTopic ? topicNodes : appNodes)[i]), reviews: [...g.reviews].sort(byNeed),
  }))
  needNodes.forEach((node, i) => {
    const takes = (r: Review) => node.id === REST ? isRest(r) : r.needs.includes(i)
    let done = 0
    for (const s of sources) {
      const pieces: Piece[] = []
      s.reviews.forEach((r, slot) => {
        if (!takes(r)) return
        const piece = pieces[pieces.length - 1]
        if (piece && slot > 0 && s.reviews[slot - 1] === piece.reviews[piece.reviews.length - 1]) piece.reviews.push(r)
        else pieces.push({ y: s.top + slot * unit, unit, toY: inset(node) + done * unit, reviews: [r] })
        done++
      })
      if (pieces.length) last.push({ key: `${s.id}:${node.id}`, from: s.id, to: node.id, pieces })
    }
  })

  return { height, count: reviews.length, apps: appNodes, topics: topicNodes, needs: needNodes, unit, first, last }
}

/** A ribbon's outline, or only its traced reviews. x runs 0 to 100, y is px. */
export function ribbonPath(ribbon: Ribbon, trace?: Trace): string {
  const r = (n: number) => Math.round(n * 100) / 100
  const shape = (p: Piece, at: number, n: number) => {
    const [a, b] = [p.y + at * p.unit, p.toY + at * p.unit]
    const [c, d] = [a + n * p.unit, b + n * p.unit]
    return `M0 ${r(a)}C50 ${r(a)} 50 ${r(b)} 100 ${r(b)}V${r(d)}C50 ${r(d)} 50 ${r(c)} 0 ${r(c)}Z`
  }
  return ribbon.pieces.map(p => {
    if (!trace) return shape(p, 0, p.reviews.length)
    let path = ""
    for (let i = 0; i < p.reviews.length; i++) {
      if (!onTrace(trace, p.reviews[i])) continue
      const start = i
      while (i + 1 < p.reviews.length && onTrace(trace, p.reviews[i + 1])) i++
      path += shape(p, start, i + 1 - start)
    }
    return path
  }).join("")
}

export const ribbonCount = (ribbon: Ribbon) => sum(ribbon.pieces.map(p => p.reviews.length))

/** A share in whole percent. A few reviews out of hundreds aren't 0%. */
export const percent = (n: number, total: number) =>
  n > 0 && n / total < 0.005 ? "Under 1%" : `${Math.round(n / total * 100)}%`
