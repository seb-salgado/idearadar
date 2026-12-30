import { test } from "node:test"
import assert from "node:assert/strict"
import { createDemoServer, recordingsOf, runAt } from "../lib/demo/server.ts"
import { problemOf, refusedBy } from "../lib/refused.ts"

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
const finding = { id: 9, name: "calm money app", score: 5, claude_score: 5, rating: null, is_new: true, apps: [{ app_id: "1", app_name: "Wise", icon_url: null, source_reviews: [{ source_id: "r1", star_rating: 1, title: "", body: "Hello there. Too many ads here. Bye.", post_created_at: "", country: "us" }] }] }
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

test("your own words get an answer that says it's a demo, with the recordings to pick", async () => {
  const { ask } = setup()
  const chat = await ask("POST", "/chats", { text: "Track cat apps" })
  assert.match(chat.turns[1].text, /demo/)
  const played = await ask("POST", `/chats/${chat.id}/actions/${chat.turns[1].choices[0].action_id}`, {})
  assert.equal(played.turns[2].text, "Track banks")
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
