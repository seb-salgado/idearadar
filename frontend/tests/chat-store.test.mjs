import { test } from "node:test"
import assert from "node:assert/strict"
import { createChatStore } from "../lib/chat-store.ts"
import { refusedBy } from "../lib/refused.ts"

const chat = (id, turns, more) => ({ id, title: `Chat ${id}`, updated_at: `2026-12-23T12:0${id}:00`, turns, unread: false, replying: false, ...more })
const settle = () => new Promise(r => setImmediate(r))
function setup(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] })
  const waiting = { chats: [], chat: [], remove: [], seen: [], write: [] }
  const ask = kind => id => new Promise((resolve, reject) => waiting[kind].push({ id, resolve, reject }))
  const store = createChatStore({ chats: ask("chats"), chat: ask("chat"), remove: ask("remove"), seen: ask("seen") })
  const answer = async (kind, value) => {
    const asked = waiting[kind].shift()
    assert.ok(asked, `nobody asked for ${kind}`)
    if (value instanceof Error) asked.reject(value)
    else asked.resolve(value)
    await settle()
  }
  const wait = async ms => { t.mock.timers.tick(ms); await settle() }
  const turns = id => store.get()?.find(c => c.id === id)?.turns
  return { store, waiting, answer, wait, turns, write: id => store.write(id, ask("write")) }
}
const GONE = refusedBy(404, { detail: { code: "not_found", message: "No.", loop_id: null, run_id: null } })

test("a list asked for before a change doesn't put the old turns back", async t => {
  const { store, answer, turns, write } = setup(t)
  store.refresh()
  await answer("chats", [chat(1, ["a"])])
  store.refresh()
  const writing = write(1)
  await answer("write", chat(1, ["a", "b"]))
  await writing
  await answer("chats", [chat(1, ["a"])])
  assert.deepEqual(turns(1), ["a", "b"])
})

test("lists are asked for one at a time, and once more for what came in between", async t => {
  const { store, waiting, answer, turns } = setup(t)
  store.refresh()
  store.refresh()
  store.refresh()
  assert.equal(waiting.chats.length, 1)
  await answer("chats", [chat(1, ["a"])])
  assert.equal(waiting.chats.length, 1)
  await answer("chats", [chat(1, ["a", "result"])])
  assert.equal(waiting.chats.length, 0)
  assert.deepEqual(turns(1), ["a", "result"])
})

test("a slow answer to a change doesn't undo what came in meanwhile", async t => {
  const { store, answer, turns, write } = setup(t)
  store.refresh()
  await answer("chats", [chat(1, ["a"])])
  const writing = write(1)
  store.refresh()
  await answer("chats", [chat(1, ["a", "b", "reply"])])
  await answer("write", chat(1, ["a", "b"]))
  await writing
  assert.deepEqual(turns(1), ["a", "b", "reply"])
  // Which of the two is newer isn't sure, so it's asked once more.
  await answer("chat", chat(1, ["a", "b", "reply", "more"]))
  assert.deepEqual(turns(1), ["a", "b", "reply", "more"])
})

test("a deleted chat never comes back", async t => {
  const { store, answer, write } = setup(t)
  store.refresh()
  await answer("chats", [chat(1, ["a"]), chat(2, [])])
  store.refresh()
  const writing = write(1)
  const removing = store.remove(1)
  await answer("remove", undefined)
  await removing
  await answer("write", chat(1, ["a", "b"]))
  await writing
  await answer("chats", [chat(1, ["a"]), chat(2, [])])
  assert.deepEqual(store.get().map(c => c.id), [2])
})

test("one deleted in another window goes, also while it's replying", async t => {
  const { store, waiting, answer, wait } = setup(t)
  store.setVisible(true)
  store.refresh()
  await answer("chats", [chat(1, [], { replying: true }), chat(2, []), chat(3, [])])
  await wait(700)
  await answer("chat", null)
  assert.deepEqual(store.get().map(c => c.id), [3, 2])
  await wait(5000)
  assert.equal(waiting.chat.length, 0)
  store.refresh()
  await answer("chats", [chat(3, [])])
  assert.deepEqual(store.get().map(c => c.id), [3])
})

test("a reply is followed one request at a time, and not in a hidden tab", async t => {
  const { store, waiting, answer, wait, turns } = setup(t)
  store.setVisible(true)
  store.refresh()
  await answer("chats", [chat(1, ["a"], { replying: true })])
  await wait(700)
  await wait(5000)
  assert.equal(waiting.chat.length, 1)
  await answer("chat", chat(1, ["a"], { replying: true }))
  store.setVisible(false)
  await wait(5000)
  assert.equal(waiting.chat.length, 0)
  store.setVisible(true)
  await wait(700)
  await answer("chat", chat(1, ["a", "reply"]))
  assert.deepEqual(turns(1), ["a", "reply"])
  await wait(5000)
  assert.equal(waiting.chat.length, 0)
})

test("a refusal hands over the chat as it is now", async t => {
  const { store, answer, turns, write } = setup(t)
  store.refresh()
  await answer("chats", [chat(1, ["card at 1.05"])])
  const writing = write(1)
  const no = refusedBy(409, { detail: { code: "price_changed", message: "The price has changed.", loop_id: 1, run_id: null, chat: chat(1, ["card at 3.05"]) } })
  await Promise.all([assert.rejects(writing), answer("write", no)])
  assert.deepEqual(turns(1), ["card at 3.05"])
  const again = write(1)
  await Promise.all([assert.rejects(again), answer("write", GONE)])
  await answer("chat", null)
  assert.deepEqual(store.get(), [])
})
