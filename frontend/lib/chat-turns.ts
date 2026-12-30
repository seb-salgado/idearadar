/** Which of a chat's buttons are still there. Only type imports, so it also
 *  runs under plain `node` (tests/). */
import type { Choice, PlanCardData, Turn } from "./types.ts"

/** The buttons under a result: each stays until it's used. */
export const unused = (choices: Choice[]) => choices.filter(c => !c.used)

/** The buttons under a message: "Read now" or "Not now", so one answers both.
 *  Answers to a question aren't here, but above the message box. */
export const openChoices = (choices: Choice[]) =>
  choices.some(c => c.used) ? [] : choices.filter(c => c.kind !== "reply")

/** The answers above the message box: the last message's, until anything is
 *  said after it. */
export function openAnswers(turns: Turn[]): Choice[] {
  const last = turns.at(-1)
  if (last?.role !== "assistant" || last.choices.some(c => c.used)) return []
  return last.choices.filter(c => c.kind === "reply")
}

/** What a message adds to a chat, before the server has it: the message, and the
 *  reply it waits for. The server adds the same two. */
export const justSent = (text: string): Turn[] => [
  { role: "user", text },
  { role: "assistant", status: "pending", error: null, searched_apps: null, text: "", cards: [], choices: [] },
]

/** The plan that started a run, for the run's card. */
export function planOf(turns: Turn[], runId: string): PlanCardData | undefined {
  for (const turn of turns) {
    if (turn.role !== "assistant") continue
    for (const card of turn.cards) if (card.kind === "plan" && card.run_id === runId) return card
  }
}

/** What a screen reader hasn't heard yet: replies and results that came in
 *  since `heard`. With `heard` null the chat was just opened, and nothing in it
 *  is news. Null when there's nothing new. */
export function hear(heard: ReadonlySet<string> | null, turns: Turn[], resultWords: (runId: string) => string | null) {
  const news: Array<{ key: string; words: string | null }> = turns.flatMap((t, i) => {
    if (t.role === "result") return [{ key: `result ${t.run_id}`, words: resultWords(t.run_id) }]
    if (t.role !== "assistant" || t.status === "pending") return []
    return [{ key: `reply ${i}`, words: t.status === "failed" ? t.error?.message ?? "Something went wrong." : t.text }]
  }).filter(t => !heard?.has(t.key))
  if (!heard) return { heard: new Set(news.map(t => t.key)), words: "" }
  // A result waits until its run is known.
  const ready = news.filter(t => t.words !== null)
  if (!ready.length) return null
  return { heard: new Set([...heard, ...ready.map(t => t.key)]), words: ready.map(t => t.words).join(" ") }
}

/** A turn for each time someone speaks, so what the assistant says and shows in
 *  one go stays together. `first` is the index of its first item. */
export function groupTurns<T>(items: T[], isUser: (item: T) => boolean): Array<{ first: number; items: T[] }> {
  const groups: Array<{ first: number; items: T[] }> = []
  items.forEach((item, i) => {
    if (!i || isUser(item) || isUser(items[i - 1])) groups.push({ first: i, items: [item] })
    else groups.at(-1)!.items.push(item)
  })
  return groups
}
