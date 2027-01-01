import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { DEMO_IDEAS } from "../lib/demo/ideas.ts"
import { createDemoServer, recordingsOf, runAt } from "../lib/demo/server.ts"
import { problemOf, refusedBy } from "../lib/refused.ts"
import { tagsFor } from "../lib/watch-ideas.ts"

const app = (id, name) => ({ app_id: id, name, icon_url: null, state: "read", reviews: 10, findings: 2, partial: false, oldest_review_at: null, newest_review_at: null, cut_short_at: null, can_retry: false })
const RUN = {
  id: "2026-12-30T10:00:00+00:00", loop_id: 1, loop_name: "Banks", trigger: "chat", scope: "full", chat: { chat_id: 5, card_id: "c2" }, retry_of: null,
  previous_run_at: null, legacy: false, state: "finished", step: null, steps: ["get_reviews", "read_reviews", "group_findings", "finish_up"].map(key => ({ key, state: "done" })),
  limits: null, started_at: "2026-12-30T10:00:00+00:00", ended_at: "2026-12-30T10:11:00+00:00", apps: [app("1", "Wise"), app("2", "N26")],
  result: { apps_read: 2, reviews_read: 20, findings: 4, unmet_needs: 1, strongest: "x", grouping: "done", claude_was_called: true, ungrouped_findings: 0, retry: null, regroup: null }, error: null,
}
const plan = (id, state) => ({ card_id: id, kind: "plan", state, name: "Banks", category: "banks", apps: [], limits: {}, estimate_usd: 1, schedule: "off", loop_id: state === "approved" ? 1 : null, run_id: state === "approved" ? RUN.id : null })
const reply = (text, cards = []) => ({ role: "assistant", status: "done", error: null, searched_apps: null, text, cards, choices: [] })
const CHATS = [
  { id: 5, title: "New banks", updated_at: "2026-12-30T10:11:00", unread: false, replying: false, turns: [
    { role: "user", text: "Track banks" }, reply("Here", [plan("c1", "replaced")]), { role: "user", text: "Add N26" }, reply("Added", [plan("c2", "approved")]),
    { role: "user", text: "Start watchlist", action_id: "c2" }, { role: "run", run_id: RUN.id }, { role: "result", run_id: RUN.id, choices: [] },
  ] },
  { id: 6, title: "Asking", updated_at: "2026-12-30T09:00:00", unread: false, replying: false, turns: [{ role: "user", text: "What do people want?" }, reply("Calm")] },
]
const finding = { id: 9, name: "calm money app", description: "One without ads.", score: 5, claude_score: 5, rating: null, is_new: true, apps: [{ app_id: "1", app_name: "Wise", icon_url: null, source_reviews: [{ source_id: "r1", star_rating: 1, title: "", body: "Hello there. Too many ads here. Bye.", post_created_at: "", country: "us" }] }] }
const LOOP = { findings: [finding], charts: { apps: [] }, activity: { runs: [] }, runs: [RUN], grouping: { ungrouped: 0 }, apps: [{ app_id: "1", app_name: "Wise", status: "active" }], suggested: [] }

function setup() {
  let time = Date.parse("2027-01-10T12:00:00Z")
  const handle = createDemoServer({
    base: async () => ({ loops: [{ id: 1, name: "Weather", latest_run: { id: RUN.id, state: "finished" } }], chats: CHATS, defaults: { limits: {} } }),
    loop: async () => LOOP,
  }, () => time)
  const ask = async (method, path, body) => {
    const { status, body: got } = await handle(method, `/api${path}`, body)
    return status === 200 ? got : { status, ...got }
  }
  return { ask, wait: ms => { time += ms } }
}

test("only chats that worked can play again", () => {
  assert.deepEqual(recordingsOf(CHATS, [RUN]).map(r => r.label), ["Banks", "What do people want?"])
  assert.deepEqual(recordingsOf(CHATS, [{ ...RUN, result: { ...RUN.result, grouping: "failed" } }]).map(r => r.label), ["What do people want?"])
})

