import { test } from "node:test"
import assert from "node:assert/strict"
import { createRunStore } from "../lib/run-store.ts"
import { isGone, refusedBy } from "../lib/refused.ts"

const run = (id, state = "running", step = "get_reviews") => ({ id, state, step })
const settle = () => new Promise(r => setImmediate(r))
/** A server whose answers come when the test says so, and a clock it moves. */
function setup(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] })
  const waiting = { live: [], run: [] }
  const ask = kind => id => new Promise((resolve, reject) => waiting[kind].push({ id, resolve, reject }))
  const store = createRunStore({ live: ask("live"), run: ask("run") })
  const news = []
  store.listen(n => news.push(n))
  const answer = async (kind, value, n = 0) => {
    const [asked] = waiting[kind].splice(n, 1)
    assert.ok(asked, `nobody asked for ${kind}`)
    if (value instanceof Error) asked.reject(value)
    else asked.resolve(value)
    await settle()
  }
  const wait = async ms => { t.mock.timers.tick(ms); await settle() }
  return { store, waiting, news, answer, wait }
}
const AWAY = new TypeError("Failed to fetch")

test("a run that ended before the first poll is still news, with how it ended", async t => {
  const { store, news, answer } = setup(t)
  store.setVisible(true)
  await answer("live", null)
  news.length = 0
  store.put(run("a", "starting"))
  assert.equal(store.get().live.id, "a")
  await answer("live", null)
  await answer("run", run("a", "finished"))
  assert.equal(store.get().live, null)
  assert.equal(store.get().latest.state, "finished")
  assert.deepEqual(news, [true, true])
})

test("a poll asked before a run was started doesn't clear it", async t => {
  const { store, answer } = setup(t)
  store.setVisible(true)
  store.put(run("a", "starting"))
  await answer("live", null)
  assert.equal(store.get().live.id, "a")
})

test("an older answer about a run never moves it back", async t => {
  const { store, answer, wait } = setup(t)
  store.setVisible(true)
  store.need(["a"])
  await answer("live", null)
  store.poll()
  await answer("live", run("a", "running", "read_reviews"))
  await answer("run", run("a"))
  assert.equal(store.get().known.a.step, "read_reviews")
  assert.equal(store.get().live.step, "read_reviews")
  await wait(2000)
  await answer("live", null)
  await answer("run", run("a", "finished"))
  store.put(run("a", "stopping"))
  assert.equal(store.get().known.a.state, "finished")
})

test("a run's end is one piece of news, once it's known how it ended", async t => {
  const { store, news, answer, wait } = setup(t)
  store.setVisible(true)
  await answer("live", run("a"))
  news.length = 0
  await wait(2000)
  await answer("live", null)
  assert.deepEqual(news, [])
  assert.equal(store.get().live.id, "a")
  await answer("run", run("a", "finished"))
  assert.deepEqual(news, [true])
})

test("a failed poll keeps the run, and the server's return is news", async t => {
  const { store, news, answer, wait } = setup(t)
  store.setVisible(true)
  await answer("live", run("a"))
  news.length = 0
  await wait(2000)
  await answer("live", AWAY)
  assert.equal(store.get().live.id, "a")
  assert.ok(store.get().unreachable)
  assert.deepEqual(news, [])
  await wait(2000)
  await answer("live", run("a"))
  assert.ok(!store.get().unreachable)
  assert.deepEqual(news, [true])
})

test("one poll at a time, none in a hidden tab, and one right away when it's back", async t => {
  const { store, waiting, news, answer, wait } = setup(t)
  store.poll()
  assert.equal(waiting.live.length, 0)
  store.setVisible(true)
  store.poll()
  await wait(60_000)
  assert.equal(waiting.live.length, 1)
  await answer("live", null)
  await wait(0)
  assert.equal(waiting.live.length, 1)
  await answer("live", null)
  await wait(9000)
  assert.equal(waiting.live.length, 0)
  store.setVisible(false)
  await wait(60_000)
  assert.equal(waiting.live.length, 0)
  news.length = 0
  store.setVisible(true)
  await answer("live", null)
  assert.deepEqual(news, [true])
})

test("a run that couldn't be read says so and is read again, less and less often", async t => {
  const { store, waiting, answer, wait } = setup(t)
  store.setVisible(true)
  await answer("live", null)
  store.need(["old"])
  await answer("run", refusedBy(500, null))
  assert.match(store.get().problems.old.text, /500/)
  store.need(["old"])
  assert.equal(waiting.run.length, 0)
  await wait(2000)
  await answer("run", AWAY)
  await wait(2000)
  assert.equal(waiting.run.length, 0)
  await wait(2000)
  await answer("run", run("old", "finished"))
  assert.equal(store.get().known.old.state, "finished")
  assert.deepEqual(store.get().problems, {})
})

test("a deleted run stays deleted", async t => {
  const { store, answer } = setup(t)
  store.setVisible(true)
  store.need(["a"])
  await answer("run", null)
  store.put(run("a"))
  assert.equal(store.get().known.a, null)
  assert.equal(store.get().live, null)
})

test("only the server can say that something is gone", () => {
  const no = code => refusedBy(404, { detail: { code, message: "No.", loop_id: null, run_id: null } })
  assert.ok(isGone(no("not_found")))
  assert.ok(isGone(no("loop_deleted")))
  assert.ok(!isGone(no("already_running")))
  assert.ok(!isGone(refusedBy(500, null)))
  assert.ok(!isGone(AWAY))
})
