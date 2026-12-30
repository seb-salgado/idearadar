import { test } from "node:test"
import assert from "node:assert/strict"
import {
  axisTicks, blockKey, blockReviews, flowApps, needLabel, sharedNeeds, TOPICS,
} from "../lib/charts.ts"

const review = (source_id, post_created_at = "2026-10-01") => ({ source_id, post_created_at, star_rating: 1, title: null, body: "b" })
const ids = list => list.map(x => x.source_id ?? x.appId ?? x.id)

const CAL = ["1", "Cal AI - Calorie Tracker"]
const NET = ["2", "Calorie Counter - MyNetDiary"]
const CRONO = ["3", "Cronometer: Calorie Counter"]
/** A finding from [app, reviews] pairs. */
const shared = (id, score, ...apps) => ({
  id, score, name: `need ${id}`, description: "d",
  review_count: apps.reduce((n, [, count]) => n + count, 0),
  apps: apps.map(([[app_id, app_name], review_count]) => ({ app_id, app_name, review_count })),
})

test("needs go by potential, then apps, then reviews, unscored last", () => {
  const needs = sharedNeeds([
    shared(1, null, [CAL, 30], [NET, 30]),
    shared(2, 2, [CAL, 10], [NET, 4], [CRONO, 3]),
    shared(3, 5, [CAL, 1], [NET, 1]),
    shared(4, 5, [CAL, 1], [NET, 1], [CRONO, 1]),
    shared(5, 5, [CAL, 4], [NET, 4]),
  ])
  assert.deepEqual(ids(needs), [4, 5, 3, 2, 1])
})

test("a finding in one app isn't a shared need", () => {
  assert.deepEqual(ids(sharedNeeds([shared(1, 5, [CAL, 30]), shared(2, 1, [CAL, 1], [NET, 1])])), [2])
})

test("a need has its finding's own counts and short app names", () => {
  const [need] = sharedNeeds([{ ...shared(1, 3, [CAL, 2], [NET, 1]), name: "a tracker free of forced ai" }])
  assert.deepEqual([need.name, need.total], ["a tracker free of forced AI", 3])
  assert.deepEqual(need.apps, [{ appId: "1", appName: "Cal AI", count: 2 }, { appId: "2", appName: "MyNetDiary", count: 1 }])
})

test("the flow has only the apps with a shared need, starting from the topics chart's order", () => {
  const needs = sharedNeeds([shared(1, 3, [CAL, 2], [NET, 1]), shared(2, 1, [CRONO, 9], [CAL, 1])])
  assert.deepEqual(ids(flowApps(needs, ["2", "8", "1", "3"])), ["2", "1", "3"])
  assert.deepEqual(ids(flowApps(needs, ["2"])), ["2", "3", "1"], "apps the chart doesn't have go last, most reviews first")
  assert.deepEqual(flowApps([], ["1"]), [])
})

test("a need says its potential, its apps and their counts in words", () => {
  const [need] = sharedNeeds([shared(1, 5, [CAL, 2], [NET, 1])])
  assert.equal(needLabel(need, false), "need 1. Very High potential. 3 reviews in 2 apps: Cal AI 2, MyNetDiary 1")
  assert.match(needLabel(need, true), /New reviews since you last looked$/)
})

const app = {
  app_id: "2", app_name: NET[1], review_count: 3,
  topics: { keep: [review("k", "2026-09-01")], bug: [], pricing: [review("p2", "2026-10-02"), review("p1", "2026-08-01")], support: [], other: [] },
}

test("a block opens exactly its own reviews", () => {
  const pricing = blockReviews({ appId: "2", topic: "pricing" }, [app])
  assert.deepEqual([pricing.appName, pricing.topic.name, ids(pricing.reviews)], ["MyNetDiary", "Pricing", ["p2", "p1"]])
})

test("a block a run emptied opens nothing", () => {
  assert.equal(blockReviews({ appId: "2", topic: "bug" }, [app]), null)
  assert.equal(blockReviews({ appId: "9", topic: "keep" }, [app]), null)
})

test("every block has its own key", () => {
  const keys = [...TOPICS.map(t => ({ appId: "1", topic: t.key })), { appId: "2", topic: "keep" }].map(blockKey)
  assert.equal(new Set(keys).size, keys.length)
})

test("gridlines are round, whole and cover the tallest column", () => {
  assert.deepEqual(axisTicks(105), [0, 50, 100, 150])
  assert.deepEqual(axisTicks(141), [0, 50, 100, 150])
  assert.deepEqual(axisTicks(1), [0, 1])
  for (let max = 1; max <= 1200; max++) {
    const ticks = axisTicks(max)
    assert.ok(ticks.every(Number.isInteger) && ticks.length <= 6 && ticks[ticks.length - 1] >= max, `max ${max}: ${ticks}`)
  }
})
