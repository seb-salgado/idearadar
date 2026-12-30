/**
 * Pure helpers for the Findings table, where one finding is one unmet need,
 * whichever apps it was found in.
 *
 * Pure, with no imports, so it also runs under plain `node` (tests/).
 */

/** How many app icons stand for a finding's apps before "+N". */
export const APP_ICONS = 3

interface InApps { apps: Array<{ app_id: string; app_name: string }> }

/** The findings under each app they were found in, so one found in three apps
 *  is under all three. The app with the most first, ties by name. Keyed by app
 *  id, not name: names change and can repeat across apps. `only` keeps the
 *  groups to these app names, for a table filtered by app. */
export function byApp<T extends InApps>(
  findings: T[], only?: readonly string[],
): Array<{ appId: string; appName: string; items: T[] }> {
  const groups = new Map<string, { appId: string; appName: string; items: T[] }>()
  for (const finding of findings) {
    for (const { app_id, app_name } of finding.apps) {
      if (only?.length && !only.includes(app_name)) continue
      const group = groups.get(app_id)
      if (group) group.items.push(finding)
      else groups.set(app_id, { appId: app_id, appName: app_name, items: [finding] })
    }
  }
  return [...groups.values()].sort((a, b) => b.items.length - a.items.length || a.appName.localeCompare(b.appName))
}

/** Whether a finding matches the search box, by name or description, ignoring case. */
export function matchesSearch(finding: { name: string; description: string }, search: string): boolean {
  const q = search.trim().toLowerCase()
  return !q || finding.name.toLowerCase().includes(q) || finding.description.toLowerCase().includes(q)
}
