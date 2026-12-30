/**
 * When the server says no, and when it can't be reached. Only type imports, so
 * it also runs under plain `node` (tests/).
 */
import type { Refusal } from "./types.ts"

/** A refused request, in the server's own words. */
export class Refused extends Error {
  detail: Refusal
  constructor(detail: Refusal) {
    super(detail.message)
    this.name = "Refused"
    this.detail = detail
  }
}

/** What was asked for doesn't exist any more. Never for a server that's away. */
export const isGone = (err: unknown) =>
  err instanceof Refused && (err.detail.code === "not_found" || err.detail.code === "loop_deleted")

/** The error for an answer that isn't ok. The old endpoints answer in plain text. */
export function refusedBy(status: number, body: unknown): Error {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === "string") return new Error(detail)
  if (typeof (detail as Refusal | undefined)?.message === "string") return new Refused(detail as Refusal)
  return new Error(`Something went wrong (${status}).`)
}

export const UNREACHABLE = "I couldn’t reach the server."

export interface Problem {
  text: string
  /** The loop that's in the way, to open. */
  loopId: number | null
  /** The run that's in the way. */
  runId?: string | null
}

export function problemOf(err: unknown): Problem {
  // What fetch throws when no answer came.
  if (!(err instanceof Error) || err instanceof TypeError) return { text: UNREACHABLE, loopId: null }
  // The demo's own notice says it (components/demo-notice.tsx).
  if (err instanceof Refused && err.detail.code === "demo") return { text: "", loopId: null }
  const busy = err instanceof Refused && ["already_running", "another_run"].includes(err.detail.code)
  return { text: err.message, loopId: busy ? err.detail.loop_id : null, runId: busy ? err.detail.run_id : null }
}
