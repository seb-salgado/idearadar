import { test } from "node:test"
import assert from "node:assert/strict"
import { needsSankey, percent, ribbonCount, ribbonPath, touches } from "../lib/needs-sankey.ts"

const review = source_id => ({ source_id })
const apps = [{ appId: "a", appName: "A" }, { appId: "b", appName: "B" }]
const needs = [1, 2].map(id => ({
  id, name: "A shared need", score: 3, total: 2, apps: apps.map(app => ({ ...app, count: 1 })),
}))
const inApp = (app_id, ...ids) => ({ app_id, source_reviews: ids.map(review) })
const findings = [
  { id: 1, apps: [inApp("a", "shared", "shared"), inApp("b", "bug")] },
  { id: 2, apps: [inApp("a", "shared"), inApp("b", "missing")] },
  // In one app, so not a shared need: its review goes to Other unmet needs.
  { id: 3, apps: [inApp("a", "uncited")] },
]
const topics = (keep = [], bug = []) => ({ keep: keep.map(review), bug: bug.map(review), pricing: [], support: [], other: [] })
const charts = { apps: [
  { app_id: "a", app_name: "A", topics: topics(["shared", "uncited"]) },
  { app_id: "b", app_name: "B", topics: topics([], ["bug"]) },
] }

test("a review counts once at its app and follows every need that cites it, even under Bugs", () => {
  const chart = needsSankey({ needs, findings, charts, apps })
  assert.equal(chart.count, 3)
  assert.deepEqual(chart.needs.map(n => [n.id, n.label, n.count]), [
    ["1", "A shared need", 2], ["2", "A shared need", 2], ["none", "Other unmet needs", 1],
  ])
  assert.deepEqual(chart.last.map(r => [r.from, r.to, ribbonCount(r)]), [
    ["keep", "1", 1], ["bug", "1", 1], ["keep", "2", 1], ["keep", "none", 1],
  ])
  const bug = chart.first.find(r => r.to === "bug")
  assert.equal(ribbonPath(bug, { need: 1 }), "")
  assert.equal(ribbonPath(bug, { need: 0 }), ribbonPath(bug))
  assert.deepEqual(chart.last.filter(r => touches(r, { appId: "b", topic: "bug" })).map(r => r.to), ["1"],
    "a flow's path goes on to the needs its own reviews are in")
})

test("it goes from the apps to the needs without the topics, and isn't drawn when the findings disagree", () => {
  const chart = needsSankey({ needs, findings, charts: null, apps })
  assert.equal(chart.count, 3)
  assert.equal(chart.topics.length, 0)
  assert.equal(chart.last.reduce((sum, r) => sum + ribbonCount(r), 0), 4)
  assert.equal(needsSankey({ needs, findings: findings.slice(1), charts, apps }), null)
})

test("with 1 to 15 needs and 2 to 8 apps, every block and band fits, all at one scale", () => {
  for (const n of [1, 15]) for (const m of [2, 8]) {
    const list = Array.from({ length: m }, (_, a) => ({ appId: String(a), appName: `App ${a}` }))
    const cited = (need, a) => Array.from({ length: a + 1 }, (_, i) => `${need}-${a}-${i}`)
    const items = Array.from({ length: n }, (_, id) => ({ id, name: "need", total: m * (m + 1) / 2 }))
    const found = items.map(({ id }) => ({ id, apps: list.map((_, a) => inApp(String(a), ...cited(id, a))) }))
    const data = { apps: list.map((app, a) => ({
      app_id: app.appId, app_name: app.appName, topics: topics(items.flatMap(({ id }) => cited(id, a)), [`bug-${a}`]),
    })) }
    const chart = needsSankey({ needs: items, findings: found, charts: data, apps: list })
    for (const column of [chart.apps, chart.topics, chart.needs]) {
      let end = 0, last = -Infinity
      for (const node of column) {
        assert.ok(node.top >= end - 0.01, "blocks don't overlap")
        const center = node.top + node.size / 2
        assert.ok(center >= last + 24, "names beside small blocks don't touch")
        last = center
        assert.ok(node.size >= node.count * chart.unit - 0.01)
        end = node.top + node.size
      }
      assert.ok(end <= chart.height + 0.1, `${end} of ${chart.height}`)
    }
    assert.equal(chart.last.length, n)
    for (const r of [...chart.first, ...chart.last]) {
      assert.ok(r.pieces.every(p => p.unit === chart.unit))
      // Only the heights: x runs to 100, which a small chart is shorter than.
      const y = [...ribbonPath(r).matchAll(/M0 (\S+?)C50 (\S+) 50 (\S+) 100 (\S+?)V(\S+?)C50 (\S+) 50 (\S+) 0 (\S+?)Z/g)]
        .flatMap(m => m.slice(1).map(Number))
      assert.equal(y.length, r.pieces.length * 8)
      assert.ok(y.every(v => v >= 0 && v <= chart.height + 0.1))
    }
  }
})

test("the chart ends where its lowest block or name does, however few the reviews", () => {
  for (const keep of [2, 14, 40, 400]) {
    const ids = Array.from({ length: keep }, (_, i) => `keep-${i}`)
    const found = [{ id: 1, apps: [inApp("a", ids[0]), inApp("b", "b-0")] }]
    const data = { apps: [
      { app_id: "a", app_name: "A", topics: topics(ids, ["bug"]) },
      { app_id: "b", app_name: "B", topics: topics(["b-0"]) },
    ] }
    const chart = needsSankey({ needs: needs.slice(0, 1), findings: found, charts: data, apps })
    const end = Math.max(...[...chart.apps, ...chart.topics, ...chart.needs]
      .map(n => n.top + n.size / 2 + Math.max(24, n.size) / 2))
    assert.ok(chart.height >= end - 0.01 && chart.height < end + 1, `${keep} reviews: ${end} of ${chart.height}`)
  }
})

test("a share is in whole percent, and a few reviews are never 0%", () => {
  assert.deepEqual([percent(48, 105), percent(1, 300), percent(0, 300), percent(3, 3)], ["46%", "Under 1%", "0%", "100%"])
})
