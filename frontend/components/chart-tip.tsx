"use client"

import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react"
import { createPortal } from "react-dom"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** What a mark's tip can say. No arrows, no dots between words: the layout
 *  separates them. */
export interface TipFacts {
  /** The mark's name, with its color when the color is what says which it is. */
  name?: { text: string; color?: string }
  /** A value and what it's of: "46%", "of Cal AI". */
  stats: Array<[value: string, label?: string]>
  /** The name is printed beside the mark, so the tip only gives it when it's cut short. */
  printed?: boolean
}

/** What the tip finds a mark by, and shows for it. */
export function tipData(facts: TipFacts) {
  return { "data-tip": JSON.stringify(facts) }
}

/** The same for a mark that is a button. `spoken` says it all in words, so the
 *  tip itself is hidden from screen readers. */
export function tipProps(facts: TipFacts, spoken: string) {
  return { ...tipData(facts), "aria-label": spoken }
}

function Content({ name, stats, printed, cut }: TipFacts & { cut: boolean }) {
  // Under a title the facts are secondary. Without one they're what the tip says.
  const titled = !!name && (!printed || cut)
  return (
    <>
      {titled && (
        <div className="flex items-center gap-1.5">
          {name.color && <span className="size-2 shrink-0 rounded-[2px]" style={{ background: name.color }} />}
          {name.text}
        </div>
      )}
      {stats.map(([value, label]) => (
        <div key={value} className={cn("tabular-nums", titled && "text-muted-foreground")}>{label ? `${value} ${label}` : value}</div>
      ))}
    </>
  )
}

interface Tip {
  facts: TipFacts
  cut: boolean
  /** Where the name beside the mark is: the tip stays off it. */
  label?: DOMRect
  x: number
  y: number
}

/** Whether the name beside a mark is cut short, or hidden for lack of room. */
function isCut(mark: HTMLElement) {
  const name = mark.querySelector<HTMLElement>(".truncate")
  return !!name && (!name.offsetWidth || name.scrollWidth > name.clientWidth)
}

/** The charts' exact numbers, right by the cursor, or by the block the
 *  keyboard is on. Not Fluid's Tooltip: that one anchors to its trigger's
 *  edge, which on a tall block is far from the pointer. One tip for the whole
 *  tab, and the pointer moves only re-render this component.
 *
 *  Portalled to <body>: the tab is a size container, which would otherwise be
 *  what `fixed` is measured from. */
export function ChartTip({ area }: { area: RefObject<HTMLElement | null> }) {
  const [tip, setTip] = useState<Tip | null>(null)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = area.current
    if (!el) return
    const show = (target: EventTarget | null, at: (block: HTMLElement) => { x: number; y: number }) => {
      const block = target instanceof Element ? target.closest<HTMLElement>("[data-tip]") : null
      setTip(block && { facts: JSON.parse(block.dataset.tip ?? "") as TipFacts, cut: isCut(block),
        label: block.querySelector(".truncate")?.parentElement?.getBoundingClientRect(), ...at(block) })
    }
    const hide = () => setTip(null)
    // A finger has nothing to hover with, and would leave the tip behind.
    const onMove = (e: PointerEvent) => { if (e.pointerType !== "touch") show(e.target, () => ({ x: e.clientX, y: e.clientY })) }
    const onFocus = (e: FocusEvent) => {
      if (!(e.target instanceof Element) || !e.target.matches(":focus-visible")) return
      show(e.target, block => {
        const r = block.getBoundingClientRect()
        return { x: r.left, y: r.top }
      })
    }
    el.addEventListener("pointermove", onMove)
    el.addEventListener("pointerleave", hide)
    el.addEventListener("focusin", onFocus)
    el.addEventListener("focusout", hide)
    el.addEventListener("scroll", hide, { passive: true })
    return () => {
      el.removeEventListener("pointermove", onMove)
      el.removeEventListener("pointerleave", hide)
      el.removeEventListener("focusin", onFocus)
      el.removeEventListener("focusout", hide)
      el.removeEventListener("scroll", hide)
    }
  }, [area])

  // Above and right of the cursor, kept inside the window; below it when
  // there's no room above, so the tip never lies under the cursor.
  useLayoutEffect(() => {
    const el = box.current
    if (!el || !tip) return
    const [width, height] = [el.offsetWidth, el.offsetHeight]
    const left = Math.max(8, Math.min(tip.x + 12, window.innerWidth - width - 8))
    const above = tip.y - height - 8
    let top = above < 8 ? tip.y + 20 : above
    const { label } = tip
    if (label && left < label.right && left + width > label.left && top < label.bottom && top + height > label.top) {
      top = label.top - height - 2 < 8 ? label.bottom + 2 : label.top - height - 2
    }
    el.style.left = `${left}px`
    el.style.top = `${top}px`
  }, [tip])

  if (!tip) return null
  return createPortal(
    <div
      ref={box}
      aria-hidden
      className={cn(
        typeClass("body"),
        "pointer-events-none fixed z-[var(--z-tooltip,70)] w-max max-w-[min(24rem,calc(100vw-1rem))] rounded-lg bg-surface-3 px-2.5 py-1.5 text-foreground shadow-surface-3",
      )}
    >
      <Content {...tip.facts} cut={tip.cut} />
    </div>,
    document.body,
  )
}
