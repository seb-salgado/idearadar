"use client"

import { useLayoutEffect, useRef, useState } from "react"
import { descriptionColumn, NameHeader, reviewsColumn } from "@/components/table-columns"
import { FLUID_WIDTHS } from "@/lib/fit"
import { DataTable, DataTableColumnHeader, useDataTable, type ColumnDef } from "@/components/ui/data-table"
import type { Finding } from "@/lib/types"

/** The Findings tab during a loop's first run: the findings table's own
 *  columns, with rows waiting. */

const ROWS = 8
const NONE: Finding[] = []
const UNPINNED = { left: [], right: [] }
const REVIEWS = 96, UPDATED = 100, DESCRIPTION = 110
/** The box is 8px in on both sides, and the names start 28px after that, where
 *  the finished table has its boxes. */
const AROUND = 16 + 28

const COLUMNS: ColumnDef<Finding, unknown>[] = [
  { id: "name", accessorFn: r => r.name, header: ({ column }) => <NameHeader column={column} />, meta: { label: "Unmet need" } },
  { id: "app", accessorFn: r => r.apps.length, header: ({ column }) => <DataTableColumnHeader column={column} title="Found in" />, meta: { label: "Found in" } },
  reviewsColumn<Finding>(),
  descriptionColumn<Finding>(),
  { id: "date", accessorFn: r => r.updated_at ?? "", header: ({ column }) => <DataTableColumnHeader column={column} title="Updated" />, meta: { label: "Updated" } },
]

export function FirstRun() {
  "use no memo"
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const el = box.current!
    const read = () => setWidth(el.clientWidth)
    read()
    const observer = new ResizeObserver(read)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const { name, app } = FLUID_WIDTHS
  const fixed = REVIEWS + UPDATED
  const room = Math.max(width - AROUND - fixed, name.floor + app.floor + DESCRIPTION)
  const share = Math.min(1, (room - DESCRIPTION - name.floor - app.floor) / (name.ideal - name.floor + app.ideal - app.floor))
  const names = Math.floor(name.floor + (name.ideal - name.floor) * share)
  const apps = Math.floor(app.floor + (app.ideal - app.floor) * share)

  const table = useDataTable<Finding>({
    data: NONE, columns: COLUMNS, pageSize: ROWS, onColumnSizingChange: () => {},
    state: {
      columnPinning: UNPINNED,
      columnSizing: { name: names, app: apps, mentions: REVIEWS, description: room - names - apps, date: UPDATED },
    },
  })
  return (
    <div ref={box} aria-busy className="min-w-0 flex-1 overflow-auto pt-3 pb-3">
      <p className="sr-only">Loading findings</p>
      {width > 0 && (
        <div
          inert style={{ width: room + fixed + AROUND }}
          className="pr-2 pl-9 [&_.ff-fade-l]:opacity-0 [&_.ff-fade-r]:opacity-0 [&_[data-slot=skeleton]]:bg-active [&_tbody_tr:last-child>*]:border-b-transparent!"
        >
          <DataTable<Finding> table={table} cellAlign="center" resizeColumns loading loadingRows={ROWS} />
        </div>
      )}
    </div>
  )
}
