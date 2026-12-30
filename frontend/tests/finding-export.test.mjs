import { test } from "node:test"
import assert from "node:assert/strict"
import {
  batchFilename, chartReviewsMarkdown, escapeMarkdown, exportFilename, findingMarkdown, findingsMarkdown,
} from "../lib/finding-export.ts"
import { markdownToHtml } from "../lib/markdown-html.ts"

const ctx = { loopName: "Calorie apps", exportedAt: new Date("2026-10-26T12:00:00") }

const review = (source_id, body, extra = {}) => ({
  source_id, star_rating: 2, title: null, body, post_created_at: "2026-09-21T12:00:00", ...extra,
})

const app = (extra = {}) => ({
  app_id: "111", app_name: "BitePal", icon_url: null, review_count: 1,
  evidence_quotes: ["stop forcing ai"], source_reviews: [review("r1", "Please stop forcing AI on me.")], ...extra,
})
const CAL = { app_id: "222", app_name: "Cal AI" }

const finding = (extra = {}) => ({
  id: 10, name: "people who hate forced ai", description: "They want manual logging.",
  score: 4, claude_score: 4, rating: null, rationale: "Strong pull.", signals: null,
  apps: [app()], review_count: 1, updated_at: null, is_new: false, ...extra,
})

test("a finding's export has the title, app, score, details, reviews and footer, in that order", () => {
  const md = findingMarkdown(finding(), ctx)
  const order = ["# People Who Hate Forced AI", "Found in [BitePal](https://apps.apple.com/app/id111) (1 review)",
    "**Potential:** High", "Strong pull.", "## Details", "## Source reviews (1)",
    "_From IdeaRadar, Calorie apps, exported Oct 26, 2026_"]
  let at = -1
  for (const piece of order) {
    const next = md.indexOf(piece)
    assert.ok(next > at, `"${piece}" should come after the piece before it`)
    at = next
  }
  assert.doesNotMatch(md, /### BitePal/, "one app needs no heading of its own")
  assert.match(findingMarkdown(finding({ name: "weight-loss free logging" }), ctx), /# Weight-Loss Free Logging/,
    "each side of a hyphen is capitalized, as in the panel")
})

test("a finding in several apps has each app's reviews under its own heading, in the finding's order", () => {
  const both = finding({ review_count: 3, apps: [
    app({ ...CAL, review_count: 2, evidence_quotes: [], source_reviews: [review("c1", "One."), review("c2", "Two.")] }), app(),
  ] })
  const md = findingMarkdown(both, ctx)
  assert.match(md, /Found in \[Cal AI\]\(\S+\), \[BitePal\]\(\S+\) \(3 reviews\)/)
  assert.match(md, /## Source reviews \(3\)\n\n### Cal AI \(2\)\n/)
  assert.ok(md.indexOf("Two.") < md.indexOf("### BitePal (1)"))
})

test("a review is quoted with its stars and date, and the quote inside it is bold", () => {
  const md = findingMarkdown(finding(), ctx)
  assert.match(md, /> ★★☆☆☆ Sep 21, 2026\n>\n> Please \*\*stop forcing AI\*\* on me\./)
})

test("a chart block's export has its app, topic, every review and the footer", () => {
  const block = {
    appId: "111", appName: "BitePal", topic: { name: "Pricing", color: "" },
    reviews: [review("r1", "Too much.", { title: "Pricey" }), review("r2", "Hidden fee.")],
  }
  assert.equal(chartReviewsMarkdown(block, ctx), [
    "# BitePal: Pricing", "[BitePal](https://apps.apple.com/app/id111), 2 reviews",
    "> ★★☆☆☆ Sep 21, 2026\n> **Pricey**\n>\n> Too much.", "> ★★☆☆☆ Sep 21, 2026\n>\n> Hidden fee.",
    "---", "_From IdeaRadar, Calorie apps, exported Oct 26, 2026_",
  ].join("\n\n") + "\n")
})

test("a quote found in no review is still listed", () => {
  const md = findingMarkdown(finding({ apps: [app({ evidence_quotes: ["stop forcing ai", "never said this"] })] }), ctx)
  assert.match(md, /Not found word for word in the reviews:\n\n- “never said this”/)
})

test("with no stored reviews the quotes are the evidence", () => {
  const md = findingMarkdown(finding({ review_count: 0, apps: [app({ source_reviews: [], review_count: 0 })] }), ctx)
  assert.match(md, /## Evidence\n\n> “stop forcing ai”/)
  assert.doesNotMatch(md, /Source reviews/)
})

test("a review's own paragraphs stay apart inside the quote", () => {
  const md = findingMarkdown(finding({ apps: [app({ source_reviews: [review("r1", "First line.\n\nSecond line.")] })] }), ctx)
  assert.match(md, /> First line\.\n>\n> Second line\./)
})

test("signals with no evidence still get their line", () => {
  const signals = { user: null, hard_to_fix: { test: "business_model", why: "Ads pay for it" },
    workaround: '"I use a notebook" [2]', pay_or_switch: null, intensity: null, counter_evidence: null }
  const md = findingMarkdown(finding({ signals }), ctx)
  assert.match(md, /- \*\*Who:\*\* _Not stated_/)
  assert.match(md, /- \*\*Hard to fix:\*\* Business model\. Ads pay for it/)
  assert.match(md, /- \*\*Workaround:\*\* “I use a notebook”/)
  assert.match(md, /- \*\*Against:\*\* _None found_/)
})

test("a reviewer's markdown characters are escaped", () => {
  assert.equal(escapeMarkdown("5*5 = _25_ <b>"), "5\\*5 = \\_25\\_ \\<b>")
  assert.equal(escapeMarkdown("# not a heading\n> not a quote"), "\\# not a heading\n\\> not a quote")
  assert.equal(escapeMarkdown("[tap](https://x.co)"), "\\[tap\\](https://x.co)", "a review can't add a link")
})

test("many findings download as one file: a contents list, then each finding a level down", () => {
  const rows = [finding(), finding({ id: 20, apps: [app(CAL), app()], name: "manual loggers", score: 2 })]
  const md = findingsMarkdown(rows, ctx)
  assert.ok(md.startsWith("# 2 findings from Calorie apps\n\n1. People Who Hate Forced AI (BitePal), High\n2. Manual Loggers (Cal AI, BitePal), Low\n"))
  assert.ok(md.indexOf("## People Who Hate Forced AI") < md.indexOf("## Manual Loggers"), "the table's order")
  assert.match(md, /### Source reviews \(1\)/, "a finding's sections sit under its own heading")
  assert.equal(md.match(/_From IdeaRadar/g).length, 1, "one footer, at the end")
  assert.doesNotMatch(md, /^# People/m)
})

test("a many-finding file is named for the loop and the count", () => {
  assert.equal(batchFilename("Calorie apps", 12, "findings"), "idearadar-calorie-apps-12-findings.md")
})

test("the file name is a short slug of the finding's name", () => {
  assert.equal(exportFilename("A tracker free of forced AI!"), "idearadar-a-tracker-free-of-forced-ai.md")
  assert.equal(exportFilename("Calorie goals that don't feed obsession"), "idearadar-calorie-goals-that-dont-feed-obsession.md")
  assert.equal(exportFilename("???"), "idearadar-finding.md")
})

test("a row the user rated says the level is the user's, with Claude's and the user's note", () => {
  const rating = { verdict: "disagree", level: 2, claude_score: 4, note: "Thin *evidence*", created_at: "", updated_at: "" }
  const md = findingMarkdown(finding({ score: 2, claude_score: 4, rating }), ctx)
  assert.match(md, /\*\*Potential:\*\* Low \(your level; Claude said High\)/)
  assert.match(md, /\*\*Your note:\*\* Thin \\\*evidence\\\*/)
  assert.match(md, /Claude's reasoning: Strong pull\./)
})

test("an agreed row's export says so, and a hidden one reads Not an opportunity", () => {
  const agreed = { verdict: "agree", level: 4, claude_score: 4, note: null, created_at: "", updated_at: "" }
  const md = findingMarkdown(finding({ claude_score: 4, rating: agreed }), ctx)
  assert.match(md, /\*\*Potential:\*\* High \(your level\)\n\nStrong pull\./)
  const hidden = { ...agreed, verdict: "disagree", level: 0 }
  assert.match(findingMarkdown(finding({ score: 0, claude_score: 4, rating: hidden }), ctx), /Not an opportunity \(your level; Claude said High\)/)
})

test("the HTML copy has the same document as the Markdown, formatted", () => {
  const signals = { user: null, hard_to_fix: null, workaround: '"I use a notebook" [2]', pay_or_switch: null, intensity: null, counter_evidence: null }
  const html = markdownToHtml(findingMarkdown(finding({
    signals, apps: [app({ source_reviews: [review("r1", "Please stop forcing AI on me.\n\nThanks.", { title: "Enough" })] })],
  }), ctx))
  for (const piece of [
    "<h1>People Who Hate Forced AI</h1>",
    '<p>Found in <a href="https://apps.apple.com/app/id111">BitePal</a> (1 review)</p>',
    "<p><strong>Potential:</strong> High</p>",
    "<h2>Details</h2>",
    "<ul><li><strong>Who:</strong> <em>Not stated</em></li>",
    "<li><strong>Workaround:</strong> “I use a notebook”</li>",
    "<blockquote><p>★★☆☆☆ Sep 21, 2026<br><strong>Enough</strong></p><p>Please <strong>stop forcing AI</strong> on me.</p><p>Thanks.</p></blockquote>",
    "<hr>\n<p><em>From IdeaRadar, Calorie apps, exported Oct 26, 2026</em></p>",
  ]) assert.ok(html.includes(piece), `missing: ${piece}\n${html}`)
})

test("the HTML copy of many findings numbers its contents", () => {
  const html = markdownToHtml(findingsMarkdown([finding(), finding({ id: 20, name: "manual loggers" })], ctx))
  assert.match(html, /<ol><li>People Who Hate Forced AI \(BitePal\), High<\/li><li>Manual Loggers/)
})

test("nothing in a review can become a tag, a link or formatting in the HTML copy", () => {
  const nasty = [
    "<img src=x onerror=alert(1)>", "<script>alert(1)</script>", "a **bold** _it_ `code` \\ 5*5*5 a_b_c",
    "[tap](javascript:alert(1))", "[tap](https://evil.example)", '"><b>&lt;i&gt;', "# heading", "> quote", "- item", "1. item", "---",
    "**", "\\", "\\*\\<b>", "[", "](https://evil.example)",
  ]
  const escape = t => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;")
  for (const text of nasty) {
    const html = markdownToHtml(findingMarkdown(finding({
      name: text, description: "Fine.", rationale: null,
      apps: [app({ app_name: text, evidence_quotes: [], source_reviews: [review("r1", text, { title: text })] })],
    }), ctx))
    assert.ok(html.includes(`<strong>${escape(text)}</strong></p><p>${escape(text)}</p></blockquote>`), `${text}\n${html}`)
    assert.ok(html.includes(`<a href="https://apps.apple.com/app/id111">${escape(text)}</a>`), `${text}\n${html}`)
    const tags = html.match(/<[^>]*>/g).filter(t => !/^<\/?(h1|h2|p|strong|em|blockquote|hr|br|a)>$/.test(t))
    assert.deepEqual(tags, ['<a href="https://apps.apple.com/app/id111">'], text)
  }
})

test("a link that isn't https stays text", () => {
  assert.equal(markdownToHtml("[x](javascript:alert)"), "<p>[x](javascript:alert)</p>")
})
