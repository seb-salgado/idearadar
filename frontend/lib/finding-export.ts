/**
 * A finding as a Markdown document a PM or designer can paste into Notion,
 * Linear or Slack, or save as a file: the side panel's contents in the
 * panel's order, with every source review in full and its quotes in bold.
 *
 * Imports only other pure helpers, by relative path, so it also runs under
 * plain `node` (tests/).
 */

import type { Finding, FoundIn, OpportunitySignals, SharedSignals, SourceReview } from "./types.ts"
import type { BlockReviews } from "./charts.ts"
import { displayName, formatDay, plural, titleCase } from "./format.ts"
import { highlight } from "./highlight.ts"
import { scoreLabel } from "./opportunity-score.ts"
import { HARD_TO_FIX_LABELS, signalText } from "./signals.ts"

/** Where the export came from, for its footer. */
export interface ExportContext {
  loopName: string
  /** When it was exported. Passed in so tests get a fixed date. */
  exportedAt: Date
}

/** Escapes the characters that would turn a reviewer's words into Markdown
 *  formatting: emphasis, code, links, raw HTML, and a heading or quote at the
 *  start of a line. */
export function escapeMarkdown(text: string): string {
  return text.replace(/[\\`*_<[\]]/g, "\\$&").replace(/^(\s*)([#>])/gm, "$1\\$2")
}

function stars(rating: number | null): string {
  if (rating == null) return ""
  const n = Math.min(5, Math.max(0, Math.round(rating)))
  return "★".repeat(n) + "☆".repeat(5 - n)
}

/** One quote as the panel shows it: in quote marks, unless it already holds
 *  several quotes with their own. */
function quoted(text: string): string {
  return /["“”]/.test(text) ? escapeMarkdown(text) : `“${escapeMarkdown(text)}”`
}

/** Text with its quotes in bold. Spaces at a highlight's edges move outside
 *  the `**`, where Markdown needs them to see the bold at all. */
function bolded(text: string, quotes: string[]): { text: string; found: boolean[] } {
  const { segments, found } = highlight(text, quotes)
  const out = segments
    .map(s => {
      if (!s.mark) return escapeMarkdown(s.text)
      const [, lead, inner, trail] = s.text.match(/^(\s*)([\s\S]*?)(\s*)$/)!
      return inner ? `${lead}**${escapeMarkdown(inner)}**${trail}` : s.text
    })
    .join("")
  return { text: out, found }
}

/** A block of text as a Markdown quote, keeping the review's own paragraphs. */
function blockquote(lines: string[]): string {
  return lines.map(line => (line ? `> ${line}` : ">")).join("\n")
}

function signalsSection(signals: OpportunitySignals | SharedSignals, heading: string): string {
  const missing = (text: string) => `_${text}_`
  const items: string[] = []
  if ("user" in signals) items.push(`- **Who:** ${signals.user ? escapeMarkdown(signals.user) : missing("Not stated")}`)
  const hard = signals.hard_to_fix
  items.push(
    `- **Hard to fix:** ${
      hard ? `${HARD_TO_FIX_LABELS[hard.test] ?? hard.test}${hard.why ? `. ${escapeMarkdown(hard.why)}` : ""}` : missing("No evidence")
    }`,
  )
  const quoteRows: Array<[string, string | null, string]> = [
    ["Workaround", signals.workaround, "No evidence"],
    ["Pay or switch", signals.pay_or_switch, "No evidence"],
    ["Intensity", signals.intensity, "No evidence"],
    ["Against", signals.counter_evidence, "None found"],
  ]
  for (const [label, raw, empty] of quoteRows) {
    const text = signalText(raw)
    items.push(`- **${label}:** ${text ? quoted(text) : missing(empty)}`)
  }
  return `${heading} Evidence behind potential\n\n${items.join("\n")}`
}

function review(r: SourceReview, quotes: string[]): { text: string; found: boolean[] } {
  const meta = [stars(r.star_rating), formatDay(r.post_created_at)].filter(Boolean).join(" ")
  const head = r.title ? bolded(r.title, quotes) : { text: "", found: quotes.map(() => false) }
  const body = bolded(r.body, quotes)
  const lines = [meta]
  if (head.text) lines.push(`**${head.text.replace(/\*\*/g, "")}**`)
  lines.push("", ...body.text.split(/\n+/).flatMap((p, i) => (i ? ["", p.trim()] : [p.trim()])))
  return { text: blockquote(lines), found: head.found.map((f, i) => f || body.found[i]) }
}

/** One app's reviews with its quotes in bold, or just the quotes when it has no
 *  stored reviews. A quote found in none of the reviews is listed after them,
 *  as the panel does, so none silently disappears. */
function appReviews(app: FoundIn): string[] {
  const quotes = app.evidence_quotes
  if (!app.source_reviews.length) return quotes.map(q => blockquote([quoted(q)]))
  const reviews = app.source_reviews.map(r => review(r, quotes))
  const parts = reviews.map(r => r.text)
  const notFound = quotes.filter((_, i) => !reviews.some(r => r.found[i]))
  if (notFound.length) {
    parts.push(`Not found word for word in the reviews:\n\n${notFound.map(q => `- ${quoted(q)}`).join("\n")}`)
  }
  return parts
}

/** Every app's reviews, each app under its own heading when there are several. */
function reviewsSection(finding: Finding, h: (level: number) => string): string[] {
  const apps = finding.apps.map(app => ({ app, parts: appReviews(app) })).filter(a => a.parts.length)
  if (!apps.length) return []
  const heading = finding.review_count ? `${h(2)} Source reviews (${finding.review_count})` : `${h(2)} Evidence`
  if (finding.apps.length === 1) return [heading, ...apps[0].parts]
  return [heading, ...apps.flatMap(({ app, parts }) => [`${h(3)} ${escapeMarkdown(app.app_name)} (${app.review_count})`, ...parts])]
}

function appStoreUrl(appId: string): string {
  return `https://apps.apple.com/app/id${appId}`
}

function potential(score: number | null, rationale: string | null): string {
  const line = `**Potential:** ${scoreLabel(score)}`
  return rationale ? `${line}\n\n${escapeMarkdown(rationale)}` : line
}

/** A finding's potential. When the user rated it, the level is the user's: say so, and that
 *  the rationale is Claude's when the user's level differs from Claude's. */
function findingPotential(row: Finding): string {
  const rating = row.rating
  if (!rating) return potential(row.score, row.rationale)
  const level = rating.level === 0 ? "Not an opportunity" : scoreLabel(rating.level)
  const same = rating.level === row.claude_score
  const parts = [`**Potential:** ${level} (your level${same ? "" : `; Claude said ${scoreLabel(row.claude_score)}`})`]
  if (rating.note) parts.push(`**Your note:** ${escapeMarkdown(rating.note)}`)
  if (row.rationale) parts.push(same ? escapeMarkdown(row.rationale) : `Claude's reasoning: ${escapeMarkdown(row.rationale)}`)
  return parts.join("\n\n")
}

function footer(ctx: ExportContext): string {
  return `---\n\n_From IdeaRadar, ${escapeMarkdown(ctx.loopName)}, exported ${formatDay(ctx.exportedAt.toISOString())}_`
}

/** A heading marker `level` deep, pushed `down` levels further when the
 *  document sits inside a many-finding file under its own title. */
const heading = (level: number, down: number) => "#".repeat(level + down)

/** One finding, without the footer. */
function findingParts(finding: Finding, down: number): string[] {
  const h = (level: number) => heading(level, down)
  const links = finding.apps.map(a => `[${escapeMarkdown(a.app_name)}](${appStoreUrl(a.app_id)})`)
  const parts = [
    `${h(1)} ${escapeMarkdown(titleCase(displayName(finding.name)))}`,
    `Found in ${links.join(", ")} (${plural(finding.review_count, "review")})`,
    findingPotential(finding),
    `${h(2)} Details\n\n${escapeMarkdown(finding.description)}`,
  ]
  if (finding.signals) parts.push(signalsSection(finding.signals, h(2)))
  return [...parts, ...reviewsSection(finding, h)]
}

/** One finding, as its panel shows it. */
export function findingMarkdown(finding: Finding, ctx: ExportContext): string {
  return [...findingParts(finding, 0), footer(ctx)].join("\n\n") + "\n"
}

/** One block of a chart, as its panel shows it: the app, the topic
 *  and its reviews. */
export function chartReviewsMarkdown(
  { appId, appName, topic, reviews }: BlockReviews, ctx: ExportContext,
): string {
  return [
    `# ${escapeMarkdown(appName)}: ${escapeMarkdown(topic.name)}`,
    `[${escapeMarkdown(appName)}](${appStoreUrl(appId)}), ${plural(reviews.length, "review")}`,
    ...reviews.map(r => review(r, []).text),
    footer(ctx),
  ].join("\n\n") + "\n"
}

/** Many in one file (the table's batch Download): a title, a numbered list of
 *  what's inside, then each one a heading level down, and one footer. One file,
 *  not one per finding: a browser stops a page that downloads dozens of files. */
function collection(heading1: string, contents: string[], docs: string[][], ctx: ExportContext): string {
  const list = contents.map((line, i) => `${i + 1}. ${line}`).join("\n")
  return [`# ${escapeMarkdown(heading1)}`, list, ...docs.flat(), footer(ctx)].join("\n\n") + "\n"
}

/** The selected findings, in the order passed (the table's). */
export function findingsMarkdown(findings: Finding[], ctx: ExportContext): string {
  return collection(
    `${plural(findings.length, "finding")} from ${ctx.loopName}`,
    findings.map(f => `${escapeMarkdown(titleCase(displayName(f.name)))} (${f.apps.map(a => escapeMarkdown(a.app_name)).join(", ")}), ${scoreLabel(f.score)}`),
    findings.map(f => findingParts(f, 1)),
    ctx,
  )
}

/** A file name for a batch download: "idearadar-calorie-apps-12-findings.md". */
export function batchFilename(loopName: string, count: number, noun: string): string {
  return exportFilename(`${loopName} ${count} ${noun}`)
}

/** A file name for the download: "idearadar-a-tracker-free-of-forced-ai.md". */
export function exportFilename(name: string): string {
  const slug = name.toLowerCase().normalize("NFKD").replace(/['’]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60).replace(/-$/, "")
  return `idearadar-${slug || "finding"}.md`
}
