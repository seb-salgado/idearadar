import { IconStarFilled } from "@tabler/icons-react"

/** Tabler's filled star, one solid shape, in the text's color. */
export function FilledStar({ size, className }: { size: number | string; className?: string }) {
  return <IconStarFilled aria-hidden size={size} className={className} />
}

/** "1–3" and a star, inside a sentence. The ★ character isn't in the app's
 *  font, so each system drew its own; this is the review list's star, as big
 *  as the digits and centered on them. */
export function StarRange({ min = 1, max = 3, spoken = "star" }: {
  min?: number
  max?: number
  /** The star as a screen reader says it: "1–3 star reviews", "with 1–3 stars". */
  spoken?: "star" | "stars"
}) {
  return (
    <span className="whitespace-nowrap">
      {min === max ? min : `${min}–${max}`}
      <FilledStar size="0.9em" className="ml-px inline-block align-[-0.08em]" />
      <span className="sr-only"> {spoken}</span>
    </span>
  )
}