test("a recorded chat plays, waits for Start, and ends in its result", async () => {
  const { ask, wait } = setup()
  const { id, replying } = await ask("POST", "/chats", { text: "Track banks" })
  assert.ok(replying)
  const state = async () => (await ask("GET", `/chats/${id}`)).turns.flatMap(t => t.role === "assistant" ? t.cards.map(c => c.state) : [])
  wait(1700); assert.deepEqual(await state(), ["open"])
  wait(4100); assert.deepEqual(await state(), ["replaced", "open"])
  assert.equal((await ask("GET", `/chats/${id}`)).replying, false)

  await ask("POST", `/chats/${id}/actions/c2`, { price_usd: 1 })
  const { run } = await ask("GET", "/runs/live")
  assert.equal(run.state, "starting")
  assert.equal((await ask("GET", "/loops"))[0].latest_run.id, run.id)
  wait(3000)
  assert.equal((await ask("GET", "/runs/live")).run.step, "read_reviews")
  wait(60_000)
  assert.equal((await ask("GET", "/runs/live")).run, null)
  assert.deepEqual((await ask("GET", `/chats/${id}`)).turns.slice(-3).map(t => t.role), ["user", "run", "result"])
  const over = await ask("GET", `/runs/${encodeURIComponent(run.id)}`)
  assert.equal(Date.parse(over.ended_at) - Date.parse(over.started_at), 11 * 60_000)
})

test("a playing run can be stopped", async () => {
  const { ask, wait } = setup()
  const { id } = await ask("POST", "/chats", { text: "Track banks" })
  wait(10_000)
  await ask("POST", `/chats/${id}/actions/c2`, {})
  const { run } = await ask("GET", "/runs/live")
  wait(3500)
  const stopped = await ask("POST", `/runs/${encodeURIComponent(run.id)}/stop`)
  assert.equal(stopped.state, "stopped")
  wait(60_000)
  assert.equal((await ask("GET", `/runs/${encodeURIComponent(run.id)}`)).state, "stopped")
})

// The files the demo is built with.
const saved = name => JSON.parse(readFileSync(new URL(`../public/demo/${name}.json`, import.meta.url)))
const BASE = saved("base")
function realDemo() {
  let time = Date.parse("2027-01-10T12:00:00Z")
  const handle = createDemoServer({ base: async () => structuredClone(BASE), loop: async id => saved(id) }, () => time)
  return { ask: async (method, path, body) => (await handle(method, `/api${path}`, body)).body, wait: ms => { time += ms } }
}
const planIn = chat => chat.turns.findLast(t => t.role === "assistant" && t.cards.length)?.cards.find(c => c.kind === "plan")

test("the demo suggests the apps of its own watchlists", () => {
  const plans = BASE.chats.map(c => c.turns.flatMap(t => t.cards ?? []).find(c => c.kind === "plan"))
  assert.deepEqual(DEMO_IDEAS.map(i => i.watchlist).sort(), BASE.loops.map(l => l.name).sort())
  for (const { watchlist, apps } of DEMO_IDEAS) {
    assert.deepEqual(apps.map(a => a.id), plans.find(p => p.name === watchlist).apps.map(a => a.id))
  }
})

test("whatever the tags write plays that topic's chat, in the words that were sent", async () => {
  const { ask, wait } = realDemo()
  const before = JSON.stringify(await ask("GET", "/chats"))
  const ids = []
  for (const { label, watchlist, apps } of DEMO_IDEAS) {
    const tap = (draft, tag) => tagsFor(draft, DEMO_IDEAS).tags.find(t => t.label === tag).text
    const messages = [tap("", label)]
    for (const app of apps) messages.push(tap(messages.at(-1), app.name))
    messages.push(...messages.slice(1).map(m => tap(m, label)))
    messages.push(`${messages[0].toUpperCase()}  `, `${messages[2].toLowerCase()}.`, label)
    for (const text of messages) {
      const { id } = await ask("POST", "/chats", { text })
      ids.push(id)
      wait(2000)
      const chat = await ask("GET", `/chats/${id}`)
      assert.equal(chat.turns.length, 2, text)
      assert.equal(chat.turns[0].text, text.trim())
      const plan = planIn(chat)
      assert.equal(plan?.name, watchlist, text)
      assert.equal(plan.state, "open")
      assert.equal(chat.turns[1].text, `I’ve set up a watchlist called ${watchlist} with ${plan.apps.length} apps. Start it when you’re ready.`)
    }
    // And its run plays to the end.
    await ask("POST", `/chats/${ids.at(-1)}/actions/${planIn(await ask("GET", `/chats/${ids.at(-1)}`)).card_id}`, {})
    wait(60_000)
    assert.equal((await ask("GET", `/chats/${ids.at(-1)}`)).turns.at(-1).role, "result")
  }
  assert.equal(JSON.stringify((await ask("GET", "/chats")).filter(c => !ids.includes(c.id))), before)
})

