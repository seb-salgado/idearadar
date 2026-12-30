/**
 * ⌘A for a view made of several tables (components/grouped-data-table.tsx).
 *
 * Pure, with no imports, so it also runs under plain `node` (tests/).
 */

/** Whether a key press is ⌘A or Ctrl+A. By the letter in either case, since
 *  Caps Lock sends "A". Not while an input method is composing text. */
export function isSelectAll(
  e: { key: string; metaKey: boolean; ctrlKey: boolean; altKey: boolean; isComposing: boolean },
): boolean {
  return e.key.toLowerCase() === "a" && (e.metaKey || e.ctrlKey) && !e.altKey && !e.isComposing
}

/** Every row's id across the groups, once each: grouped by app, a finding is
 *  in the group of every app it was found in. */
export function idsAcross(groups: ReadonlyArray<{ items: ReadonlyArray<{ id: number }> }>): Set<number> {
  return new Set(groups.flatMap(g => g.items.map(row => row.id)))
}
