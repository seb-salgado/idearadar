"use client"

import { useRef, useState, type PointerEvent } from "react"
import { FilledStar } from "@/components/star-range"
import { Slider } from "@/components/ui/slider"
import { typeClass } from "@/lib/type-scale"
import { cn } from "@/lib/utils"

/** The lowest and the highest star rating to read. Both the same: only that one. */
export type Stars = [number, number]

const STARS = [1, 2, 3, 4, 5]
const TOP = STARS.length
/** The room Fluid's track keeps for a thumb, half of it at each end. */
const THUMB = 20

const spoken = (stars: number) => `${stars} ${stars === 1 ? "star" : "stars"}`

/** "1–3" and a star, or "1" and a star when it's only that one. */
export function StarReading({ value: [from, to], className }: { value: Stars; className?: string }) {
  return (
    <span className={cn("whitespace-nowrap tabular-nums", className)}>
      {from === to ? from : `${from}–${to}`}
      <FilledStar size="0.9em" className="ml-px inline-block align-[-0.08em]" />
      <span className="sr-only"> {to === 1 ? "star" : "stars"}</span>
    </span>
  )
}

/** Which star ratings a loop reads: Fluid's range slider, and what it's on. A
 *  drag counts once it's let go, since some places save every change. */
export function StarSlider({ value: saved, onChange, disabled, className }: {
  value: Stars
  onChange: (value: Stars) => void
  disabled?: boolean
  className?: string
}) {
  const [dragged, setDragged] = useState<Stars | null>(null)
  const value = dragged ?? saved
  const [from, to] = value
  /** Where a drag is by now, and null while nothing is held. */
  const held = useRef<Stars | null>(null)
  const change = (next: Stars) => {
    if (held.current) {
      held.current = next
      setDragged(next)
    } else onChange(next)
  }
  /** Where both thumbs were when a press began. */
  const together = useRef<number | null>(null)

  function starAt(e: PointerEvent<HTMLElement>) {
    const track = e.currentTarget.getBoundingClientRect()
    const along = (e.clientX - track.left - THUMB / 2) / (track.width - THUMB)
    return Math.min(TOP, Math.max(1, Math.round(along * (TOP - 1)) + 1))
  }
  // Fluid gives a press on two thumbs in one place to the lower one, which can't
  // pass the other, so the pair could never be pulled apart upwards. Here the
  // direction decides which one moves.
  function spread(e: PointerEvent<HTMLElement>) {
    const at = together.current
    if (at === null) return
    e.stopPropagation()
    const star = starAt(e)
    const next: Stars = [Math.min(at, star), Math.max(at, star)]
    if (next[0] !== from || next[1] !== to) change(next)
  }
  function press(e: PointerEvent<HTMLElement>) {
    if (disabled || (e.pointerType === "mouse" && e.button !== 0)) return
    held.current = value
    if (from !== to) return
    together.current = from
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    spread(e)
  }
  function release(e: PointerEvent<HTMLElement>) {
    const last = held.current
    held.current = null
    setDragged(null)
    if (last && (last[0] !== saved[0] || last[1] !== saved[1])) onChange(last)
    if (together.current === null) return
    e.stopPropagation()
    together.current = null
  }

  return (
    <div className={cn("flex min-w-0 items-center gap-3", className)}>
      <div
        className="min-w-0 flex-1 touch-none"
        onPointerDownCapture={press} onPointerMoveCapture={spread} onPointerUpCapture={release} onPointerCancelCapture={release}
      >
        <Slider
          value={value} onChange={v => change(v as Stars)}
          steps={STARS} showSteps showValue={false} valuePosition="right"
          label="Rating" formatValue={spoken} disabled={disabled} className="mb-0"
          // Fluid's own dark fill disappears on a dialog.
          fillClassName="dark:bg-foreground/25"
          // White on a white dialog, a thumb needs an edge.
          thumbBorderColor="color-mix(in srgb, var(--foreground) 30%, transparent)"
        />
      </div>
      <StarReading value={value} className={cn(typeClass("body"), "w-9 shrink-0 text-right", disabled && "opacity-50")} />
    </div>
  )
}
