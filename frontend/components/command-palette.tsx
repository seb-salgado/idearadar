"use client"

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { Dialog as DialogPrimitive } from "@base-ui/react/dialog"
import { IconListSearch, IconHistory, IconPuzzle, IconQuote, IconSearch } from "@tabler/icons-react"
import type { Loop, SearchFinding, SearchResults } from "@/lib/types"
import { fetchPeopleBrief, searchEverything } from "@/lib/api"
import { chipsThatFit } from "@/lib/fit"
import type { SearchFor } from "@/lib/place"
import { displayName, titleCase } from "@/lib/format"
import { fontWeights } from "@/lib/font-weight"
import { KeyCap } from "@/lib/key-cap"
import { cutSegments, fitQuote, matchSegments, readRecent, shortAppName } from "@/lib/search"
import { surfaceClasses } from "@/lib/surface-classes"
import { SurfaceProvider } from "@/lib/surface-context"
import { fieldTouchClass, typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"
import { AppChip } from "@/components/app-chip"
import { AppIcon } from "@/components/app-icon"
import { FluidHoverHighlight } from "@/components/fluid-hover-highlight"
import { OpportunityPotentialBadge } from "@/components/opportunity-potential-badge"
import { useFluidHover, useRegisterFluidHoverItem, type UseFluidHoverReturn } from "@/hooks/use-fluid-hover"

/** What opening a result shows: its loop, its tab, and its side panel. */
export type PaletteTarget =
  | { kind: "finding"; loopId: number; id: number }
  | { kind: "app"; loopId: number; appName: string }
  | { kind: "loop"; loopId: number }

export interface PaletteApp {
  app_id: string
  app_name: string
}

// Design: Paper, opporunity-browser, page "⌘K · Final".
const RECENT_SHOWN = 3
const QUOTES_SHOWN = 3
// At most, on one row with the +N: fewer when they don't fit (ChipMeasure).
const CHIPS_SHOWN = 4
// Long enough to skip a request per keystroke, short enough to feel live.
const DEBOUNCE_MS = 120
// The dialogs' step on the surface ladder: the page's own, plus Fluid's 4.
const PALETTE_LEVEL = 5

interface Item {
  key: string
  open: () => void
  render: (active: boolean) => ReactNode
  /** It has a fill of its own that steps up, so the list's highlight skips it. */
  filled?: boolean
}

interface Section {
  key: string
  /** Left out on the row that opens all the results. */
  label?: string
  items: Item[]
  /** Apps sit side by side as chips rather than one per row. */
  chips?: boolean
}

/** `text` with every match of `query` in semibold. */
function Marked({ text, query }: { text: string; query: string }) {
  return (
    <>
      {matchSegments(text, query).map((s, i) => s.mark ? (
        <span key={i} style={{ fontVariationSettings: fontWeights.semibold }}>{s.text}</span>
      ) : s.text)}
    </>
  )
}

/** The leading icon's 16px box, on the 16px gutter. The search field and every
 *  row use it, so the text has one left edge; a 20px app icon hangs 2px out
 *  of it on each side and keeps the glyphs' centre line. */
function IconSlot({ children }: { children: ReactNode }) {
  return <span className="flex size-4 shrink-0 items-center justify-center">{children}</span>
}

function Row({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div className="flex h-9 shrink-0 items-center gap-3 px-3">
      <IconSlot>{icon}</IconSlot>
      {children}
    </div>
  )
}

// Each kind of result has its own glyph; an app's own icon marks only apps. A
// loop is binoculars: the apps the agent keeps watching. Not an eye, which
// reads as "show" or "preview", and not IconRepeat,
// which means a schedule, and a loop can have none. A finding is a puzzle piece:
// what an app is missing. Not a bulb, whose rays take up the box and leave its
// body smaller than the magnifier's. Under Recently opened
// a finding is a history clock instead.
const appIcon = (appId: string, appName: string) => (
  <AppIcon appId={appId} appName={appName} decorative className="size-5" />
)
const glyph = (Icon: typeof IconSearch) => <Icon className="size-4 text-muted-foreground" strokeWidth={1.75} aria-hidden />

/** A review quote on one line, cut to “…until…” with the closing mark right
 *  after the ellipsis (lib/search.ts, fitQuote). Measured before paint, so the
 *  whole text never shows first. */
function QuoteText({ text, query }: { text: string; query: string }) {
  const ref = useRef<HTMLSpanElement>(null)
  const [kept, setKept] = useState<number | null>(null)
  const segments = matchSegments(text.replace(/\s+/g, " "), query)

  useEffect(() => {
    const el = ref.current
    const ctx = document.createElement("canvas").getContext("2d")
    if (!el || !ctx) return
    const runs = matchSegments(text.replace(/\s+/g, " "), query)
    // A ResizeObserver reports before paint, on observe and on every resize.
    const observer = new ResizeObserver(() => {
      const { fontSize, fontFamily } = getComputedStyle(el)
      const measure = (run: string, bold: boolean) => {
        ctx.font = `${bold ? 550 : 400} ${fontSize} ${fontFamily}`
        return ctx.measureText(run).width
      }
      setKept(fitQuote(runs, el.clientWidth - 1, measure))
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [text, query])

  const total = segments.reduce((n, seg) => n + seg.text.length, 0)
  const cut = kept !== null && kept < total
  return (
    <span ref={ref} className={cn("min-w-0 flex-1 overflow-hidden whitespace-nowrap text-muted-foreground", typeClass("body"))}>
      “
      {(cut ? cutSegments(segments, kept) : segments).map((seg, i) => seg.mark ? (
        <span key={i} className="text-foreground" style={{ fontVariationSettings: fontWeights.semibold }}>{seg.text}</span>
      ) : seg.text)}
      {cut && "…"}”
    </span>
  )
}

/** A finding's need name, capitalized the way the tables show it. */
function NeedName({ name, query, grow = true }: { name: string; query: string; grow?: boolean }) {
  return (
    <span className={cn(typeClass("body"), "min-w-0 truncate text-foreground", grow && "flex-1")}>
      <Marked text={titleCase(displayName(name))} query={query} />
    </span>
  )
}

/**
 * ⌘K: one search over every loop (findings, review quotes, apps and
 * loops), opened from anywhere. Before typing it lists the
 * findings opened most recently, the other loops, and this loop's apps.
 * ↑↓ move, Enter opens, Esc closes. It appears at rest: no entry animation.
 */
export function CommandPalette({
  open, onOpenChange, loops, currentLoop, currentApps, onOpen, onSearch,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  loops: Loop[]
  /** Null on the search results, which are in no watchlist. */
  currentLoop: Loop | null
  /** The current watchlist's apps, or every watchlist's without one. */
  currentApps: PaletteApp[]
  onOpen: (target: PaletteTarget) => void
  /** Opens the search results, which span the watchlists. */
  onSearch: (search: SearchFor) => void
}) {
  // Base UI moves focus into the popup once it opens; aimed at the box, so
  // ↑↓ and Enter keep reaching it.
  const inputRef = useRef<HTMLInputElement>(null)
  return (
    <DialogPrimitive.Root open={open} onOpenChange={next => onOpenChange(next)}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Backdrop className="fixed inset-0 z-[var(--z-overlay,40)] bg-black/40 dark:bg-black/80" />
        <DialogPrimitive.Popup
          aria-label="Search"
          initialFocus={inputRef}
          // A click anywhere inside leaves focus in the box, rows included.
          onMouseDown={e => { if (e.target !== inputRef.current) e.preventDefault() }}
          className={cn(
            "fixed left-1/2 top-24 z-[var(--z-modal,50)] flex max-h-[calc(100dvh-12rem)] w-[min(640px,calc(100vw-2rem))] -translate-x-1/2 flex-col overflow-clip rounded-xl text-foreground outline-none",
            surfaceClasses(PALETTE_LEVEL),
          )}
        >
          {/* Mounted only while open, so every opening starts from a blank box. */}
          {open && (
            <SurfaceProvider value={PALETTE_LEVEL}>
              <PaletteBody
                inputRef={inputRef}
                loops={loops}
                currentLoop={currentLoop}
                currentApps={currentApps}
                onOpen={target => { onOpenChange(false); onOpen(target) }}
                onSearch={search => { onOpenChange(false); onSearch(search) }}
              />
            </SurfaceProvider>
          )}
        </DialogPrimitive.Popup>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

function PaletteBody({
  inputRef, loops, currentLoop, currentApps, onOpen, onSearch,
}: {
  inputRef: React.RefObject<HTMLInputElement | null>
  loops: Loop[]
  currentLoop: Loop | null
  currentApps: PaletteApp[]
  onOpen: (target: PaletteTarget) => void
  onSearch: (search: SearchFor) => void
}) {
  const [query, setQuery] = useState("")
  // The results of the latest query that has answered. Kept while the next
  // one is in flight, so the list doesn't blink empty between keystrokes.
  const [results, setResults] = useState<{ query: string; data: SearchResults } | null>(null)
  const [recent, setRecent] = useState<SearchFinding[]>([])
  const [allQuotes, setAllQuotes] = useState(false)
  const [allChips, setAllChips] = useState(false)
  const [chipsFit, setChipsFit] = useState(CHIPS_SHOWN)
  // By key rather than index: a new list keeps the same row lit if it is still
  // there, and falls back to the first row if not.
  const [activeKey, setActiveKey] = useState<string | null>(null)

  useEffect(() => {
    fetchPeopleBrief(readRecent())
      .then(rows => setRecent(rows.slice(0, RECENT_SHOWN)))
      .catch(() => { /* Backend unavailable: no recent rows */ })
  }, [])

  const q = query.trim()
  useEffect(() => {
    if (!q) return
    const abort = new AbortController()
    const timer = setTimeout(() => {
      searchEverything(q, abort.signal)
        .then(data => setResults({ query: q, data }))
        .catch(() => { /* Aborted by the next keystroke, or backend unavailable */ })
    }, DEBOUNCE_MS)
    return () => { clearTimeout(timer); abort.abort() }
  }, [q])

  const sections = ((): Section[] => {
    const appChip = (app: PaletteApp): Item => ({
      key: `app:${app.app_id}`,
      open: () => currentLoop
        ? onOpen({ kind: "app", loopId: currentLoop.id, appName: app.app_name })
        : onSearch({ words: "", appId: app.app_id }),
      render: active => <AppChip appId={app.app_id} appName={app.app_name} active={active} />,
      filled: true,
    })
    const loopRow = (loop: { id: number; name: string }, query: string): Item => ({
      key: `loop:${loop.id}`,
      open: () => onOpen({ kind: "loop", loopId: loop.id }),
      render: () => (
        <Row icon={glyph(IconListSearch)}>
          <span className={cn(typeClass("body"), "min-w-0 flex-1 truncate text-foreground")}>
            <Marked text={loop.name} query={query} />
          </span>
        </Row>
      ),
    })
    const findingRow = (f: SearchFinding, query: string, prefix: string, icon = IconPuzzle): Item => ({
      key: `${prefix}:${f.id}`,
      open: () => onOpen({ kind: "finding", loopId: f.loop_id, id: f.id }),
      render: () => (
        <Row icon={glyph(icon)}>
          <NeedName name={f.name} query={query} grow={false} />
          <span className="flex shrink-0"><OpportunityPotentialBadge score={f.score} /></span>
        </Row>
      ),
    })

    if (!q) {
      const out: Section[] = []
      if (recent.length) {
        out.push({ key: "recent", label: "Recently opened", items: recent.map(f => findingRow(f, "", "recent", IconHistory)) })
      }
      const others = loops.filter(l => l.id !== currentLoop?.id)
      if (others.length) out.push({ key: "loops", label: "Watchlists", items: others.map(l => loopRow(l, "")) })
      if (currentApps.length) {
        const shown = allChips ? currentApps : currentApps.slice(0, chipsFit)
        const items = shown.map(appChip)
        const more = currentApps.length - shown.length
        if (more > 0) {
          items.push({
            key: "more-apps",
            // The selection stays where the +N was: on the first app it reveals.
            open: () => { setAllChips(true); setActiveKey(`app:${currentApps[chipsFit].app_id}`) },
            render: () => <MoreChips count={more} />,
          })
        }
        out.push({ key: "apps", label: currentLoop ? `Apps in ${currentLoop.name}` : "Apps", items, chips: true })
      }
      return out
    }

    // Nothing to show until the first answer for a typed query lands.
    if (!results) return []
    const { data, query: shownQuery } = results
    const out: Section[] = []
    if (data.total > 0) {
      out.push({
        key: "all",
        items: [{
          key: "all-results",
          open: () => onSearch({ words: q, appId: null }),
          render: () => (
            <Row icon={glyph(IconSearch)}>
              <span className={cn(typeClass("body"), "min-w-0 flex-1 truncate text-foreground")}>See all results</span>
            </Row>
          ),
        }],
      })
    }
    if (data.findings.length) {
      out.push({ key: "findings", label: "Findings", items: data.findings.map(f => findingRow(f, shownQuery, "finding")) })
    }
    if (data.quotes.length) {
      const shown = allQuotes ? data.quotes : data.quotes.slice(0, QUOTES_SHOWN)
      const items: Item[] = shown.map(quote => ({
        key: `quote:${quote.source_id}`,
        open: () => onOpen({ kind: "finding", loopId: quote.loop_id, id: quote.finding_id }),
        render: () => (
          <Row icon={glyph(IconQuote)}>
            <QuoteText text={quote.text} query={shownQuery} />
          </Row>
        ),
      }))
      if (!allQuotes && data.quotes.length > shown.length) {
        items.push({
          key: "all-quotes",
          // The selection stays where this row was: on the first quote it reveals.
          open: () => { setAllQuotes(true); setActiveKey(`quote:${data.quotes[QUOTES_SHOWN].source_id}`) },
          render: () => (
            // pl-10: the rows' text edge (12 + 16 + 12).
            <div className={cn(typeClass("body"), "flex h-9 items-center pl-10 pr-3 text-muted-foreground")}>
              Show all {data.quotes.length} quotes
            </div>
          ),
        })
      }
      out.push({ key: "quotes", label: "Review quotes", items })
    }
    // Loops before apps, the same order as before typing.
    if (data.loops.length) {
      out.push({ key: "loops", label: "Watchlists", items: data.loops.map(l => loopRow(l, shownQuery)) })
    }
    if (data.apps.length) {
      out.push({
        key: "apps",
        label: "Apps",
        // Once each, whichever watchlists it's in.
        items: [...new Map(data.apps.map(a => [a.app_id, a])).values()].map(a => ({
          key: `app:${a.app_id}`,
          open: () => onSearch({ words: "", appId: a.app_id }),
          render: () => (
            <Row icon={appIcon(a.app_id, a.app_name)}>
              <span className={cn(typeClass("body"), "min-w-0 flex-1 truncate text-foreground")}>
                <Marked text={shortAppName(a.app_name)} query={shownQuery} />
              </span>
            </Row>
          ),
        })),
      })
    }
    return out
  })()

  const items = sections.flatMap(s => s.items)
  const active = items.find(i => i.key === activeKey) ?? items[0] ?? null
  // One highlight for the whole list, moved by the arrows and the mouse alike.
  // The hook only measures here: which row is lit is the palette's own `active`.
  const listRef = useRef<HTMLDivElement>(null)
  const { itemRects, isMeasured, session, registerItem } = useFluidHover(listRef)
  const lit = active && !active.filled && isMeasured ? itemRects[items.indexOf(active)] ?? null : null
  const optionId = (key: string) => `palette-option-${key.replace(/[^\w-]/g, "-")}`

  useEffect(() => {
    if (!active) return
    document.getElementById(optionId(active.key))?.scrollIntoView({ block: "nearest" })
  }, [active])

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault()
      if (!items.length) return
      const at = active ? items.indexOf(active) : -1
      const step = e.key === "ArrowDown" ? 1 : -1
      setActiveKey(items[(at + step + items.length) % items.length].key)
    } else if (e.key === "Enter" && active) {
      e.preventDefault()
      active.open()
    }
  }

  const noResults = q !== "" && results !== null && results.query === q && sections.length === 0

  return (
    <>
      <div className="flex h-12 shrink-0 items-center gap-3 border-b border-border px-4">
        <IconSlot>{glyph(IconSearch)}</IconSlot>
        {/* autoFocus takes keys from the first instant; Base UI's own
            initialFocus lands a frame later, on the same box. rounded-none:
            globals.css rounds whatever has focus, and an input clips to its
            corners, which cut the empty box's caret from 19px to 12. */}
        <input
          ref={inputRef}
          autoFocus
          value={query}
          onChange={e => { setQuery(e.target.value); setAllQuotes(false) }}
          onKeyDown={onKeyDown}
          placeholder="Search findings, quotes, apps and watchlists..."
          role="combobox"
          aria-expanded
          aria-controls="palette-results"
          aria-activedescendant={active ? optionId(active.key) : undefined}
          aria-autocomplete="list"
          className={cn(typeClass("title", "compact"), fieldTouchClass, "min-w-0 flex-1 rounded-none bg-transparent text-foreground outline-none placeholder:text-muted-foreground")}
        />
        <KeyCap>Esc</KeyCap>
      </div>

      {(sections.length > 0 || noResults) && (
        <div
          ref={listRef}
          id="palette-results"
          role="listbox"
          aria-label="Results"
          // A menu's 4px inset, so the 8px fill sits evenly in the 12px corners.
          className="relative min-h-0 overflow-y-auto p-1"
        >
          {/* Lit from the first frame it shows: the palette opens at rest. */}
          <FluidHoverHighlight rect={lit} session={session} fadeIn={false} className="rounded-lg" />
          {noResults && (
            <div className={cn(typeClass("body"), "flex h-9 items-center px-3 text-muted-foreground")}>
              No results for “{q}”
            </div>
          )}
          {sections.map((section, i) => (
            <div key={section.key} role="group" aria-label={section.label ?? "All results"} className={cn("flex flex-col", i > 0 && "pt-1")}>
              {section.label && (
                <div className={cn(typeClass("caption"), "flex h-8 shrink-0 items-center px-3 text-muted-foreground")} aria-hidden>
                  {section.label}
                </div>
              )}
              <div className={cn(
                section.chips ? "relative flex items-center gap-1.5 px-3 pb-3 pt-1" : "flex flex-col",
                // Only once the +N is opened: until then they're one row.
                section.chips && allChips && "flex-wrap",
              )}>
                {section.chips && !allChips && <ChipMeasure apps={currentApps} onFit={setChipsFit} />}
                {section.items.map(item => (
                  <Option
                    key={item.key}
                    id={optionId(item.key)}
                    index={items.indexOf(item)}
                    active={item === active}
                    registerItem={registerItem}
                    onPoint={() => setActiveKey(item.key)}
                    onPick={item.open}
                  >
                    {item.render(item === active)}
                  </Option>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </>
  )
}

/** The "+N" after the chips. */
function MoreChips({ count }: { count: number }) {
  return (
    <div className={cn(typeClass("caption"), "flex h-7 items-center px-2 text-muted-foreground")}>
      +{count}
    </div>
  )
}

/** A hidden copy of the chips at their full widths, to read how many fit on
 *  one row, before paint and again whenever the row changes width. */
function ChipMeasure({ apps, onFit }: { apps: PaletteApp[]; onFit: (count: number) => void }) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const copy = ref.current
    const row = copy?.parentElement?.parentElement
    if (!copy || !row) return
    const read = () => {
      const widths = Array.from(copy.children, el => el.getBoundingClientRect().width)
      const more = widths.pop() ?? 0
      const style = getComputedStyle(row)
      const room = row.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
      onFit(chipsThatFit(widths, apps.length, more, parseFloat(style.columnGap), room))
    }
    read()
    const observer = new ResizeObserver(read)
    observer.observe(row)
    observer.observe(copy)
    return () => observer.disconnect()
  }, [apps, onFit])
  return (
    <div aria-hidden className="invisible absolute size-0 overflow-hidden">
      <div ref={ref} className="flex w-max">
        {apps.slice(0, CHIPS_SHOWN).map(a => (
          <div key={a.app_id} className="shrink-0"><AppChip appId={a.app_id} appName={a.app_name} /></div>
        ))}
        <div className="shrink-0"><MoreChips count={apps.length} /></div>
      </div>
    </div>
  )
}

/** One result, which the list's highlight can sit on. */
function Option({ id, index, active, registerItem, onPoint, onPick, children }: {
  id: string
  index: number
  active: boolean
  registerItem: UseFluidHoverReturn["registerItem"]
  onPoint: () => void
  onPick: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useRegisterFluidHoverItem(registerItem, index, ref)
  return (
    <div
      ref={ref}
      id={id}
      role="option"
      aria-selected={active}
      // relative: over the highlight.
      className="relative min-w-0 cursor-pointer"
      // Move, not enter: a list scrolling under a still mouse shouldn't steal
      // the row the keyboard picked.
      onMouseMove={() => { if (!active) onPoint() }}
      onClick={onPick}
    >
      {children}
    </div>
  )
}