test("a recorded message still plays word for word", async () => {
  const { ask, wait } = realDemo()
  const [prompt, reply] = BASE.chats.find(c => c.turns[0].text.includes("called Weather")).turns
  const { id } = await ask("POST", "/chats", { text: prompt.text })
  wait(2000)
  assert.deepEqual((await ask("GET", `/chats/${id}`)).turns.map(t => t.text), [prompt.text, reply.text])
})

test("your own words get an answer that says it's a demo, with the topics to pick", async () => {
  const { ask, wait } = realDemo()
  for (const text of ["Track cat apps", "Weather apps for sailors", "Apps like", "Apps like Strava", "Apps like Planta and YNAB"]) {
    const chat = await ask("POST", "/chats", { text })
    assert.match(chat.turns[1].text, /demo/, text)
    assert.deepEqual(chat.turns[1].choices.map(c => c.label), DEMO_IDEAS.map(i => i.label))
  }
  const chat = await ask("POST", "/chats", { text: "Track cat apps" })
  const played = await ask("POST", `/chats/${chat.id}/actions/${encodeURIComponent(chat.turns[1].choices[1].action_id)}`, {})
  assert.equal(played.turns[2].text, "Cooking apps")
  wait(2000)
  assert.equal(planIn(await ask("GET", `/chats/${chat.id}`)).name, "Home cooking")
})

test("a rating lasts until the page is reloaded, and never reaches the files", async () => {
  const { ask } = setup()
  await ask("PUT", "/people/9/rating", { verdict: "disagree", level: 2 })
  assert.equal((await ask("GET", "/people?loop_id=1"))[0].score, 2)
  await ask("PUT", "/people/9/rating", { verdict: "disagree", level: 0 })
  assert.deepEqual(await ask("GET", "/people?loop_id=1"), [])
  await ask("DELETE", "/people/9/rating")
  assert.equal((await ask("GET", "/people?loop_id=1"))[0].score, 5)
  assert.equal(finding.rating, null)
})

test("search finds findings, quotes, apps and watchlists", async () => {
  const { ask } = setup()
  assert.equal((await ask("GET", "/search?q=calm")).findings[0].id, 9)
  assert.equal((await ask("GET", "/search?q=ads")).quotes[0].text, "Too many ads here. Bye.")
  assert.equal((await ask("GET", "/search?q=wise")).apps.length, 1)
  assert.equal((await ask("GET", "/search?q=weath")).loops.length, 1)
})

test("whatever would spend money or change a watchlist is refused, without words of its own", async () => {
  const { ask } = setup()
  for (const [method, path] of [["POST", "/loops/1/run"], ["POST", "/loops/start"], ["PATCH", "/loops/1"], ["DELETE", "/loops/1"], ["POST", "/apps/add?loop_id=1"], ["POST", "/chats/5/actions/c2"]]) {
    const { status, detail } = await ask(method, path, {})
    assert.equal(status, 403, path)
    assert.equal(problemOf(refusedBy(status, { detail })).text, "")
  }
})

test("a sped-up run never shows a finding before its app was read", () => {
  for (let ms = 0; ms < 10_000; ms += 100) {
    for (const a of runAt(RUN, "x", 0, ms).apps) if (a.state !== "read") assert.equal(a.findings, null)
  }
})

test("a watchlist shows before the others are in, and what needs them all waits", async () => {
  const asked = []
  let open
  const gate = new Promise(resolve => { open = resolve })
  const [first, ...others] = BASE.loops.map(l => l.id)
  const handle = createDemoServer({
    base: async () => structuredClone(BASE),
    loop: async id => { asked.push(id); if (id !== first) await gate; return saved(id) },
  })
  const get = path => handle("GET", `/api${path}`)
  assert.equal((await get("/loops")).body.length, BASE.loops.length)
  assert.equal((await get("/chats")).body.length, BASE.chats.length)
  for (const path of [`/people?loop_id=${first}`, `/charts?loop_id=${first}`, `/loops/${first}/runs`, `/runs/${encodeURIComponent(BASE.loops[0].latest_run.id)}`]) {
    assert.equal((await get(path)).status, 200, path)
  }
  assert.deepEqual(asked, [first])
  const search = get("/search?q=a")
  assert.equal(await Promise.race([search, new Promise(r => setTimeout(r, 20, "waiting"))]), "waiting")
  open()
  assert.ok((await search).body.findings.length)
  assert.deepEqual([...asked].sort(), [first, ...others].sort())
})
