"use client"

import type { Finding } from "@/lib/types"
import { AppIcon } from "@/components/app-icon"
import { GroupedDataTable, type TableGroup } from "@/components/grouped-data-table"
import { NameCell, NameHeader, ScoreGroupLabel, potentialColumn, reviewsColumn, descriptionColumn, scoreGroupName } from "@/components/table-columns"
import { FoundInCell } from "@/components/found-in"
import { DataTableColumnHeader, type ColumnDef, type DataTableFilterValue } from "@/components/ui/data-table"
import type { CommandMenuItemData } from "@/components/ui/command-menu"
import type { ColumnFiltersState, FilterFn, VisibilityState } from "@tanstack/react-table"
import { groupByScore } from "@/lib/opportunity-score"
import { useAppIcons, seedIconCache } from "@/lib/app-icons"
import { useEffect, useMemo } from "react"
import { displayName, formatRelativeDate } from "@/lib/format"
import { byApp, matchesSearch } from "@/lib/people"
import { matchesAnywhere } from "@/lib/search"
import { DisplayMenu } from "@/components/findings-display"
import type { ColumnId, DisplayOptions, GroupBy } from "@/lib/findings-display"

interface FindingsTableProps {
  /** Each unmet need once, with the apps it was found in. */
  rows: Finding[]
  selectedId: number | null
  onSelect: (row: Finding) => void
  /** Controlled from page.tsx, like the filters below: this component
   *  unmounts on every trip to another tab, so state kept here would not
   *  survive the round trip. */
  search: string
  onSearchChange: (search: string) => void
  /** DataTable's column filters (chips under the toolbar). */
  columnFilters: ColumnFiltersState
  onColumnFiltersChange: (filters: ColumnFiltersState) => void
  /** Group keys (`score:4`, `app:<id>`) that are collapsed — same reason. */
  collapsed: Set<string>
  onCollapsedChange: (collapsed: Set<string>) => void
  /** Grouping and hidden columns. Controlled from page.tsx like the filters,
   *  but remembered in the browser across loop switches and reloads. */
  display: DisplayOptions
  onDisplayChange: (next: DisplayOptions) => void
  /** Rows ticked for an action. Controlled from page.tsx. */
  checked: Set<number>
  onCheckedChange: (checked: Set<number>) => void
  /** The selection bar's actions for the ticked rows (⌘K). */
  selectionActions: (rows: Finding[]) => CommandMenuItemData[]
  appIconUrls?: Record<string, string | null>
  /** The name of a finding's watchlist, which adds that column. For search
   *  results, whose search also reads the reviews. */
  watchlistOf?: (row: Finding) => string
}

/** The search matches a finding's need and its description, as before. */
const searchFn: FilterFn<Finding> = (row, _columnId, value) => matchesSearch(row.original, String(value ?? ""))

/** In search results: also by its apps and what its reviews say. */
const searchEverywhereFn: FilterFn<Finding> = (row, _columnId, value) => matchesAnywhere(row.original, String(value ?? ""))

const byReviews = (a: Finding, b: Finding) => b.review_count - a.review_count

// Unscored counts as 0, so it sorts after the lowest potential.
const byScoreThenReviews = (a: Finding, b: Finding) => (b.score ?? 0) - (a.score ?? 0) || byReviews(a, b)

/** The sections, top to bottom. Potential tiers (5→1, then Unscored) each
 *  sorted by reviews; app groups as below. A header sort reorders inside
 *  each group. `apps`: the names the table is filtered to, if any. */
function groupRows(rows: Finding[], groupBy: GroupBy, apps?: readonly string[]): TableGroup<Finding>[] {
  if (groupBy === "score") {
    return groupByScore(rows, byReviews).map(g => ({
      key: g.key, label: <ScoreGroupLabel score={g.score} />, name: scoreGroupName(g.score), items: g.items,
    }))
  }
  // One group per app, and a finding is in the group of every app it was found
  // in, so the groups can add up to more than the table's total. Filtered by
  // app, only those apps' groups: the others would repeat the same findings.
  // Within an app, the strongest come first, then the most reviewed.
  return byApp(rows, apps).map(({ appId, appName, items }) => ({
    key: `app:${appId}`,
    name: appName,
    label: (
      // App names keep their own case: "CAL AI - CALORIE TRACKER" in
      // capitals shouts, where a short tier label like "STRONG" doesn't.
      <>
        <AppIcon appId={appId} appName={appName} className="size-4" decorative />
        <span>{appName}</span>
      </>
    ),
    items: items.sort(byScoreThenReviews),
  }))
}

/** Every column, by the id the Display settings use for it. Grouped by
 *  potential, that column is left out: its group header already says it.
 *  Found in stays when grouped by app: the header names one
 *  app, and a finding can be in several, with Reviews counting all of them. */
