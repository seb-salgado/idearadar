"use client"

import {
  useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject,
} from "react"
import { flushSync } from "react-dom"
import { IconChevronRight } from "@tabler/icons-react"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { Badge } from "@/components/ui/badge"
import {
  DataTable, DataTableFilterChips, DataTableFilters, DataTableSearch, DataTableSelectionBar,
  DataTableViewOptions, selectColumn, useDataTable,
  type ColumnDef,
} from "@/components/ui/data-table"
import type { CommandMenuItemData } from "@/components/ui/command-menu"
import type {
  ColumnFiltersState, ColumnOrderState, ColumnPinningState, ColumnSizingState, FilterFn,
  RowSelectionState, SortingState, Updater, VisibilityState,
} from "@tanstack/react-table"
import { cn } from "@/lib/utils"
import { idsAcross, isSelectAll } from "@/lib/select-all"
import { focusRing } from "@/lib/focus-ring"
import { fontWeights } from "@/lib/font-weight"
import { spring } from "@/lib/springs"
import { typeClass } from "@/lib/type-scale"
import { fitWidths, FLUID_WIDTHS, REST_WIDTH, type FluidId } from "@/lib/fit"

/**
 * The Findings tab's grouped table, on Fluid's
 * DataTable (chat 2026-11-23): a toolbar, then one collapsible section per
 * group, each its own DataTable with its own header row.
 *
 * DataTable has no grouped sections, so the groups are separate tables that
 * act as one:
 * - One "master" table over every row holds what the whole view shares: the
 *   search, the filters, the visible columns and the selection. The toolbar
 *   parts and the selection bar read it; it never renders rows itself.
 * - Each group's table gets the rows the master's search and filters leave in
 *   that group, and shares the sort, the column widths, order, pinning and
 *   wrapping, the sideways scroll and the selection with the others. So a sort
 *   or a resized column in one group applies to every group, and the columns
 *   line up from group to group.
 */

/** One section of the table. `key` is also its collapse key. */
export interface TableGroup<Row> {
  key: string
  /** What the section's header says between the chevron and the count. */
  label: ReactNode
  /** The label in words, for the header's accessible name, which is
   *  "<name>, <count> <noun>": "Potential: Medium, 3 findings". */
  name: string
  items: Row[]
}

/** Fields that keep their own keys: ⌘A selects the text typed in them. */
const FIELD = "input:not([type=checkbox], [type=radio]), textarea, select, [contenteditable=true]"
/** Menus, dialogs and the other popups, whose keys are theirs. */
const POPUP = "[role=dialog], [role=alertdialog], [role=menu], [role=listbox]"
/** The side panel (side-peek.tsx), which opens over the table. */
const SIDE_PANEL = "aside"

/** On screen, not just in the page: a new chat's prompt list stays mounted,
 *  hidden, behind a loop. */
const popupOpen = () => Array.from(document.querySelectorAll(POPUP)).some(el => el.checkVisibility())

/** Whether the reader is in the side panel: focus, the pointer or some
 *  selected text is there. */
function inSidePanel() {
  const panel = document.querySelector(SIDE_PANEL)
  if (!panel) return false
  const text = window.getSelection()
  return panel.contains(document.activeElement) || panel.matches(":hover")
    || (!!text && !text.isCollapsed && panel.contains(text.anchorNode))
}

/** A group's table's own sideways scroll box. */
const TABLE_SCROLLER = "[data-slot=scroll-area-viewport]"

/** Shown on every group's table: tall enough that nothing pages. */
const ALL_ROWS = 10_000

/** A setter that takes TanStack's updater (a value, or a function of the old one). */
type Setter<T> = (updater: Updater<T>) => void

interface Shared {
  sorting: SortingState
  setSorting: Setter<SortingState>
  columnSizing: ColumnSizingState
  setColumnSizing: Setter<ColumnSizingState>
  columnOrder: ColumnOrderState
  setColumnOrder: Setter<ColumnOrderState>
  columnPinning: ColumnPinningState
  setColumnPinning: Setter<ColumnPinningState>
  columnVisibility: VisibilityState
  setColumnVisibility: Setter<VisibilityState>
  rowSelection: RowSelectionState
  setRowSelection: Setter<RowSelectionState>
}

