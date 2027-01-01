/**
 * What an empty New watchlist screen suggests: tags that write the message, the
 * way Pinterest builds a search. The words in the box say which tags are next, so
 * typing and deleting move them along too. Relative imports with extensions, so it
 * also runs under plain `node` (tests/).
 */
import { listOf } from "./activity.ts"

interface IdeaApp { id: string; name: string }
export interface WatchIdea { label: string; apps: IdeaApp[] }
/** `text` is the whole message after a tap. A picked tag is in the message now. */
export interface IdeaTag { label: string; text: string; picked: boolean; app?: IdeaApp }

/** Kinds of apps with plenty of reviews, few enough for one row, as are the apps
 *  of each. App Store ids checked 2026-12-30. */
export const IDEAS: WatchIdea[] = [
  { label: "Running", apps: [{ id: "387771637", name: "Nike Run Club" }, { id: "426826309", name: "Strava" }, { id: "1594204443", name: "Runna" }, { id: "336599882", name: "adidas Running" }] },
  { label: "Meditation", apps: [{ id: "571800810", name: "Calm" }, { id: "493145008", name: "Headspace" }, { id: "337472899", name: "Insight Timer" }] },
  { label: "Budgeting", apps: [{ id: "1010865877", name: "YNAB" }, { id: "1459319842", name: "Monarch" }, { id: "1130616675", name: "Rocket Money" }, { id: "1447330651", name: "Copilot" }] },
  { label: "Sleep", apps: [{ id: "320606217", name: "Sleep Cycle" }, { id: "1490078804", name: "ShutEye" }, { id: "878691772", name: "Pillow" }] },
  { label: "Dating", apps: [{ id: "595287172", name: "Hinge" }, { id: "930441707", name: "Bumble" }, { id: "547702041", name: "Tinder" }] },
  { label: "Reading", apps: [{ id: "355833469", name: "Goodreads" }, { id: "1570489264", name: "StoryGraph" }, { id: "1488170618", name: "Fable" }] },
  { label: "Plant care", apps: [{ id: "1410126781", name: "Planta" }, { id: "1252497129", name: "PictureThis" }, { id: "1512912236", name: "Greg" }] },
]

const ALONE = "Apps like "

/** "Running apps", "Running apps like Strava and Runna", or, without its kind,
 *  "Apps like Strava and Runna". Empty with nothing left to say. */
export function messageOf(kind: WatchIdea | null, apps: IdeaApp[]): string {
  if (!kind && !apps.length) return ""
  return `${kind ? `${kind.label} apps` : "Apps"}${apps.length ? ` like ${listOf(apps.map(a => a.name))}` : ""}`
}

/** The idea's apps in the message, in the order they're written, or null when it
 *  holds words that aren't ours, which a tap would lose. A name halfway through
 *  being typed or deleted is still ours. */
function appsIn(draft: string, idea: WatchIdea, kind: WatchIdea | null): IdeaApp[] | null {
  const picked = idea.apps.filter(a => draft.includes(a.name)).sort((a, b) => draft.indexOf(a.name) - draft.indexOf(b.name))
  const left = idea.apps.filter(a => !picked.includes(a))
  const next = left.flatMap(a => [[a], ...left.filter(b => b !== a).map(b => [a, b])])
  return [[], ...next].some(more => messageOf(kind, [...picked, ...more]).startsWith(draft.trim())) ? picked : null
}

/** The tags for what's in the box. `idea` is the one being written about, or null
 *  while there's none: the kinds to start from, or no tags beside your own words.
 *  The demo has its own `ideas`. */
export function tagsFor(draft: string, ideas = IDEAS): { idea: string | null; tags: IdeaTag[] } {
  const starts = (text: string) => text.toLowerCase().startsWith(draft.toLowerCase())
  const kind = ideas.find(i => draft.toLowerCase().startsWith(`${i.label} apps`.toLowerCase())) ?? null
  // With the kind taken out, the apps still say which idea it is.
  const idea = kind ?? (draft.startsWith(ALONE) && draft.trim() !== ALONE.trim() ? ideas.find(i => appsIn(draft, i, null)) : undefined)
  if (!idea) {
    const kinds = ideas.map(i => ({ label: i.label, text: messageOf(i, []), picked: false }))
    // Deleted down to "Apps like", there's nothing left to go by.
    return { idea: null, tags: ALONE.startsWith(draft) ? kinds : kinds.filter(t => starts(t.text)) }
  }
  const picked = appsIn(draft, idea, kind)
  if (!picked) return { idea: null, tags: [] }
  return {
    idea: idea.label,
    tags: [
      { label: idea.label, text: messageOf(kind ? null : idea, picked), picked: !!kind },
      ...idea.apps.map(app => {
        const on = picked.includes(app)
        return { label: app.name, app, picked: on, text: messageOf(kind, on ? picked.filter(a => a !== app) : [...picked, app]) }
      }),
    ],
  }
}
