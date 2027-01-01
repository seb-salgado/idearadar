"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { ColumnFiltersState } from "@tanstack/react-table"
import { FindingDetail } from "@/components/finding-detail"
import { findingsActions } from "@/components/findings-actions"
import { useDisplayOptions } from "@/components/findings-display"
import { FindingsTable } from "@/components/findings-table"
import { ProblemLine } from "@/components/problem-line"
import { SidePeek } from "@/components/side-peek"
import { CollapsedSidebarToggle } from "@/components/sidebar-toggle"
import { fetchFindings } from "@/lib/api"
import { fontWeights } from "@/lib/font-weight"
import { keepOnly, useMarking } from "@/lib/marking"
import type { SearchFor } from "@/lib/place"
import { isGone, problemOf, type Problem } from "@/lib/refused"
import { typeClass } from "@/lib/type-scale"
import type { Finding, Loop, RowRating } from "@/lib/types"
import { cn } from "@/lib/utils"

/** A finding, and the watchlist it's in: each is in one. */
type Found = Finding & { loopId: number }

const only = (names: string[]): ColumnFiltersState => [{ id: "app", value: { kind: "options", values: names } }]

/**
 * Search results: the findings of every watchlist in one table, opened from ⌘K
 * for some words or an app. Mounted anew for each search.
 */
export function SearchPage({ search: asked, loops, shown, unreachable, onChanged, onChecked }: {
  search: SearchFor
  loops: Loop[]
  /** False while a watchlist or a chat is on screen, which keeps the filters. */
  shown: boolean
  unreachable: boolean
  /** A finding was marked or rated here, which its watchlist's page shows too. */
  onChanged: () => void
  onChecked: (any: boolean) => void
}) {
  /** Null until they're in. */
  const [rows, setRows] = useState<Found[] | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [words, setWords] = useState(asked.words)
  /** Null until the app's names are known, which come with the findings. */
  const [filters, setFilters] = useState<ColumnFiltersState | null>(asked.appId === null ? [] : null)
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())
  const [display, setDisplay] = useDisplayOptions()
  const [checked, setChecked] = useState<Set<number>>(new Set())
  const [openId, setOpenId] = useState<number | null>(null)
  const openRow = rows?.find(r => r.id === openId) ?? null

  const anyChecked = shown && checked.size > 0
  useEffect(() => {
    onChecked(anyChecked)
    return () => onChecked(false)
  }, [anyChecked, onChecked])

  // Read again after a run anywhere, and on coming back, since findings can be
  // rated and marked on their own watchlist's page.
  const key = loops.map(l => `${l.id} ${l.latest_run?.id} ${l.latest_run?.state}`).join()
  const ids = useMemo(() => key.split(",").filter(Boolean).map(k => parseInt(k)), [key])
  const request = useRef(0)
  const openNow = useRef<number | null>(null)
  useEffect(() => { openNow.current = openId }, [openId])
  const load = useCallback(() => {
    const req = ++request.current
    Promise.all(ids.map(loopId => fetchFindings(loopId)
      .then(found => found.map((f): Found => ({ ...f, loopId })))
      // Deleted meanwhile: the others still have theirs.
      .catch(err => { if (isGone(err)) return []; throw err })))
      .then(all => {
        if (req !== request.current) return
        const fresh = all.flat()
        setProblem(null)
        setRows(prev => {
          // One just marked "not an opportunity" leaves the table, but its panel
          // stays, with Clear to undo, until it's closed.
          const ratedOut = (prev ?? []).filter(r => r.id === openNow.current && r.score === 0 && !fresh.some(f => f.id === r.id))
          return [...fresh, ...ratedOut]
        })
        setChecked(prev => keepOnly(prev, fresh.map(r => r.id)))
      })
      .catch(err => { if (req === request.current) setProblem(problemOf(err)) })
  }, [ids])
  useEffect(() => { if (shown) load() }, [shown, load])
  useEffect(() => {
    if (!problem || unreachable || !shown) return
    const timer = setTimeout(load, 3000)
    return () => clearTimeout(timer)
  }, [problem, unreachable, shown, load])

  // An app can go by another name in another watchlist: the filter takes them all.
  if (filters === null && rows !== null) {
    const names = new Set(rows.flatMap(r => r.apps.filter(a => a.app_id === asked.appId).map(a => a.app_name)))
    if (!names.size) names.add(loops.map(l => l.app_names[asked.appId!]).find(Boolean) ?? asked.appId!)
    setFilters(only([...names]))
  }

  const setAll = useCallback((next: React.SetStateAction<Found[]>) =>
    setRows(prev => (typeof next === "function" ? next(prev ?? []) : next)), [])
  const { markOpened, markRows } = useMarking(rows ?? [], setAll, load, onChanged)

  const names = useMemo(() => new Map(loops.map(l => [l.id, l.name])), [loops])
  const watchlistOf = useCallback((row: Finding) => names.get((row as Found).loopId) ?? "", [names])
  const tableRows = useMemo(() => (rows ?? []).filter(r => r.score !== 0), [rows])

  const applyRating = (rowId: number, rating: RowRating) => {
    setAll(prev => prev.map(r => (r.id === rowId ? { ...r, rating, score: rating.level } : r)))
    load()
    onChanged()
  }

  if (!shown) return null
  return (
    <>
      <header className="h-12 shrink-0 px-4 border-b border-border flex items-center gap-2">
        <CollapsedSidebarToggle className="-ml-2" />
        <h2 className={cn(typeClass("body"), "min-w-0 truncate")} style={{ fontVariationSettings: fontWeights.semibold }}>Search results</h2>
      </header>
      <ProblemLine problem={unreachable ? problemOf(null) : problem} className="shrink-0 border-b border-border px-4 py-2" />

      <div className="flex flex-1 overflow-hidden">
        {rows !== null && filters !== null && (
          <FindingsTable
            rows={tableRows}
            watchlistOf={watchlistOf}
            selectedId={openId}
            onSelect={row => { setOpenId(row.id); markOpened(row.id) }}
            search={words}
            onSearchChange={next => { setWords(next); setChecked(new Set()) }}
            columnFilters={filters}
            onColumnFiltersChange={next => { setFilters(next); setChecked(new Set()) }}
            collapsed={collapsed}
            onCollapsedChange={setCollapsed}
            display={display}
            onDisplayChange={setDisplay}
            checked={checked}
            onCheckedChange={setChecked}
            selectionActions={items => findingsActions(items, "search results", markRows)}
          />
        )}
      </div>

      <SidePeek open={!!openRow} onClose={() => setOpenId(null)} label="Finding details">
        {openRow && (
          <FindingDetail
            row={openRow}
            loopName={watchlistOf(openRow)}
            onClose={() => setOpenId(null)}
            // That app alone, still across the watchlists.
            onShowApp={appName => {
              setOpenId(null)
              setWords("")
              setFilters(only([appName]))
              setCollapsed(new Set())
              setChecked(new Set())
            }}
            onRated={applyRating}
          />
        )}
      </SidePeek>
    </>
  )
}
