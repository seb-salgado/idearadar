import { test } from "node:test"
import assert from "node:assert/strict"
import { createIconStore } from "../lib/icon-store.ts"

// Lookups go out after the current moment's requests are collected.
const tick = () => new Promise(resolve => setTimeout(resolve, 0))

/** A stand-in for Apple's lookup: records each URL and answers with `results`. */
function fakeApple(results) {
  const calls = []
  const fetcher = async url => {
    calls.push(url)
    return { ok: true, json: async () => ({ results }) }
  }
  return { calls, fetcher }
}

const icon = (trackId, url) => ({ trackId, artworkUrl100: url })

test("an icon that arrives redraws whoever is listening, not just whoever asked", async () => {
  // React's test mode runs an effect, cleans it up and runs it again. The
  // first run asked; only the second run's listener is still there.
  const { calls, fetcher } = fakeApple([icon(1, "https://a/1.png")])
  const store = createIconStore(fetcher)
  const stopFirst = store.subscribe(() => assert.fail("a removed listener was called"))
  store.request(["1"])
  stopFirst()
  let redraws = 0
  store.subscribe(() => { redraws++ })
  store.request(["1"])
  await tick()
  assert.equal(calls.length, 1)
  assert.equal(store.get("1"), "https://a/1.png")
  assert.equal(redraws, 1)
})

test("apps asked for in the same moment go in one lookup", async () => {
  const { calls, fetcher } = fakeApple([icon(1, "https://a/1.png"), icon(2, "https://a/2.png")])
  const store = createIconStore(fetcher)
  store.request(["1"])
  store.request(["2", "1"])
  await tick()
  assert.deepEqual(calls, ["https://itunes.apple.com/lookup?id=1,2"])
  assert.equal(store.get("2"), "https://a/2.png")
})

test("an icon saved in the database is never looked up, even if asked for first", async () => {
  const { calls, fetcher } = fakeApple([icon(2, "https://a/2.png")])
  const store = createIconStore(fetcher)
  store.request(["1", "2"])
  store.seed({ "1": "https://saved/1.png" })
  store.request(["1"])
  await tick()
  assert.deepEqual(calls, ["https://itunes.apple.com/lookup?id=2"])
  assert.equal(store.get("1"), "https://saved/1.png")
})

test("an icon saved while its lookup is out still wins over Apple's answer", async () => {
  const { fetcher } = fakeApple([icon(1, "https://a/1.png")])
  const store = createIconStore(fetcher)
  store.request(["1"])
  await Promise.resolve() // the lookup has gone out
  store.seed({ "1": "https://saved/1.png" })
  await tick()
  assert.equal(store.get("1"), "https://saved/1.png")
})

test("a listener that throws doesn't stop the others from redrawing, and is logged", async t => {
  const logged = t.mock.method(console, "error", () => {})
  const { fetcher } = fakeApple([icon(1, "https://a/1.png")])
  const store = createIconStore(fetcher)
  store.subscribe(() => { throw new Error("broken listener") })
  let redraws = 0
  store.subscribe(() => { redraws++ })
  store.request(["1"])
  await tick()
  assert.equal(redraws, 1)
  assert.equal(logged.mock.callCount(), 1)
})

test("seeding the same icon again doesn't redraw", () => {
  const store = createIconStore(async () => assert.fail("no lookup expected"))
  store.seed({ "1": "https://saved/1.png" })
  const version = store.version()
  store.seed({ "1": "https://saved/1.png" })
  assert.equal(store.version(), version)
})

test("an app Apple has no artwork for stays a letter tile and isn't asked again", async () => {
  const { calls, fetcher } = fakeApple([{ trackId: 1 }])
  const store = createIconStore(fetcher)
  store.request(["1"])
  await tick()
  store.request(["1"])
  await tick()
  assert.equal(calls.length, 1)
  assert.equal(store.get("1"), null)
})

test("seeding a saved icon redraws listeners; an empty seed doesn't hide the app from the lookup", async () => {
  const { calls, fetcher } = fakeApple([icon(2, "https://a/2.png")])
  const store = createIconStore(fetcher)
  let redraws = 0
  store.subscribe(() => { redraws++ })
  store.seed({ "1": "https://saved/1.png", "2": null })
  assert.equal(redraws, 1)
  store.request(["2"])
  await tick()
  assert.deepEqual(calls, ["https://itunes.apple.com/lookup?id=2"])
})

test("a failed lookup keeps the letter tile and isn't retried", async () => {
  let calls = 0
  const store = createIconStore(async () => { calls++; throw new Error("offline") })
  store.request(["1"])
  await tick()
  store.request(["1"])
  await tick()
  assert.equal(calls, 1)
  assert.equal(store.get("1"), null)
})

test("the version changes only when an icon arrives", async () => {
  const { fetcher } = fakeApple([icon(1, "https://a/1.png")])
  const store = createIconStore(fetcher)
  const start = store.version()
  store.request(["1"])
  assert.equal(store.version(), start)
  await tick()
  assert.notEqual(store.version(), start)
})
