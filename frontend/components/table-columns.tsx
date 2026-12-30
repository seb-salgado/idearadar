"use client"

import type { ReactNode } from "react"
import type { Column } from "@tanstack/react-table"
import { DataTableColumnHeader, type ColumnDef } from "@/components/ui/data-table"
import { OpportunityPotentialBadge, SCORE_COLORS } from "@/components/opportunity-potential-badge"
import { SCORE_LABELS, SCORE_TIERS, scoreLabel } from "@/lib/opportunity-score"
import { fontWeights } from "@/lib/font-weight"

/**
 * Pieces of the Findings table: the name cell, the potential group label, and
 * the Potential, Reviews and Description columns.
 */

/** A potential group's header label: the badge alone ("Medium"), the user
 *  2026-12-17: "Opportunity potential" before every badge was noise. The
 *  header still says it in words to screen readers (scoreGroupName). */
export function ScoreGroupLabel({ score }: { score: number | null }) {
  // Pulled left by the badge's own side padding (default size, px-2.5), so
  // its label text, not its fill, sits on edge 2 with the names ("align the text of the table with the text of the tag").
  return (
    <span className="-ml-2.5 inline-flex">
      <OpportunityPotentialBadge score={score} />
    </span>
  )
}

/** A potential group's name in words, for its header's accessible name. */
export function scoreGroupName(score: number | null): string {
  return `Potential: ${scoreLabel(score)}`
}

/** The "Unmet need" header, on the same edge as the names under it and
 *  the group labels (grouped-data-table.tsx). */
export function NameHeader<Row>({ column }: { column: Column<Row, unknown> }) {
  return <DataTableColumnHeader column={column} title="Unmet need" />
}

/** The "Unmet need" cell. A finding with new 1–3★ reviews since you last
 *  looked is unread: its whole row is semibold (data-unread, styled in
 *  grouped-data-table.tsx), read rows regular (email's unread convention),
 *  so nothing sits in front of a name and every name starts on one edge.
 *  Bold means only that: the row whose side panel is open is marked by a
 *  row fill instead (data-open-row, styled there too). Opening the
 *  row is the row's own click, Enter or Space: DataTable makes the rows
 *  the tab stops. Always one line, in a column as wide as the longest name
 *  (lib/fit.ts). */
export function NameCell({ isNew, open, children }: { isNew: boolean; open: boolean; children: ReactNode }) {
  return (
    <span
      data-open-row={open || undefined}
      data-unread={isNew || undefined}
      className="capitalize text-foreground"
      style={{ fontVariationSettings: isNew ? fontWeights.semibold : fontWeights.normal }}
    >
      {isNew && <span className="sr-only">New reviews since you last looked. </span>}
      {children}
    </span>
  )
}

/** Strongest first in the filter's options, as in the groups. */
const POTENTIAL_OPTIONS = [
  ...SCORE_TIERS.map(tier => ({ value: SCORE_LABELS[tier], color: SCORE_COLORS[tier] })),
  { value: "Unscored", color: "gray" as const },
]

export function potentialColumn<Row extends { score: number | null }>(): ColumnDef<Row, unknown> {
  return {
    id: "score",
    // Filters by its label; sorts by the score underneath, so High sorts
    // above Medium instead of alphabetically.
    accessorFn: r => scoreLabel(r.score),
    sortingFn: (a, b) => (a.original.score ?? 0) - (b.original.score ?? 0),
    header: ({ column }) => <DataTableColumnHeader column={column} title="Potential" />,
    cell: ({ row }) => <OpportunityPotentialBadge score={row.original.score} />,
    // As wide as "Very High", its widest badge, and never less, dragged or
    // short of room. Set here because the column often arrives after the
    // others were measured (Group by App), and DataTable then gives it 166.
    size: 100, minSize: 100,
    meta: { label: "Potential", filter: { type: "options", options: POTENTIAL_OPTIONS } },
  }
}

export function reviewsColumn<Row extends { review_count: number }>(): ColumnDef<Row, unknown> {
  return {
    id: "mentions",
    accessorFn: r => r.review_count,
    header: ({ column }) => <DataTableColumnHeader column={column} title="Reviews" />,
    cell: ({ row }) => <span className="tabular-nums">{row.original.review_count}</span>,
    // Its header with the sort arrow. Unset, shown again from the Columns menu
    // it would get DataTable's 166.
    size: 96,
    meta: { label: "Reviews", filter: "number" },
  }
}

export function descriptionColumn<Row extends { description: string }>(): ColumnDef<Row, unknown> {
  return {
    id: "description",
    accessorFn: r => r.description,
    header: "Description",
    enableSorting: false,
    cell: ({ row }) => <span className="text-muted-foreground">{row.original.description}</span>,
    // Takes the width the others leave, cut to one line.
    meta: { label: "Description", lines: 1, className: "w-full", filter: "text" },
  }
}
