"use client"

import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { AnimatePresence, motion, useIsPresent, useReducedMotion } from "framer-motion"
import { fontWeights } from "@/lib/font-weight"
import { spring } from "@/lib/springs"
import { SURFACE_BG } from "@/lib/surface-classes"
import { SurfaceProvider, useSurface } from "@/lib/surface-context"
import { cn } from "@/lib/utils"
import { Tooltip } from "@/components/ui/tooltip"

const DEFAULT_WIDTH = 384
const MIN_WIDTH = 320
const MAX_WIDTH = 640
// How much of the canvas the panel always leaves uncovered, so there is
// still a table to click. A canvas too narrow to leave this beside
// MIN_WIDTH (a phone) gets a full-width panel instead.
const UNCOVERED_MIN = 280
const WIDTH_STORAGE_KEY = "idearadar.panel-width"

// ---------------------------------------------------------------------------
// The panel's width, remembered in the browser
// ---------------------------------------------------------------------------

/*
 * The same tiny store as useDisplayOptions (findings-display.tsx), for the
 * same reasons: the server render has no localStorage, and loading it in an
 * effect would mean setState inside one. One width for both tabs' panels.
 */
let current: number | null = null
const listeners = new Set<() => void>()

function getSnapshot(): number {
  if (current === null) {
    let saved = NaN
    try {
      saved = Number(window.localStorage.getItem(WIDTH_STORAGE_KEY))
    } catch {
      // Storage blocked: fall through to the default.
    }
    // Number(null) is 0, so a missing key lands here too.
    current = saved > 0 ? saved : DEFAULT_WIDTH
  }
  return current
}

function getServerSnapshot(): number {
  return DEFAULT_WIDTH
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** `save` is false mid-drag: every pointer move updates the panel, only the
 *  release writes to storage. */
function setWidth(next: number, save: boolean) {
  current = next
  if (save) {
    try {
      if (next === DEFAULT_WIDTH) window.localStorage.removeItem(WIDTH_STORAGE_KEY)
      else window.localStorage.setItem(WIDTH_STORAGE_KEY, String(next))
    } catch {
      // Storage blocked: the width still applies for this visit.
    }
  }
  listeners.forEach(l => l())
}

/** True when the canvas is too narrow to leave any of itself uncovered. */
function fullWidth(room: number | null) {
  return room !== null && room - UNCOVERED_MIN < MIN_WIDTH
}

/** The width clamped to the panel's limits and to what the canvas can give
 *  up. `room` is the canvas's width, null before the first measure. */
function fit(width: number, room: number | null) {
  if (room !== null && fullWidth(room)) return room
  const max = room === null ? MAX_WIDTH : Math.min(MAX_WIDTH, room - UNCOVERED_MIN)
  return Math.round(Math.max(MIN_WIDTH, Math.min(max, width)))
}

/** How much of the canvas's right side an open panel covers, in px, for
 *  things that center in what is left (the table's batch bar). `room` is the
 *  canvas's width. Follows the panel live while it is dragged wider. */
export function usePeekCover(open: boolean, room: number | null): number {
  const saved = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)
  return open ? fit(saved, room) : 0
}

// ---------------------------------------------------------------------------
// The resize handle
// ---------------------------------------------------------------------------

/**
 * The grab strip on the panel's left edge, built like Fluid's SidebarRail so
 * both edges of the page behave alike: an 8px strip, a hairline that
 * brightens on hover, a tooltip that follows the cursor. Unlike the rail, a
 * click does nothing — closing has its own button, and a stray click on the
 * edge shouldn't throw the panel away.
 *
 * Mouse and touch only, like the rail, so it's hidden from screen readers:
 * the width is a preference, and the panel works at any of them.
 */
