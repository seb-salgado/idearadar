/**
 * What the Insights tab draws, worked out from the API's data. Every topic
 * block is a list of reviews, so its size and what a click opens can't disagree.
 * Pure, so it also runs under plain `node` (tests/).
 */
import type { ChartApp, Finding, SourceReview, TopicKey } from "./types.ts"
import { displayName, plural } from "./format.ts"
import { scoreLabel } from "./opportunity-score.ts"
import { shortAppName } from "./search.ts"

/** The topics in stacking order, from the bottom. The order was checked with
 *  the colors (--topic-* in app/colors.css), so it isn't by size. */
export const TOPICS: ReadonlyArray<{ key: TopicKey; label: string; color: string }> = [
  { key: "keep", label: "Unmet needs", color: "var(--topic-keep)" },
  { key: "bug", label: "Bugs", color: "var(--topic-bug)" },
  { key: "pricing", label: "Pricing", color: "var(--topic-pricing)" },
  { key: "support", label: "Support", color: "var(--topic-support)" },
  { key: "other", label: "Other", color: "var(--topic-other)" },
]

/** A block of the topics chart somebody can click: one topic of one app. */
export interface ChartBlock { appId: string; topic: TopicKey }

export const blockKey = (block: ChartBlock): string => `${block.appId}:${block.topic}`

/** What the Insights tab's side panel shows. One value, so only one can be open. */
export type OpenInsight = { kind: "need"; id: number } | { kind: "topic"; block: ChartBlock }

/** What the side panel shows for a block: whose reviews, about what, and the
 *  reviews themselves. */
export interface BlockReviews {
  appId: string
  appName: string
  topic: { name: string; color: string }
  reviews: SourceReview[]
}

/** The reviews behind a block. Null once a run has left nothing there. */
export function blockReviews(block: ChartBlock, apps: ChartApp[]): BlockReviews | null {
  const app = apps.find(a => a.app_id === block.appId)
  const topic = TOPICS.find(t => t.key === block.topic)
  if (!app || !topic || !app.topics[topic.key].length) return null
  return {
    appId: app.app_id,
    appName: shortAppName(app.app_name),
    topic: { name: topic.label, color: topic.color },
    reviews: app.topics[topic.key],
  }
}

// ── Unmet needs across apps ─────────────────────────────────────────────────

export interface NeedApp { appId: string; appName: string; count: number }

/** A finding seen in more than one app, as the tab draws it. Its counts are the
 *  finding's own, the ones its side panel gives. */
export interface Need {
  id: number
  name: string
  score: number | null
  total: number
  /** Most reviews first. */
  apps: NeedApp[]
}

/** The findings seen in 2+ apps, strongest first: potential, then how many apps, then reviews.
 *  Not by reviews alone, which put a Low need on top of the Very High ones. */
export function sharedNeeds(findings: Finding[]): Need[] {
  return findings
    .filter(f => f.apps.length > 1)
    .map(o => ({
      id: o.id,
      name: displayName(o.name),
      score: o.score,
      total: o.review_count,
      apps: o.apps.map(a => ({ appId: a.app_id, appName: shortAppName(a.app_name), count: a.review_count })),
    }))
    .sort((a, b) => (b.score ?? 0) - (a.score ?? 0) || b.apps.length - a.apps.length || b.total - a.total)
}

export interface FlowApp { appId: string; appName: string }

/** The apps with a shared need, in the topics chart's order (`order`); the rest
 *  follow, most reviews first. */
export function flowApps(needs: Need[], order: string[]): FlowApp[] {
  const apps = new Map<string, NeedApp>()
  for (const app of needs.flatMap(n => n.apps)) {
    apps.set(app.appId, { ...app, count: app.count + (apps.get(app.appId)?.count ?? 0) })
  }
  const place = (id: string) => (order.includes(id) ? order.indexOf(id) : order.length)
  return [...apps.values()]
    .sort((a, b) => place(a.appId) - place(b.appId) || b.count - a.count)
    .map(({ appId, appName }) => ({ appId, appName }))
}

/** A need in words, for screen readers: what the flow shows by place
 *  and thickness. */
export function needLabel(need: Need, isNew: boolean): string {
  const apps = need.apps.map(a => `${a.appName} ${a.count}`).join(", ")
  return [
    need.name,
    `${scoreLabel(need.score)} potential`,
    `${plural(need.total, "review")} in ${plural(need.apps.length, "app")}: ${apps}`,
    ...(isNew ? ["New reviews since you last looked"] : []),
  ].join(". ")
}

/** Gridlines from 0 to just past `max`, at most six, on round whole numbers. */
export function axisTicks(max: number): number[] {
  const power = 10 ** Math.floor(Math.log10(Math.max(max, 1)))
  const step = [0.5, 1, 2, 2.5, 5].map(n => n * power).find(n => Number.isInteger(n) && max / n <= 5) ?? Math.ceil(max / 4)
  return Array.from({ length: Math.ceil(max / step) + 1 }, (_, i) => i * step)
}
