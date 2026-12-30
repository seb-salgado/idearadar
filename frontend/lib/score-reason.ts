/**
 * Why a finding got its potential, in one plain sentence, for the side panel's
 * tooltip. Built from what's saved with the finding, never from Claude's
 * rationale, which is written as notes on the rubric.
 *
 * Pure, with only type imports, so it also runs under plain `node` (tests/).
 */
import type { Finding, HardToFixTest } from "./types"

const NUMBERS = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"]

/** What stands in the way of a fix, with the apps named each way a sentence
 *  needs them: alone ("this app"), first mentioned ("these apps"), or already
 *  mentioned ("they"). */
type Apps = "this app" | "these apps" | "they"
const BARRIERS: Record<Exclude<HardToFixTest, "none">, (apps: Apps) => string> = {
  business_model: apps => `fixing it would hurt how ${apps} ${apps === "this app" ? "makes" : "make"} money`,
  data_ops: apps => `fixing it takes something ${apps} ${apps === "this app" ? "doesn't" : "don't"} have`,
  cross_app: () => "fixing it takes data from other apps",
  different_user: apps => ({
    "this app": "this app is built for other people",
    "these apps": "these apps are built for other people",
    they: "none of them is built for these people",
  })[apps],
}

const sentence = (text: string) => `${text[0].toUpperCase()}${text.slice(1)}.`

/** Null when there's nothing saved to explain it with, or when the level shown
 *  is the user's own: the saved reasons are for Claude's. */
export function scoreReason(
  row: Pick<Finding, "score" | "claude_score" | "score_signals" | "review_count"> & { apps: readonly unknown[] },
): string | null {
  const test = row.score_signals?.hard_to_fix?.test
  if (!row.score || !test || row.score !== row.claude_score) return null
  const several = row.apps.length > 1
  const found = `${NUMBERS[row.apps.length] ?? row.apps.length} apps have this problem`

  if (test === "none") {
    if (several) return sentence(`${found}, but they could fix it themselves`)
    if (row.review_count === 1) return sentence("only one review mentions it, and this app could fix it")
    return sentence("it only came up in one app, which could fix it")
  }

  const barrier = BARRIERS[test]
  if (!barrier) return null
  if (row.score_signals?.counter_evidence) {
    return sentence(`${barrier(several ? "these apps" : "this app")}, but a solution may already exist`)
  }
  if (several) return sentence(`${found}, and ${barrier("they")}`)
  return sentence(`${barrier("this app")}, but ${row.review_count === 1 ? "only one review mentions it" : "it only came up in one app"}`)
}
