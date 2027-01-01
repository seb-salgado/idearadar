/**
 * How the findings table is shown — its grouping and which columns are
 * visible — as opposed to ClientFilters, which decide what is in it.
 *
 * Plain data and pure functions with no imports at all, so the file also runs
 * under plain `node` (which strips TypeScript types itself) for quick checks.
 */

/** Every togglable column, in table order after "Unmet need".
 *  That column is not one: it is the row's name and always shown. The
 *  ColumnId type is derived from this list, so the two cannot drift apart.
 *  Settings saved in the browser with a column that no longer exists (the old
 *  "rating" and "also_in") are dropped by parseDisplay. */
export const COLUMNS = [
  { id: "score", label: "Potential" },
  { id: "app", label: "Found in" },
  // Only in search results, which span the watchlists.
  { id: "watchlist", label: "Watchlist" },
  // Labelled "Reviews" (what the number counts); the id stays "mentions" so
  // display settings saved in the browser keep working.
  { id: "mentions", label: "Reviews" },
  { id: "description", label: "Description" },
  // When a run last added to the finding. The id stays "date" for saved settings.
  { id: "date", label: "Updated" },
] as const

export type ColumnId = (typeof COLUMNS)[number]["id"]

/** Every GroupBy is also a ColumnId, and `satisfies` makes the compiler hold us
 *  to it. The group header replaces the potential column, but not Found in: a
 *  finding can be in more apps than the one the header names. */
export const GROUP_BYS = [
  { value: "score", label: "Potential" },
  { value: "app", label: "App" },
] as const satisfies ReadonlyArray<{ value: ColumnId; label: string }>

export type GroupBy = (typeof GROUP_BYS)[number]["value"]

export interface DisplayOptions {
  groupBy: GroupBy
  /** Hidden rather than visible columns, so a column added later shows up by
   *  default instead of being missing for anyone with saved settings. */
  hidden: readonly ColumnId[]
}

export const DEFAULT_DISPLAY: DisplayOptions = { groupBy: "score", hidden: [] }

export const DISPLAY_STORAGE_KEY = "idearadar.findings-display"

/** Compares the saved settings, not what is on screen. Grouped by potential
 *  with that column hidden looks like the default — grouping hides it anyway —
 *  but the hidden column still matters in the App view, so Reset stays offered. */
export function isDefaultDisplay(d: DisplayOptions): boolean {
  return (
    d.groupBy === DEFAULT_DISPLAY.groupBy &&
    d.hidden.length === DEFAULT_DISPLAY.hidden.length &&
    DEFAULT_DISPLAY.hidden.every(id => d.hidden.includes(id))
  )
}

/** Reads saved settings defensively: they come from the browser, and may be
 *  from an older build, hand-edited, or not JSON at all. Anything unknown
 *  falls back to the default rather than throwing. */
export function parseDisplay(raw: string | null): DisplayOptions {
  if (!raw) return DEFAULT_DISPLAY
  let value: unknown
  try {
    value = JSON.parse(raw)
  } catch {
    return DEFAULT_DISPLAY
  }
  if (typeof value !== "object" || value === null) return DEFAULT_DISPLAY

  const { groupBy, hidden } = value as { groupBy?: unknown; hidden?: unknown }
  const ids: string[] = COLUMNS.map(c => c.id)
  return {
    groupBy: GROUP_BYS.some(g => g.value === groupBy) ? (groupBy as GroupBy) : DEFAULT_DISPLAY.groupBy,
    hidden: Array.isArray(hidden)
      ? Array.from(new Set(hidden.filter((h): h is ColumnId => typeof h === "string" && ids.includes(h))))
      : [],
  }
}