function resolve<T>(updater: Updater<T>, old: T): T {
  return typeof updater === "function" ? (updater as (old: T) => T)(old) : updater
}

/**
 * The two left edges everything here lines up on, in px from the main
 * area's left ("one left edge for everything"):
 *
 * Edge 1, 16px (PAGE_INSET): the first tab's label (loop-tabs.tsx, px-4),
 * the toolbar's Filter icon (its button hangs 10px outside, as the tab's hover box does), each
 * group's chevron, and the rows' selection boxes. The group bars and the tables sit 8px in (px-2,
 * BOX_INSET), so the chevron is 8px into its bar (pl-2) and DataTable's box
 * 8px into its column (selectColumn's pl-2).
 *
 * Edge 2, 44px: the group's label (its potential badge or app), the Unmet
 * need header and every row's name. A row's name starts at
 *   8 (BOX_INSET) + 28 (the select column) + 8 (the next column's pl-2) = 44,
 * the header's label the same way, and the group's label at
 * 16 + 14 (chevron) + 14 (ml-3.5) = 44. (No unread dot in front of names
 * since 2026-12-17: unread is a semibold name.)
 */
const BOX_INSET = 8

/** Under the last row, in px: LIST_END the gap above the first group (each
 *  section's pt-3), BAR_ROOM while rows are ticked, room for the floating
 *  selection bar (the bar is 44px, 20px off the box's bottom). Never held with
 *  nothing ticked: it reads as a broken bottom margin. */
const LIST_END = 12
const BAR_ROOM = 80

/** Each group's table sits BOX_INSET in from both sides of the box. */
const GROUP_TABLE_INSET = BOX_INSET * 2

const isFluid = (id: string): id is FluidId => id in FLUID_WIDTHS

/** A name's cell beyond its text: 8px each side, and the column's resize edge. */
const NAME_PADDING = 24

