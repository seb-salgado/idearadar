/** `fetch` for lib/api.ts in the demo: the same requests, answered in the browser. */
import { createDemoServer, type DemoBase, type DemoLoop } from "./server.ts"
import { showDemoNotice } from "./notice.ts"

async function file<T>(name: string): Promise<T> {
  const res = await fetch(`/demo/${name}.json`)
  if (!res.ok) throw new TypeError(`No demo file ${name}`)
  return res.json()
}
const handle = createDemoServer({ base: () => file<DemoBase>("base"), loop: id => file<DemoLoop>(String(id)) })

/** How long nothing is asked before the other loops are fetched. */
const QUIET_MS = 300
let asking = 0
let quiet: ReturnType<typeof setTimeout> | undefined

export async function demoFetch(url: string, init?: RequestInit): Promise<Response> {
  asking++
  clearTimeout(quiet)
  const { status, body } = await handle(init?.method ?? "GET", url, typeof init?.body === "string" ? JSON.parse(init.body) : undefined)
    .finally(() => {
      // Ahead of time, so opening another loop is as quick as it was.
      if (--asking === 0) quiet = setTimeout(() => handle.everyLoop().catch(() => {}), QUIET_MS)
    })
  if (status === 403) showDemoNotice()
  init?.signal?.throwIfAborted()
  return new Response(JSON.stringify(body ?? null), { status, headers: { "Content-Type": "application/json" } })
}