function ResizeRail({ width, room }: { width: number; room: number | null }) {
  const drag = useRef<{ startX: number; startWidth: number; moved: boolean; last: number } | null>(null)
  const [dragging, setDragging] = useState(false)

  const semibold = { fontVariationSettings: fontWeights.semibold }

  return (
    <Tooltip
      side="left"
      sideOffset={8}
      followCursor="y"
      forceOpen={dragging ? false : undefined}
      content={
        <span className="[text-box:trim-both_cap_alphabetic]">
          <span style={semibold}>Drag</span> to resize
        </span>
      }
    >
      <div
        aria-hidden
        onPointerDown={e => {
          drag.current = { startX: e.clientX, startWidth: width, moved: false, last: width }
          e.currentTarget.setPointerCapture(e.pointerId)
        }}
        onPointerMove={e => {
          const d = drag.current
          if (!d) return
          // The panel is on the right, so dragging left (negative dx) widens it.
          const dx = e.clientX - d.startX
          if (!d.moved && Math.abs(dx) < 4) return
          if (!d.moved) {
            d.moved = true
            setDragging(true)
          }
          d.last = fit(d.startWidth - dx, room)
          setWidth(d.last, false)
        }}
        onPointerUp={e => {
          const d = drag.current
          drag.current = null
          e.currentTarget.releasePointerCapture(e.pointerId)
          setDragging(false)
          if (d?.moved) setWidth(d.last, true)
        }}
        // A cancelled pointer (touch interruption, capture loss) keeps the
        // width it reached, and still saves it.
        onPointerCancel={() => {
          const d = drag.current
          drag.current = null
          setDragging(false)
          if (d?.moved) setWidth(d.last, true)
        }}
        className={cn(
          // touch-none: without it the browser claims a touch drag for
          // scrolling and pointercancels the resize mid-gesture.
          "absolute inset-y-0 left-0 z-10 w-2 cursor-col-resize touch-none",
          // Sits on the panel's edge, so hovering brightens the edge itself.
          "after:absolute after:inset-y-0 after:left-0 after:w-px after:bg-transparent hover:after:bg-foreground/25 after:transition-colors after:duration-80",
          dragging && "after:bg-foreground/25",
        )}
      />
    </Tooltip>
  )
}

// ---------------------------------------------------------------------------
// SidePeek
// ---------------------------------------------------------------------------

/**
 * A panel that floats over the right of the canvas, top to bottom — over the
 * top bar and tabs too — like Notion's side peek. It covers the page without
 * blocking it: no scrim, nothing inert, no focus trap, so the table beside it
 * stays live and clicking another row swaps what the panel shows.
 *
 * Positioned against the nearest positioned ancestor, which is meant to be
 * SidebarInset — the canvas card. That card clips its children to its radius,
 * so the panel's right corners follow the card's.
 *
 * The open and close move it with `transform` alone, so nothing behind it
 * reflows and the browser can run the slide off the main thread.
 * spring.moderate: the tier Fluid documents for panels that must settle
 * precisely, and quick, since a row click opens it many times a session.
 * The exit is faster than the entrance.
 */
export function SidePeek({
  open, onClose, label, children,
}: {
  open: boolean
  onClose: () => void
  /** The panel's name for screen readers. */
  label: string
  /** The panel's contents. Kept on screen through the close animation. */
  children: React.ReactNode
}) {
  // initial={false}: a panel that mounts already open (its tab coming back
  // into view) shows at once. Only an open or close within a tab animates.
  return (
    <AnimatePresence initial={false}>
      {open && <Peek key="peek" onClose={onClose} label={label}>{children}</Peek>}
    </AnimatePresence>
  )
}