export function GroupedDataTable<Row extends { id: number }>({
  rows, columns, groupRows, noun, toolbarStart,
  search, onSearchChange, searchPlaceholder, globalFilterFn,
  columnFilters, onColumnFiltersChange, columnVisibility, onColumnVisibilityChange,
  collapsed, onCollapsedChange, checked, onCheckedChange,
  onRowClick, selectionActions, empty, rootRef,
}: {
  /** Every row, before the search and the filters. */
  rows: Row[]
  /** The data columns, first the name. The selection column is added here. */
  columns: ColumnDef<Row, unknown>[]
  /** The rows the search and filters leave, as sections, top to bottom. A row
   *  can be in more than one, and is then ticked and opened in all of them. */
  groupRows: (visible: Row[]) => TableGroup<Row>[]
  /** What a row is, singular then plural: the group headers' counts and
   *  the result count read out to screen readers. */
  noun: readonly [string, string]
  /** Between Filter and Columns on the left (Findings' Group). */
  toolbarStart?: ReactNode
  search: string
  onSearchChange: (search: string) => void
  searchPlaceholder: string
  /** How the search matches a row. Defaults to text in any column. */
  globalFilterFn?: FilterFn<Row>
  columnFilters: ColumnFiltersState
  onColumnFiltersChange: (filters: ColumnFiltersState) => void
  columnVisibility: VisibilityState
  onColumnVisibilityChange: (visibility: VisibilityState) => void
  /** Keys of the collapsed groups. */
  collapsed: Set<string>
  onCollapsedChange: (collapsed: Set<string>) => void
  /** Ids of the rows ticked for an action. */
  checked: Set<number>
  onCheckedChange: (checked: Set<number>) => void
  onRowClick: (row: Row) => void
  /** The selection bar's actions (⌘K), for the ticked rows in table order. */
  selectionActions: (rows: Row[]) => CommandMenuItemData[]
  /** Said in place of the groups when there are none. */
  empty: ReactNode
  /** The box holding the groups, for a caller that looks rows up in it. */
  rootRef?: React.RefObject<HTMLDivElement | null>
}) {
  "use no memo"
  // What every group's table shares, beside what page.tsx controls.
  const [sorting, setSorting] = useState<SortingState>([])
  const [columnSizing, setColumnSizing] = useState<ColumnSizingState>({})
  const [columnOrder, setColumnOrder] = useState<ColumnOrderState>([])
  const [columnPinning, setColumnPinning] = useState<ColumnPinningState>({ left: [], right: [] })

  // The selection lives in page.tsx as row ids; TanStack keys it by row id.
  const rowSelection = useMemo<RowSelectionState>(
    () => Object.fromEntries(Array.from(checked, id => [String(id), true])),
    [checked],
  )
  const setRowSelection: Setter<RowSelectionState> = updater => {
    const next = resolve(updater, rowSelection)
    onCheckedChange(new Set(Object.keys(next).filter(id => next[id]).map(Number)))
  }

  const shared: Shared = {
    sorting, setSorting: u => setSorting(old => resolve(u, old)),
    columnSizing, setColumnSizing: u => setColumnSizing(old => resolve(u, old)),
    columnOrder, setColumnOrder: u => setColumnOrder(old => resolve(u, old)),
    columnPinning, setColumnPinning: u => setColumnPinning(old => resolve(u, old)),
    columnVisibility,
    setColumnVisibility: u => onColumnVisibilityChange(resolve(u, columnVisibility)),
    rowSelection, setRowSelection,
  }

  const allColumns = useMemo(() => [selectColumn<Row>(), ...columns], [columns])

  const master = useDataTable<Row>({
    data: rows,
    columns: allColumns,
    getRowId: r => String(r.id),
    pageSize: ALL_ROWS,
    ...(globalFilterFn ? { globalFilterFn } : {}),
    state: {
      globalFilter: search,
      columnFilters,
      columnVisibility,
      columnOrder,
      columnPinning,
      rowSelection,
    },
    onGlobalFilterChange: u => onSearchChange(String(resolve(u, search) ?? "")),
    onColumnFiltersChange: u => onColumnFiltersChange(resolve(u, columnFilters)),
    onColumnVisibilityChange: shared.setColumnVisibility,
    onColumnOrderChange: shared.setColumnOrder,
    onColumnPinningChange: shared.setColumnPinning,
    onRowSelectionChange: setRowSelection,
  })

  // Wrap text (the Columns menu) is kept by the master, and each group's table
  // only knows its own: it reaches them as the columns' own line counts.
  const { columnLines } = master
  const groupColumns = useMemo(() => allColumns.map(def => {
    const lines = def.id ? columnLines[def.id] : undefined
    return lines === undefined ? def : { ...def, meta: { ...def.meta, lines } }
  }), [allColumns, columnLines])

  const visible = master.getFilteredRowModel().rows.map(r => r.original)
  const groups = groupRows(visible)

  // The selection bar centers itself on the master's box, which DataTable
  // would register; this table renders no DataTable of its own, so the box
  // holding every group stands in for it.
  const ownRoot = useRef<HTMLDivElement>(null)
  const root = rootRef ?? ownRoot
  useLayoutEffect(() => {
    master._registerRoot(() => root.current)
  }, [master, root])

  // ⌘A picks every row the search and filters leave, in every group, folded
  // ones too. Left to the tables, the one under the pointer answers and picks
  // its own rows alone, since each group is a table of its own.
  const onSelectAll = useEffectEvent((e: KeyboardEvent) => {
    if (e.defaultPrevented || !isSelectAll(e)) return
    if (e.target instanceof Element && e.target.closest(`${FIELD}, ${POPUP}`)) return
    // Never a single group's, even where the browser gets the key.
    e.stopImmediatePropagation()
    if (inSidePanel()) return
    // The page's text stays unselected, also with a menu open (focus can
    // rest on its button) or no rows to pick.
    e.preventDefault()
    if (popupOpen()) return
    onCheckedChange(idsAcross(groups))
    // The row under the pointer takes focus, as the tables do it, so X can
    // untick it next ("all but this one") and the arrows go on from there.
    const row = "tbody tr[data-row-id]"
    if (document.activeElement?.closest(row)) return
    root.current?.querySelector<HTMLElement>(`${row}:hover`)?.focus({ preventScroll: true })
  })
  // Escape clears the selection from wherever ⌘A was pressed. The tables only
  // answer it from a row (focused or under the pointer) and the selection bar
  // from itself; both mark the key as handled, and then this leaves it alone.
  const onEscape = useEffectEvent((e: KeyboardEvent) => {
    if (e.key !== "Escape" || e.defaultPrevented || e.isComposing || checked.size === 0) return
    if (e.target instanceof Element && e.target.closest(`${FIELD}, ${POPUP}, ${SIDE_PANEL}`)) return
    if (popupOpen()) return
    e.preventDefault()
    master.resetRowSelection()
  })
  // ⌘A has to be heard before the tables, which listen on the window's capture
  // phase from an effect. A layout effect runs before those, so this listener
  // is first. Escape is heard after them, but on the document, before the
  // window, where the side panel would take it as its own cue to close.
  useLayoutEffect(() => {
    window.addEventListener("keydown", onSelectAll, true)
    document.addEventListener("keydown", onEscape)
    return () => {
      window.removeEventListener("keydown", onSelectAll, true)
      document.removeEventListener("keydown", onEscape)
    }
  }, [])

  // Unmet need, Found in and Description share the box's width (fitWidths),
  // worked out again whenever the box changes width: the window, the side
  // panel opening. Laid over the sizing rather than stored in it, so it
  // follows the box in the same render. DataTable reads every other
  // column's width from its content first; until it has, the sizing is
  // empty and nothing is laid over it, since sizing there before then would
  // stop DataTable from reading them at all. Once a column is dragged (or
  // stepped with the keys), the widths shown become the reader's own and
  // stay as they are.
  const [boxWidth, setBoxWidth] = useState(0)
  useLayoutEffect(() => {
    const el = root.current
    if (!el) return
    // At once, before the paint: a frame late, the sidebar opening pushed
    // Updated past the edge of a box that was already narrower.
    const observer = new ResizeObserver(() => flushSync(() => setBoxWidth(el.clientWidth)))
    observer.observe(el)
    return () => observer.disconnect()
  }, [root])
  // The longest name on one line, read from a hidden copy of them all: every
  // row, so a search or a folded group doesn't move the columns.
  const namesRef = useRef<HTMLDivElement>(null)
  const [longestName, setLongestName] = useState(0)
  useLayoutEffect(() => {
    const el = namesRef.current
    if (!el) return
    const read = () => setLongestName(el.offsetWidth)
    read()
    // Again when the rows change, or the font lands.
    const observer = new ResizeObserver(read)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  const [sizedByReader, setSizedByReader] = useState(false)
  let shownSizing = columnSizing
  if (!sizedByReader && boxWidth > 0 && Object.keys(columnSizing).length > 0) {
    const visibleIds = master.getVisibleLeafColumns().map(c => c.id)
    const fluid = visibleIds.filter(isFluid)
    if (fluid.length) {
      const others = visibleIds
        .filter(id => !isFluid(id) && id !== REST_WIDTH.id)
        .reduce((sum, id) => sum + (Math.max(columnSizing[id] ?? master.getColumn(id)?.getSize() ?? 0, master.getColumn(id)?.columnDef.minSize ?? 0)), 0)
      const fitted = fitWidths(boxWidth - GROUP_TABLE_INSET - others, fluid, visibleIds.includes(REST_WIDTH.id), longestName + NAME_PADDING)
      shownSizing = { ...columnSizing, ...fitted }
    }
  }
  // Pressed on a resize handle: the widths on screen become the sizing, in
  // this same event, before the handle's own handler reads them.
  const takeOverSizing = (e: React.SyntheticEvent) => {
    if (sizedByReader || !(e.target as Element).closest("[data-resize-handle]")) return
    setColumnSizing(shownSizing)
    setSizedByReader(true)
  }
  shared.columnSizing = shownSizing

  // Too narrow for its columns, each group's table scrolls sideways in a box of
  // its own: they move as one, so the columns stay lined up. (Scrolls don't
  // bubble, but they can be heard on the way down.)
  const scrollX = useRef(0)
  const onScrollCapture = (e: React.UIEvent) => {
    const from = e.target as HTMLElement
    if (!from.matches(TABLE_SCROLLER) || from.scrollLeft === scrollX.current) return
    scrollX.current = from.scrollLeft
    root.current?.querySelectorAll(TABLE_SCROLLER).forEach(el => { el.scrollLeft = from.scrollLeft })
  }

  // From the end of the list, the row just ticked would sit under the bar that
  // came up with it: the list scrolls the new room into view.
  const barUp = checked.size > 0
  const wasBarUp = useRef(barUp)
  const reduceMotion = useReducedMotion()
  useLayoutEffect(() => {
    const el = root.current
    const cameUp = barUp && !wasBarUp.current
    wasBarUp.current = barUp
    if (!cameUp || !el) return
    const toEnd = el.scrollHeight - el.clientHeight - el.scrollTop
    if (toEnd > 0 && toEnd <= BAR_ROOM - LIST_END + 1) {
      el.scrollTo({ top: el.scrollHeight, behavior: reduceMotion ? "auto" : "smooth" })
    }
  }, [barUp, root, reduceMotion])

  // The bar's actions get the ticked rows in the order the table shows them,
  // so a download reads top to bottom like the table.
  // Grouped by app, a row can be in several groups: its first place counts.
  const order = new Map(groups.flatMap(g => g.items).map((r, i) => [r.id, i] as const).reverse())
  const inTableOrder = (picked: Row[]) =>
    [...picked].sort((a, b) => (order.get(a.id) ?? Infinity) - (order.get(b.id) ?? Infinity))

  // How many rows the search and filters leave, said to screen readers
  // only: the tab already shows the total, so the toolbar shows no count
  // "17 findings", or "5 of 17 findings" when narrowed.
  const plural = (n: number) => (n === 1 ? noun[0] : noun[1])
  const resultCount = visible.length === rows.length
    ? `${rows.length} ${plural(rows.length)}`
    : `${visible.length} of ${rows.length} ${plural(rows.length)}`

  return (
    <div className="flex flex-col flex-1 overflow-hidden">
      {/* Airtable's view bar: the view's tools on the
          left, named (Filter, Group, Columns), search alone on the
          right. Their names are 13px like the rows (smaller
          text is out), in the tabs' 32px hover boxes. */}
      <Toolbar
        tools={
          <>
            <DataTableFilters table={master} align="start" labelled />
            {toolbarStart}
            <DataTableViewOptions table={master} labelled />
            <span aria-live="polite" className="sr-only">{resultCount}</span>
          </>
        }
        chips={<DataTableFilterChips table={master} className="pl-0 pb-2" />}
        search={<DataTableSearch table={master} placeholder={searchPlaceholder} />}
      />

      {/* `relative` keeps absolutely placed pieces (Base UI's hidden
          checkbox inputs) inside this scroll box. Without it they hang below
          <main>, which then scrolls the top bar away when a box takes focus.
          Under the last row: LIST_END, or BAR_ROOM while rows are ticked. */}
      <div
        ref={root}
        className="relative flex-1 overflow-y-auto"
        style={{ paddingBottom: barUp ? BAR_ROOM : LIST_END }}
        onPointerDownCapture={takeOverSizing}
        onKeyDownCapture={takeOverSizing}
        onScrollCapture={onScrollCapture}
      >
        <div aria-hidden className="invisible absolute size-0 overflow-hidden">
          {/* Semibold, a name's widest: opening a finding doesn't move the columns. */}
          <div
            ref={namesRef}
            className={cn(typeClass("body"), "w-max whitespace-nowrap capitalize")}
            style={{ fontVariationSettings: fontWeights.semibold }}
          >
            {master.getCoreRowModel().rows.map(r => <div key={r.id}>{r.getValue<string>("name")}</div>)}
          </div>
        </div>
        {groups.length === 0 && (
          <p className={cn(typeClass("body"), "py-12 text-center text-muted-foreground")}>{empty}</p>
        )}
        {groups.map(group => (
          <GroupSection
            key={group.key}
            group={group}
            noun={noun}
            columns={groupColumns}
            shared={shared}
            scrollX={scrollX}
            collapsed={collapsed.has(group.key)}
            onToggle={() => {
              const next = new Set(collapsed)
              if (next.has(group.key)) next.delete(group.key); else next.add(group.key)
              onCollapsedChange(next)
            }}
            onRowClick={onRowClick}
          />
        ))}
      </div>

      <DataTableSelectionBar
        table={master}
        actions={picked => selectionActions(inTableOrder(picked.map(r => r.original)))}
        placeholder={`Act on ${checked.size} ${checked.size === 1 ? noun[0] : noun[1]}…`}
      />
    </div>
  )
}

/** The gap between the toolbar's parts, and the least the search needs beside
 *  the chips: its button, or a field still wide enough to read. */
const BAR_GAP = 4
const SEARCH_CLOSED = 32
const SEARCH_OPEN = 160

/** The toolbar: tools, filter chips, search, on one line. 48px with its bottom
 *  border, like the tab row above it: the line is 47px and the border the
 *  48th. The chips drop to a line of their own only when they don't fit
 *  beside the rest, so adding a filter doesn't push the table down. They are
 *  one element in both places (a move would close the chip's open menu), so
 *  whether they fit is measured, before paint.
 *
 *  Icons, not buttons, sit on the page's edges: a button has 10px
 *  before its icon (6 + 10 = 16) and 8px around a lone one (8 + 8 = 16). */
function Toolbar({ tools, chips, search }: { tools: ReactNode; chips: ReactNode; search: ReactNode }) {
  const bar = useRef<HTMLDivElement>(null)
  const toolsRef = useRef<HTMLDivElement>(null)
  const chipsRef = useRef<HTMLDivElement>(null)
  const [below, setBelow] = useState(false)
  // No dependencies: a filter added or removed brings other chips to watch.
  useLayoutEffect(() => {
    const el = bar.current
    if (!el || !toolsRef.current || !chipsRef.current) return
    const items = chipsRef.current.querySelectorAll<HTMLElement>("[data-reveal-item]:not([data-motion-pop-id])")
    const field = el.querySelector("[data-slot=data-table-search]")
    const read = () => {
      const { paddingLeft, paddingRight } = getComputedStyle(el)
      const room = el.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight)
      const open = !!field?.querySelector("input:not([aria-hidden])")
      const chipsWidth = Array.from(items).reduce((sum, item) => sum + item.offsetWidth + BAR_GAP, 0)
      setBelow(items.length > 0
        && toolsRef.current!.offsetWidth + chipsWidth + BAR_GAP + (open ? SEARCH_OPEN : SEARCH_CLOSED) > room)
    }
    read()
    const observer = new ResizeObserver(read)
    for (const part of [el, field, ...items]) if (part) observer.observe(part)
    return () => observer.disconnect()
  })
  return (
    <div ref={bar} className="flex shrink-0 flex-wrap items-center gap-x-1 border-b border-border pl-1.5 pr-2">
      <div ref={toolsRef} className="flex h-[47px] shrink-0 items-center gap-1">{tools}</div>
      {/* On the line, 32px whatever the chips' own height is as they come and
          go, so they don't ride up and down. Below, on edge 1. */}
      <div ref={chipsRef} className={below ? "order-last basis-full pl-2.5" : "h-8 shrink-0"}>{chips}</div>
      <div className="flex min-w-0 flex-1 justify-end">{search}</div>
    </div>
  )
}

/** A group's header: a chevron that folds it, its label and its count. A
 *  full-width filled bar, as Linear's grouped issue list draws
 *  its status groups, so the sections stand apart from the rows under them,
 *  which have no fill. The bar spans the table's own width (both sit
 *  BOX_INSET in); the chevron starts on edge 1 with the rows' boxes, the
 *  label on edge 2 with the names (see BOX_INSET). Clicking anywhere on the
 *  bar folds it: the button fills the bar and takes --hover / --active over
 *  the bar's fill, like a ghost Button on a surface. The rows open and close
 *  as the Run log does (Fluid's accordion): height on the fast spring, the
 *  fade ahead of it. Only on a click: groups already open are drawn at rest. */
function GroupSection<Row extends { id: number }>({
  group, noun, columns, shared, scrollX, collapsed, onToggle, onRowClick,
}: {
  group: TableGroup<Row>
  noun: readonly [string, string]
  columns: ColumnDef<Row, unknown>[]
  shared: Shared
  scrollX: RefObject<number>
  collapsed: boolean
  onToggle: () => void
  onRowClick: (row: Row) => void
}) {
  const reduceMotion = useReducedMotion()
  const count = group.items.length
  return (
    <section className="pt-3">
      <h3 className="px-2">
        {/* Barely a fill, so the tags on it keep their edge. */}
        <div className="rounded-lg bg-foreground/[0.03]">
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={!collapsed}
            // The label is a badge alone, so the header says in words what
            // it groups and how many: "Potential: Medium, 3
            // findings". Also the h3's name.
            aria-label={`${group.name}, ${count} ${count === 1 ? noun[0] : noun[1]}`}
            className={cn(
              "flex h-9 w-full items-center rounded-lg px-2 text-foreground",
              typeClass("body"),
              "transition-colors duration-80 hover:bg-hover active:bg-active",
              focusRing,
            )}
            style={{ fontVariationSettings: fontWeights.semibold }}
          >
            <IconChevronRight
              size={14}
              strokeWidth={1.75}
              aria-hidden
              className={cn("shrink-0 text-muted-foreground transition-transform duration-80", !collapsed && "rotate-90")}
            />
            {/* ml-3.5: from the chevron's end (30px) to edge 2 (44px). */}
            <span className="ml-3.5 flex min-w-0 items-center gap-1.5">
              {group.label}
              <Badge variant="count" size="compact">{count}</Badge>
            </span>
          </button>
        </div>
      </h3>
      <AnimatePresence initial={false}>
        {!collapsed && (
          <motion.div
            className="overflow-hidden"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0, transition: reduceMotion ? { duration: 0 } : { ...spring.fast.exit, opacity: { duration: 0.04 } } }}
            transition={reduceMotion ? { duration: 0 } : { ...spring.fast, opacity: { duration: 0.06 } }}
          >
            <GroupTable items={group.items} columns={columns} shared={shared} scrollX={scrollX} onRowClick={onRowClick} />
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}

/** One group's DataTable: its own rows, everything else shared. */
function GroupTable<Row extends { id: number }>({
  items, columns, shared, scrollX, onRowClick,
}: {
  items: Row[]
  columns: ColumnDef<Row, unknown>[]
  shared: Shared
  /** How far the other groups are scrolled sideways. */
  scrollX: RefObject<number>
  onRowClick: (row: Row) => void
}) {
  "use no memo"
  const table = useDataTable<Row>({
    data: items,
    columns,
    getRowId: r => String(r.id),
    pageSize: ALL_ROWS,
    state: {
      sorting: shared.sorting,
      columnSizing: shared.columnSizing,
      columnOrder: shared.columnOrder,
      columnPinning: shared.columnPinning,
      columnVisibility: shared.columnVisibility,
      rowSelection: shared.rowSelection,
    },
    onSortingChange: shared.setSorting,
    onColumnSizingChange: shared.setColumnSizing,
    onColumnOrderChange: shared.setColumnOrder,
    onColumnPinningChange: shared.setColumnPinning,
    onColumnVisibilityChange: shared.setColumnVisibility,
    onRowSelectionChange: shared.setRowSelection,
  })
  // Unfolded, or back from a filter, beside groups already scrolled sideways.
  const box = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const scroller = box.current?.querySelector(TABLE_SCROLLER)
    if (scroller) scroller.scrollLeft = scrollX.current
  }, [scrollX])
  return (
    // The row rules start under the names' text, edge 2 (the select column
    // draws none; the name column's rule starts past its 8px pl-2), and end
    // on the page's right edge, 8px short of the last cell's: past any text
    // in it, which stops at the cell's 12px px-3. Both ends are background lines, so they can be shorter than
    // their cells, and go under the hover fill like the rest of the rule.
    <div
      ref={box}
      className={cn(
        "px-2",
        "[&_tr>*:nth-child(2)]:border-b-transparent! [&_tr>*:last-child]:border-b-transparent!",
        "[&_tr>*:nth-child(2)]:bg-no-repeat [&_tr>*:last-child]:bg-no-repeat",
        "[&_tr>*:nth-child(2)]:[background-origin:border-box] [&_tr>*:last-child]:[background-origin:border-box]",
        "[&_tr>*:nth-child(2)]:[background-position:right_bottom] [&_tr>*:nth-child(2)]:[background-size:calc(100%-8px)_1px]",
        "[&_tr>*:last-child]:[background-position:left_bottom] [&_tr>*:last-child]:[background-size:calc(100%-8px)_1px]",
        // Their color is --row-rule (globals.css), a registered color, so these
        // two ends fade back after the hover fill with the cells between them.
        // Switched as an image they popped, and the line came back in pieces.
        "[&_tr>*:nth-child(2)]:[background-image:linear-gradient(var(--row-rule),var(--row-rule))]",
        "[&_tr>*:last-child]:[background-image:linear-gradient(var(--row-rule),var(--row-rule))]",
        "[&_tr>*:nth-child(2)]:[--row-rule:var(--border)] [&_tr>*:last-child]:[--row-rule:var(--border)]",
        "[&_tr>*:nth-child(2)]:[transition-property:color,border-color,--row-rule] [&_tr>*:last-child]:[transition-property:color,border-color,--row-rule]",
        "[&_tr[data-under-highlight]>*:nth-child(2)]:[--row-rule:transparent] [&_tr[data-under-highlight]>*:last-child]:[--row-rule:transparent]",
        // Under a ticked row's fill too, where the other cells' rules go.
        "[&_tbody_tr[data-state=selected]>td]:bg-none! [&_tbody_tr:has(+tr[data-state=selected])>td]:bg-none!",
        // DataTable darkens a selected row's two ends to make up for its scroll
        // fade, but only a table with pinned columns loads the style that hides
        // them at rest. Ours have none pinned.
        "[&_.ff-fade-l]:opacity-0 [&_.ff-fade-r]:opacity-0",
        // No rule under the last row: rules separate rows, and what follows is
        // the next group's bar.
        "[&_tbody_tr:last-child>*]:border-b-transparent! [&_tbody_tr:last-child>*]:bg-none!",
        // An unread row (new 1–3★ reviews since you last looked) is semibold
        // in every cell, Fluid's semibold axis values (lib/font-weight.ts).
        // Badges pin their own regular weight, so tags stay regular.
        "[&_tbody_tr:has([data-unread])>td]:[font-variation-settings:'wght'_550,'opsz'_18]",
        // The row whose side panel is open (NameCell's data-open-row) keeps a
        // light fill, Linear-style, since a bold name now means unread. The
        // rules on its two edges hide under it, as under the hover fill.
        "[&_tbody_tr:has([data-open-row])>td]:bg-active [&_tbody_tr:has([data-open-row])>td]:border-b-transparent!",
        "[&_tbody_tr:has([data-open-row])>td:first-child]:rounded-l-lg [&_tbody_tr:has([data-open-row])>td:last-child]:rounded-r-lg",
        "[&_tbody_tr:has([data-open-row])>td]:bg-none!",
        // It takes no hover on top: the gliding fill clears while the pointer
        // is on it, and keeps the row's box, which rides on it. From the
        // keyboard the fill stays, as the row's only focus mark.
        "[&_.table-row-highlight]:transition-[background-color] [&_.table-row-highlight]:duration-80 [&_.table-row-highlight]:delay-80",
        "[&:has(tbody_tr:hover:not(:focus-visible)_[data-open-row])_.table-row-highlight]:bg-transparent!",
        // Gone at once, no fade: fading out under the row's own fill, the two
        // greys add up and the row flashes darker on click. It
        // comes back only once it has glided off the row, for the same reason.
        "[&:has(tbody_tr:hover:not(:focus-visible)_[data-open-row])_.table-row-highlight]:transition-none!",
        "[&_tbody_tr:has(+tr_[data-open-row])>td]:border-b-transparent! [&_tbody_tr:has(+tr_[data-open-row])>td]:bg-none!",
      )}
    >
      <DataTable
        table={table}
        resizeColumns
        reorderColumns
        // Every cell centers in its row. DataTable's "auto" aligns a row's
        // cells to the top as soon as one column may run to two lines (the
        // Unmet need), which left every one-line cell 20px nearer the top
        // than the bottom.
        cellAlign="center"
        onRowClick={row => onRowClick(row.original)}
      />
    </div>
  )
}