function buildColumns(
  rows: Finding[],
  groupBy: GroupBy,
  selectedId: number | null,
  watchlistOf?: (row: Finding) => string,
): ColumnDef<Finding, unknown>[] {
  const apps = Array.from(new Set(rows.flatMap(r => r.apps.map(a => a.app_name)))).sort()
  const byId: Record<Exclude<ColumnId, "watchlist">, ColumnDef<Finding, unknown>> & { watchlist?: ColumnDef<Finding, unknown> } = {
    score: potentialColumn<Finding>(),
    app: {
      id: "app",
      // Every app's name, so the filter finds a finding by any of them.
      accessorFn: r => r.apps.map(a => a.app_name),
      // By the app with the most reviews, the one it names.
      sortingFn: (a, b) => a.original.apps[0].app_name.localeCompare(b.original.apps[0].app_name),
      header: ({ column }) => <DataTableColumnHeader column={column} title="Found in" />,
      cell: ({ row }) => <FoundInCell apps={row.original.apps} />,
      meta: { label: "Found in", filter: { type: "options", options: apps } },
    },
    watchlist: watchlistOf && {
      id: "watchlist",
      accessorFn: watchlistOf,
      size: 144,
      header: ({ column }) => <DataTableColumnHeader column={column} title="Watchlist" />,
      cell: ({ row }) => <span className="text-muted-foreground">{watchlistOf(row.original)}</span>,
      meta: { label: "Watchlist", lines: 1, filter: { type: "options", options: Array.from(new Set(rows.map(watchlistOf))).sort() } },
    },
    mentions: reviewsColumn<Finding>(),
    description: descriptionColumn<Finding>(),
    date: {
      id: "date",
      accessorFn: r => r.updated_at ?? "",
      // Fixed: DataTable gives the spare width to the last resizable column,
      // and that should be Description, not a date.
      enableResizing: false,
      size: 100,
      header: ({ column }) => <DataTableColumnHeader column={column} title="Updated" />,
      cell: ({ row }) => <span className="text-muted-foreground tabular-nums">{formatRelativeDate(row.original.updated_at)}</span>,
      meta: { label: "Updated", filter: "date" },
    },
  }
  const order: ColumnId[] = ["score", "app", "watchlist", "mentions", "description", "date"]
  return [
    {
      id: "name",
      accessorFn: r => displayName(r.name),
      header: ({ column }) => <NameHeader column={column} />,
      enableHiding: false,
      cell: ({ row }) => (
        <NameCell isNew={row.original.is_new} open={row.original.id === selectedId}>
          {displayName(row.original.name)}
        </NameCell>
      ),
      meta: { label: "Unmet need", lines: 1, filter: "text" },
    },
    ...order.filter(id => id !== "score" || groupBy !== "score").flatMap(id => byId[id] ?? []),
  ]
}

export function FindingsTable({
  rows, selectedId, onSelect, search, onSearchChange,
  columnFilters, onColumnFiltersChange, collapsed, onCollapsedChange,
  display, onDisplayChange, checked, onCheckedChange, selectionActions, appIconUrls = {}, watchlistOf,
}: FindingsTableProps) {
  // Seed cache from pre-fetched API data so useAppIcons skips the iTunes call.
  useEffect(() => { seedIconCache(appIconUrls) }, [appIconUrls])

  // Each finding carries its apps' icon_urls, so seed straight from the rows we
  // render. This covers apps dropped from the loop's list too.
  useEffect(() => {
    seedIconCache(Object.fromEntries(rows.flatMap(r => r.apps.map(a => [a.app_id, a.icon_url ?? null]))))
  }, [rows])

  // Ask for every app's icon, including apps whose rows sit in a collapsed
  // group, so expanding it shows icons at once. Requests made in the same
  // moment share one lookup (lib/icon-store.ts).
  useAppIcons(Array.from(new Set(rows.flatMap(r => r.apps.map(a => a.app_id)))))

  // Redefined when what a cell reads changes (the open row, the grouping):
  // DataTable's rows only redraw for new column definitions.
  const columns = useMemo(
    () => buildColumns(rows, display.groupBy, selectedId, watchlistOf),
    [rows, display.groupBy, selectedId, watchlistOf],
  )

  // Hidden columns are remembered in the Display settings.
  const columnVisibility: VisibilityState = Object.fromEntries(display.hidden.map(id => [id, false]))
  const onColumnVisibilityChange = (next: VisibilityState) => {
    const hidden = (Object.keys(next) as ColumnId[]).filter(id => next[id] === false)
    onDisplayChange({ ...display, hidden })
  }

  const byAppFilter = columnFilters.find(f => f.id === "app")?.value as DataTableFilterValue | undefined
  const filteredApps = typeof byAppFilter === "object" && byAppFilter.kind === "options" && byAppFilter.op !== "is not"
    ? byAppFilter.values : undefined

  return (
    <GroupedDataTable<Finding>
      rows={rows}
      columns={columns}
      groupRows={visible => groupRows(visible, display.groupBy, filteredApps)}
      noun={["finding", "findings"]}
      toolbarStart={<DisplayMenu value={display} onChange={onDisplayChange} />}
      search={search}
      onSearchChange={onSearchChange}
      searchPlaceholder="Search findings…"
      globalFilterFn={watchlistOf ? searchEverywhereFn : searchFn}
      columnFilters={columnFilters}
      onColumnFiltersChange={onColumnFiltersChange}
      columnVisibility={columnVisibility}
      onColumnVisibilityChange={onColumnVisibilityChange}
      collapsed={collapsed}
      onCollapsedChange={onCollapsedChange}
      checked={checked}
      onCheckedChange={onCheckedChange}
      onRowClick={onSelect}
      selectionActions={selectionActions}
      empty={rows.length === 0
        ? "Nothing to show yet. Findings appear here once a run groups them."
        : "No findings match this search or these filters."}
    />
  )
}