function Peek({
  onClose, label, children,
}: {
  onClose: () => void
  label: string
  children: React.ReactNode
}) {
  const panelRef = useRef<HTMLElement>(null)
  // False from the moment the panel starts closing, while its exit plays.
  const isPresent = useIsPresent()
  const saved = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)
  const reduceMotion = useReducedMotion() ?? false
  // Offset 2, Fluid's popover step: above the page, but not a dialog.
  const level = Math.min(useSurface() + 2, 8)

  // The canvas's width, which caps the panel. The observer reports once on
  // observe, before the first paint.
  const [room, setRoom] = useState<number | null>(null)
  useEffect(() => {
    const canvas = panelRef.current?.parentElement
    if (!canvas) return
    const observer = new ResizeObserver(([entry]) => setRoom(entry.contentRect.width))
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [])

  // `onClose` is an inline arrow at the call site, so it is a new function on
  // every parent render — and the parent re-renders on every run-progress
  // poll. Held in a ref so the Escape listener below keys on `isPresent` alone.
  const onCloseRef = useRef(onClose)
  useEffect(() => { onCloseRef.current = onClose })

  // The last thing focused on the canvas outside the panel — at first, the
  // row that opened it. Where focus goes home to when the panel closes from
  // inside (its close button, Escape).
  const returnTo = useRef<HTMLElement | null>(null)
  useEffect(() => {
    const panel = panelRef.current
    const canvas = panel?.parentElement
    if (!panel || !canvas) return
    const remember = (t: EventTarget | null) => {
      if (t instanceof HTMLElement && canvas.contains(t) && !panel.contains(t)) returnTo.current = t
    }
    remember(document.activeElement)
    const onFocusIn = (e: FocusEvent) => remember(e.target)
    document.addEventListener("focusin", onFocusIn)
    return () => document.removeEventListener("focusin", onFocusIn)
  }, [])

  // Escape closes, from the panel or the canvas around it. Not from a text
  // field, where it means "clear" or "cancel", and not from a menu: those are
  // portalled to <body>, off the canvas, and Escape is theirs to close.
  // <body> counts, because that is where focus rests after a mouse click in
  // Safari, which doesn't focus buttons.
  useEffect(() => {
    if (!isPresent) return
    const canvas = panelRef.current?.parentElement
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return
      const t = e.target
      if (!(t instanceof HTMLElement)) return
      if (t !== document.body && !canvas?.contains(t)) return
      if (t.matches("input, textarea, select") || t.isContentEditable) return
      onCloseRef.current()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [isPresent])

  // Closing with focus inside the panel would drop it to <body> once the
  // panel leaves, so hand it back to the canvas. Focus already outside (a
  // click on another row, Escape from a row) stays put.
  useEffect(() => {
    if (isPresent) return
    const target = returnTo.current
    if (panelRef.current?.contains(document.activeElement) && target?.isConnected) target.focus()
  }, [isPresent])

  const width = fit(saved, room)

  return (
    <motion.aside
      ref={panelRef}
      aria-label={label}
      className={cn(
        // Sticky's step (30): over the table's rows (Fluid's TableRow is z-10)
        // and the top bar, under dialogs, menus and tooltips (40 and up).
        "absolute inset-y-0 right-0 z-[var(--z-sticky,30)] flex flex-col",
        SURFACE_BG[level],
        // The surface ladder's shadow turned to face left (globals.css).
        "shadow-surface-peek",
      )}
      // maxWidth is a backstop for the frame before the canvas is measured
      // (the observer reports during rendering, which a hidden tab skips):
      // the panel never comes out wider than the canvas it sits in.
      style={{ width, maxWidth: "100%" }}
      initial={{ transform: "translateX(100%)" }}
      animate={{ transform: "translateX(0%)" }}
      exit={{
        transform: "translateX(100%)",
        transition: reduceMotion ? { duration: 0 } : spring.moderate.exit,
      }}
      transition={reduceMotion ? { duration: 0 } : spring.moderate}
    >
      <SurfaceProvider value={level}>
        <div className="flex-1 min-h-0 flex flex-col overflow-hidden">{children}</div>
      </SurfaceProvider>
      {!fullWidth(room) && <ResizeRail width={width} room={room} />}
    </motion.aside>
  )
}
