import { Badge, type BadgeColor } from "@/components/ui/badge"
import { scoreLabel } from "@/lib/opportunity-score"

/** One color per level, so a level is known at a glance. */
export const SCORE_COLORS: Record<number, BadgeColor> = {
  1: "gray",
  2: "clay",
  3: "amber",
  4: "green",
  5: "blue",
}

/** 0 shows only on a row the user marked "not an opportunity", in its open panel:
 *  the tables never show a 0. Always the 24px badge: it takes no size, and
 *  says so, or a compact card around it would shrink it. */
export function OpportunityPotentialBadge({ score }: { score: number | null }) {
  return (
    <Badge color={score == null ? "gray" : SCORE_COLORS[score] ?? "gray"} size="default">
      {score === 0 ? "Not an opportunity" : scoreLabel(score)}
    </Badge>
  )
}
